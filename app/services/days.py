"""
One document per day: the question that was asked and the story that was told.

A story is made of `recordings`, one for each press of the microphone, and `edits`, one for
each time they fixed the words by hand. The latest edit stands in for the recordings it
`covers`; what they say after it is added at the end. Nothing is ever thrown away: what
they undo moves to `undone`, from where it can be put back.

These documents are the source of truth. The knowledge base, the deck and the summaries
are all made from them.
"""

import io
import re
import wave
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

from ..copilot.config import COPILOT_CONFIG, audio_path, day_path
from ..shared_utils.blob_factory import delete_bytes, read_bytes, read_json, write_bytes, write_json
from . import knowledge, questions
from .storytellers import day_for, lock_for
from .transcription import BYTES_PER_SECOND, to_wav


# Seconds of silence between two parts of a story when it is played.
BREATH = 0.5


def next_after(storyteller: dict, record: dict) -> date:
    """The day this question makes way for the next. Only its own day counts, so sending it
    by hand, or once more, never moves their schedule."""
    return date.fromisoformat(record["day"]) + timedelta(days=storyteller["days_each"])


def new_question_on(storyteller: dict) -> date:
    """The day of the next new question: today at the earliest."""
    today = date.fromisoformat(day_for(storyteller))
    record = _last_before(storyteller["id"], (today + timedelta(days=1)).isoformat())
    return max(today, next_after(storyteller, record)) if record else today


def _last_before(storyteller_id: str, day: str):
    earlier = [d["day"] for d in knowledge.load(storyteller_id) if d["day"] < day]
    return get_day(storyteller_id, earlier[-1]) if earlier else None


def today_for(storyteller: dict) -> dict:
    """The document to answer today, drawing a question the first time anyone looks on a day
    with a new one. Until then the last one stays, answered or not."""
    storyteller_id, day = storyteller["id"], day_for(storyteller)
    with lock_for(storyteller_id):
        record = get_day(storyteller_id, day)
        if record is None and new_question_on(storyteller).isoformat() > day:
            record = _last_before(storyteller_id, day)
        if record is None:
            card = _never_sent(storyteller, day) or questions.draw_card(storyteller)
            record = {"day": day, "card": card, "recordings": []}
            write_json(day_path(storyteller_id, day), record)
            knowledge.update_day(storyteller_id, day, card=record["card"])
    return record


def _never_sent(storyteller: dict, day: str):
    """The card of the last question, when it was drawn but has not been emailed or answered:
    it is the one the family saw, and maybe picked, on the admin page, so it goes out now. Its
    old day is taken away. Without email there is nothing to wait for."""
    sends = storyteller["email"] and COPILOT_CONFIG["gmail_address"] and COPILOT_CONFIG["gmail_app_password"]
    record = _last_before(storyteller["id"], day) if sends else None
    if not record or not can_change_question(record) or record.get("undone"):
        return None
    knowledge.move_day(storyteller["id"], record["day"], day)
    delete_bytes(day_path(storyteller["id"], record["day"]))
    return record["card"]


def question_for(storyteller: dict, day: str) -> dict:
    """The document to show. An email that is opened late leads to the question that was
    in it, for as long as nobody has answered that one. Everything else leads to today's."""
    waiting = any(d["day"] == day and not d["told"] for d in knowledge.load(storyteller["id"]))
    return get_day(storyteller["id"], day) if waiting else today_for(storyteller)


def can_change_question(record: dict) -> bool:
    """Not once they have answered it, or have it in their mailbox."""
    return not record["recordings"] and not story_of(record) and not record.get("sent")


def change_question(storyteller: dict) -> dict:
    """The family wants a different question today. The one they passed on is remembered,
    so it does not come back."""
    storyteller_id = storyteller["id"]
    with lock_for(storyteller_id):
        record = today_for(storyteller)
        if can_change_question(record):
            entry = next(d for d in knowledge.load(storyteller_id) if d["day"] == record["day"])
            passed = entry.get("passed", []) + [record["card"]["question"]]
            record["card"] = questions.draw_card(storyteller)
            write_json(day_path(storyteller_id, record["day"]), record)
            knowledge.update_day(storyteller_id, record["day"], card=record["card"], passed=passed)
    return record


def get_day(storyteller_id: str, day: str):
    return read_json(day_path(storyteller_id, day))


def story_of(record: dict) -> str:
    """The whole story as text. Each press of the microphone starts a new paragraph."""
    edit = _latest_edit(record)
    parts = [edit["text"]] + [r["text"] for r in record["recordings"] if r["id"] not in edit["covers"]]
    return "\n\n".join(part for part in parts if part)


def _latest_edit(record: dict) -> dict:
    return (record.get("edits") or [{"text": "", "covers": []}])[-1]


def _taken_out(record: dict) -> set:
    """The ids of the recordings that are not part of the story any more."""
    undone = record.get("undone", [])
    return ({entry["id"] for kind, entry in undone if kind == "recording"}
            | {r["id"] for kind, entry in undone if kind == "story" for r in entry["recordings"]})


def can_bring_back(record: dict) -> bool:
    """Whether the whole story was deleted, and nothing new has been told."""
    undone = record.get("undone")
    return bool(undone) and undone[-1][0] == "story" and not _next_undo(record)


def _next_undo(record: dict) -> str:
    """What "undo" takes back: "edit", "recording", or "" when there is nothing."""
    covered = _latest_edit(record)["covers"]
    if any(r["id"] not in covered for r in record["recordings"]):
        return "recording"
    return "edit" if record.get("edits") else ""


def told_so_far(record: dict) -> dict:
    """What the page needs to show the story and offer to change it. `parts` comes back
    with an edit, so that it only replaces what they had in front of them."""
    return {"story": story_of(record), "parts": [r["id"] for r in record["recordings"]], "undo": _next_undo(record),
            "unfinished": any(not r["complete"] for r in record["recordings"])}


def _file(storyteller_id: str, record: dict) -> dict:
    """Write a day whose story has changed, and tell the knowledge base."""
    write_json(day_path(storyteller_id, record["day"]), record)
    knowledge.update_day(
        storyteller_id, record["day"],
        told=knowledge.fingerprint(story_of(record)),
        seconds=sum(r["seconds"] for r in record["recordings"]),
        unfinished=any(not r["complete"] for r in record["recordings"]),
        unchecked=bool(to_check(record)))
    return record


def to_check(record: dict) -> list:
    """The recordings nobody has gone over for misheard words. What they fixed by hand is right."""
    covered = _latest_edit(record)["covers"]
    return [r for r in record["recordings"] if r["complete"] and "corrections" not in r and r["id"] not in covered]


def checked(storyteller_id: str, day: str, recording: dict, text: str, corrections: list) -> None:
    """Keep what services/misheard.py made of a recording, unless it has changed meanwhile."""
    with lock_for(storyteller_id):
        record = get_day(storyteller_id, day)
        now = next((r for r in to_check(record) if r["id"] == recording["id"] and r["text"] == recording["text"]), None)
        if now:
            now.update(corrections=corrections, **({"heard": now["text"], "text": text} if corrections else {}))
            _file(storyteller_id, record)


def save_recording(storyteller_id: str, day: str, recording: dict, wav: bytes = None) -> dict:
    """Add a recording to its day, or replace it when its words have been completed."""
    if wav is not None:
        recording["audio"] = audio_path(storyteller_id, f"{day}-{recording['id']}")
        write_bytes(recording["audio"], wav, "audio/wav")
    with lock_for(storyteller_id):
        record = get_day(storyteller_id, day)
        if wav is None and recording["id"] in _taken_out(record):
            return record       # its words were completed after they had taken it out
        record["recordings"] = [r for r in record["recordings"] if r["id"] != recording["id"]] + [recording]
        record["recordings"].sort(key=lambda r: r["started"])
        return _file(storyteller_id, record)


# ── second thoughts ─────────────────────────────────────────────────────────
def edit_story(storyteller_id: str, day: str, text: str, parts: list) -> dict:
    """They fixed the words by hand, or typed the story. `parts` are the recordings they
    had in front of them; one that was added meanwhile stays, after their text."""
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(line.rstrip() for line in text.splitlines())).strip()
    with lock_for(storyteller_id):
        record = get_day(storyteller_id, day)
        known = [r["id"] for r in record["recordings"]]
        covers = [part for part in known if part in parts or part in _latest_edit(record)["covers"]]
        if text == story_of(record) and covers == known:
            return record
        record["edits"] = record.get("edits", []) + [
            {"text": text, "covers": covers, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}]
        return _file(storyteller_id, record)


def undo(storyteller_id: str, day: str) -> dict:
    """Take back the last thing they did: a recording, or a change to the words."""
    with lock_for(storyteller_id):
        record = get_day(storyteller_id, day)
        kind = _next_undo(record)
        if not kind:
            return record
        done = record["edits"] if kind == "edit" else record["recordings"]
        covered = _latest_edit(record)["covers"]
        last = done[-1] if kind == "edit" else [r for r in done if r["id"] not in covered][-1]
        done.remove(last)
        record["undone"] = record.get("undone", []) + [[kind, last]]
        return _file(storyteller_id, record)


def start_over(storyteller_id: str, day: str) -> dict:
    """Take out the whole story, so the question can be answered again from the beginning.
    Like everything they take out, it can be put back."""
    with lock_for(storyteller_id):
        record = get_day(storyteller_id, day)
        if not _next_undo(record):
            return record
        whole = {"recordings": record["recordings"], "edits": record.get("edits", [])}
        record.update(recordings=[], edits=[], undone=record.get("undone", []) + [["story", whole]])
        knowledge.update_day(storyteller_id, day, memory=None, again=True)
        return _file(storyteller_id, record)


def to_tell_again(storyteller_id: str) -> list:
    """The days whose story was taken out to be told again, and has not been yet."""
    return [d for d in reversed(knowledge.load(storyteller_id)) if d.get("again") and not d["told"]]


def put_back(storyteller_id: str, day: str) -> dict:
    """Undo the undo."""
    with lock_for(storyteller_id):
        record = get_day(storyteller_id, day)
        if not record.get("undone"):
            return record
        kind, last = record["undone"].pop()
        if kind == "story":
            record.update(last)
            return _file(storyteller_id, record)
        done = record.setdefault("edits" if kind == "edit" else "recordings", [])
        done.append(last)
        if kind == "recording":
            done.sort(key=lambda r: r["started"])
        return _file(storyteller_id, record)


def mark(storyteller_id: str, day: str, **changes) -> None:
    with lock_for(storyteller_id):
        write_json(day_path(storyteller_id, day), {**get_day(storyteller_id, day), **changes})


def read_audio(recording: dict) -> bytes:
    return read_bytes(recording["audio"])


def voice_of(storyteller_id: str, day: str):
    """The whole story in their own voice: every part of it, one after the other, as (a mark
    that changes with the story, WAV). None when nothing was said out loud."""
    record = get_day(storyteller_id, day)
    parts = tuple(r["audio"] for r in record["recordings"] if r.get("audio")) if record else ()
    return (knowledge.fingerprint(" ".join(parts)), _stitched(parts)) if parts else None


# A player asks for a story piece by piece, so the last two stay at hand.
@lru_cache(maxsize=2)
def _stitched(parts: tuple) -> bytes:
    sounds = []
    for part in parts:
        with wave.open(io.BytesIO(read_bytes(part))) as sound:
            sounds.append(sound.readframes(sound.getnframes()))
    return to_wav((b"\0" * int(BYTES_PER_SECOND * BREATH)).join(sounds))


def told_stories(storyteller_id: str) -> list:
    """The days with a story, newest first, for the list in their Storybook."""
    return [d for d in reversed(knowledge.load(storyteller_id)) if d["told"]]
