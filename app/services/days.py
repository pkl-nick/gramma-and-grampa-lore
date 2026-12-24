"""
One document per day: the question that was asked and the story that was told.

These documents are the source of truth. The knowledge base, the deck and the summaries
are all made from them.
"""

from ..copilot.config import audio_path, day_path
from ..shared_utils.blob_factory import read_bytes, read_json, write_bytes, write_json
from . import knowledge, questions
from .storytellers import day_for, lock_for


def today_for(storyteller: dict) -> dict:
    """Today's document, drawing a question the first time anyone looks."""
    storyteller_id, day = storyteller["id"], day_for(storyteller)
    with lock_for(storyteller_id):
        record = get_day(storyteller_id, day)
        if record is None:
            record = {"day": day, "card": questions.draw_card(storyteller), "recordings": []}
            write_json(day_path(storyteller_id, day), record)
            knowledge.update_day(storyteller_id, day, card=record["card"])
    return record


def question_for(storyteller: dict, day: str) -> dict:
    """The document to show. An email that is opened late leads to the question that was
    in it, for as long as nobody has answered that one. Everything else leads to today's."""
    waiting = any(d["day"] == day and not d["told"] for d in knowledge.load(storyteller["id"]))
    return get_day(storyteller["id"], day) if waiting else today_for(storyteller)


def can_change_question(record: dict) -> bool:
    """Not once they have answered it, or have it in their mailbox."""
    return not record["recordings"] and not record.get("sent")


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
    return "\n\n".join(r["text"] for r in record["recordings"] if r["text"])


def save_recording(storyteller_id: str, day: str, recording: dict, wav: bytes = None) -> dict:
    """Add a recording to its day, or replace it when its words have been completed."""
    if wav is not None:
        recording["audio"] = audio_path(storyteller_id, f"{day}-{recording['id']}")
        write_bytes(recording["audio"], wav, "audio/wav")
    with lock_for(storyteller_id):
        record = get_day(storyteller_id, day)
        record["recordings"] = [r for r in record["recordings"] if r["id"] != recording["id"]] + [recording]
        record["recordings"].sort(key=lambda r: r["started"])
        write_json(day_path(storyteller_id, day), record)
        knowledge.update_day(
            storyteller_id, day,
            told=knowledge.fingerprint(story_of(record)),
            seconds=sum(r["seconds"] for r in record["recordings"]),
            unfinished=any(not r["complete"] for r in record["recordings"]))
    return record


def mark(storyteller_id: str, day: str, **changes) -> None:
    with lock_for(storyteller_id):
        write_json(day_path(storyteller_id, day), {**get_day(storyteller_id, day), **changes})


def read_audio(recording: dict) -> bytes:
    return read_bytes(recording["audio"])


def told_stories(storyteller_id: str) -> list:
    """The days with a story, newest first, for the list in their Storybook."""
    return [d for d in reversed(knowledge.load(storyteller_id)) if d["told"]]
