"""
The knowledge base: everything learned about one grandparent so far.

WHY THIS IS ONE JSON DOCUMENT AND NOT A VECTOR DATABASE
=======================================================
One story a day is a few hundred entries a year: far too few to need an index. More to
the point, "what should we ask tomorrow?" is a judgment, not a similarity search. There
is no query text to embed. So this follows the few-shot selector of the Startups Data
Agent: a cheap model reads the whole list and picks (services/questions.py), and the
picked stories are then loaded in full.

WHAT IS IN IT
=============
One entry per day:
  - card:        the question that was asked
  - told:        fingerprint of the story as it stands, or "" when nothing was told
  - seconds:     how long they talked
  - unfinished:  True when part of a recording still has to be transcribed
  - unchecked:   True when nobody has gone over it for misheard words (services/misheard.py)
  - memory:      the notes the model took on the story, or None. `memory["read"]` is the
                 fingerprint it read, so a story they added to later is read again.
The timeline of their life, the open threads and the known people are worked out from
those entries, never stored, so they cannot drift out of step. The stories themselves are
in the day documents (services/days.py).
"""

import hashlib
import re

from ..copilot.config import knowledge_base_path
from ..copilot.prompts import (
    CHAPTERS, MOMENTS, WEIGHTS, build_listening_prompt, build_memory_schema, build_memory_system_prompt,
    build_memory_user_message,
)
from ..shared_utils.azure_clients import get_gpt_client
from ..shared_utils.blob_factory import read_json, write_json
from ..shared_utils.reasoning_model_wrapper import memory_extraction_call
from .storytellers import day_for, lock_for

# How many names and places the live transcription is told to listen for.
MAX_SPELLINGS = 100

# Capitalized words in the family's notes are mostly names, apart from these. An ordinary
# word that slips through does no harm.
_CAPITALIZED = re.compile(r"\b[A-Z][\w'’-]+(?: [A-Z][\w'’-]+)*")
_NOT_NAMES = {"A", "After", "And", "As", "At", "Before", "But", "For", "From", "He", "Her", "His", "In", "It",
              "My", "On", "Our", "She", "Their", "There", "They", "The", "This", "We", "When", "With", "You"}


# ── the document ────────────────────────────────────────────────────────────
def load(storyteller_id: str) -> list:
    """Every day's entry, oldest first."""
    return (read_json(knowledge_base_path(storyteller_id)) or {}).get("days", [])


def update_day(storyteller_id: str, day: str, **changes) -> None:
    with lock_for(storyteller_id):
        days = load(storyteller_id)
        entry = next((d for d in days if d["day"] == day), None)
        if entry is None:
            entry = {"day": day, "told": "", "seconds": 0, "unfinished": False, "unchecked": False, "memory": None}
            days.append(entry)
            days.sort(key=lambda d: d["day"])
        entry.update(changes)
        write_json(knowledge_base_path(storyteller_id), {"days": days})


def move_day(storyteller_id: str, day: str, to: str) -> None:
    """The question of one day is asked on another. What the family passed on stays with it."""
    with lock_for(storyteller_id):
        days = load(storyteller_id)
        next(d for d in days if d["day"] == day)["day"] = to
        write_json(knowledge_base_path(storyteller_id), {"days": sorted(days, key=lambda d: d["day"])})


def fingerprint(story: str) -> str:
    return hashlib.sha256(story.encode("utf-8")).hexdigest()[:16] if story else ""


# ── reading a story into notes ──────────────────────────────────────────────
def remember(storyteller: dict, day: str, question: str, story: str) -> None:
    """Take notes on one story and file them under its day."""
    earlier = [d for d in load(storyteller["id"]) if d["day"] < day]
    notes, _cost = memory_extraction_call(
        get_gpt_client(), build_memory_system_prompt(),
        build_memory_user_message(storyteller, question, story, timeline_text(storyteller, earlier),
                                  known_people(earlier), open_threads(earlier)),
        build_memory_schema())
    update_day(storyteller["id"], day, memory={**_clean_notes(notes, day), "read": fingerprint(story)})


def _clean_notes(notes: dict, day: str) -> dict:
    """Enums are a hint to the model, not a guarantee, and everything downstream groups
    on them, so anything out of the lists is dropped here."""
    def texts(name):
        return [str(value).strip() for value in notes.get(name) or [] if str(value).strip()]

    title, summary = str(notes.get("title") or "").strip(), str(notes.get("summary") or "").strip()
    if not title or not summary:
        raise ValueError("The notes on this story have no title or no summary")
    return {
        "title": title,
        "summary": summary,
        "chapters": [chapter for chapter in texts("chapters") if chapter in CHAPTERS],
        "moments": [{"what": str(m["what"]).strip(), "kind": m.get("kind") if m.get("kind") in MOMENTS else "event",
                     "when": str(m.get("when") or "").strip(), "year": _year(m.get("year"))}
                    for m in notes.get("moments") or [] if isinstance(m, dict) and str(m.get("what") or "").strip()],
        "people": [{"name": str(p["name"]).strip(), "who": str(p.get("who") or "").strip()}
                   for p in notes.get("people") or [] if isinstance(p, dict) and str(p.get("name") or "").strip()],
        "places": texts("places"),
        "weight": notes.get("weight") if notes.get("weight") in WEIGHTS else "tender",
        "threads": [{"id": f"{day}-{number}", "thread": str(t["thread"]).strip(),
                     "their_words": str(t.get("their_words") or "").strip()}
                    for number, t in enumerate(notes.get("threads") or [], 1)
                    if isinstance(t, dict) and str(t.get("thread") or "").strip()],
        "answered_threads": texts("answered_threads"),
        "leave_alone": texts("leave_alone"),
    }


def _year(value) -> int:
    """0 stands for "nobody knows", and so does anything that is not a year."""
    return value if isinstance(value, int) and 1700 <= value <= 2100 else 0


# ── what the entries add up to ──────────────────────────────────────────────
def remembered(days: list) -> list:
    """The days we have notes on. Not a story they have taken back since."""
    return [d for d in days if d.get("memory") and d["told"]]


def known_people(days: list) -> list:
    people = {}
    for entry in remembered(days):
        for person in entry["memory"]["people"]:
            people[person["name"]] = person["who"] or people.get(person["name"], "")
    return [{"name": name, "who": who} for name, who in people.items()]


def known_places(days: list) -> list:
    return list(dict.fromkeys(place for entry in remembered(days) for place in entry["memory"]["places"]))


def open_threads(days: list) -> list:
    """Doors nobody has gone through yet. A thread is closed when a later story told it,
    or when a card followed it and got an answer."""
    closed = {thread for d in remembered(days) for thread in d["memory"]["answered_threads"]}
    closed |= {d["card"].get("thread") for d in days if d["told"]}
    return [thread for d in remembered(days) for thread in d["memory"]["threads"] if thread["id"] not in closed]


def leave_alone(storyteller: dict, days: list) -> list:
    return list(dict.fromkeys(storyteller["leave_alone"]
                              + [subject for d in remembered(days) for subject in d["memory"]["leave_alone"]]))


def timeline(storyteller: dict, days: list) -> list:
    """Their life a decade at a time, in the order it was lived: [{years, moments}]. When
    we know the year they were born, decades nobody has heard about are in it too, with no
    moments. Filling those is what the questions are for."""
    born = storyteller["born"]
    decades = {decade: [] for decade in range(born // 10 * 10, int(day_for(storyteller)[:4]) + 1, 10)} if born else {}
    for day in remembered(days):
        for moment in day["memory"]["moments"]:
            decades.setdefault(moment["year"] // 10 * 10, []).append({**moment, "day": day["day"]})
    undated = decades.pop(0, [])

    def years(decade):
        if not born:
            return f"{decade}s"
        if decade + 9 < born:
            return f"{decade}s, before they were born"
        return f"{decade}s, age {max(decade - born, 0)} to {decade + 9 - born}"

    return [{"years": years(decade), "moments": sorted(decades[decade], key=lambda m: m["year"])}
            for decade in sorted(decades)] + ([{"years": "Year not known", "moments": undated}] if undated else [])


def timeline_text(storyteller: dict, days: list) -> str:
    """The timeline as the models read it."""
    def describe(moment):
        when = [f"about {moment['year']}"] * bool(moment["year"]) + [f'"{moment["when"]}"'] * bool(moment["when"])
        return f"- [{moment['kind']}] {moment['what']}" + (f" ({', '.join(when)})" if when else "")

    return "\n".join(line for part in timeline(storyteller, days) for line in (
        f"{part['years']}:{'' if part['moments'] else ' nothing yet'}", *map(describe, part["moments"]))) or "Nothing yet."


def chapters_told(days: list) -> str:
    """How much of each chapter has been told, and so how close the next card may come."""
    lines = []
    for chapter, meaning in CHAPTERS.items():
        told = [d for d in remembered(days) if chapter in d["memory"]["chapters"]]
        minutes = round(sum(d["seconds"] for d in told) / 60)
        amount = f"{len(told)} told, about {minutes} min: go closer into what they said" if told else "untold: keep it broad"
        lines.append(f"- {chapter} ({amount}): {meaning}")
    return "\n".join(lines)


def listening_hints(storyteller: dict, question: str) -> dict:
    """What the live transcription should expect to hear. The names and places from
    earlier stories, newest first, and from the family's notes get it to spell them the
    family's way."""
    names = []
    for entry in reversed(remembered(load(storyteller["id"]))):
        names += [person["name"] for person in entry["memory"]["people"]] + entry["memory"]["places"]
    # In a long talk every sentence starts with a capital, so names from the middle of one come first.
    found = [(m.start() == 0 or bool(re.search(r"[.!?…\n]\s*$", storyteller["about"][:m.start()][-4:])), m[0])
             for m in _CAPITALIZED.finditer(storyteller["about"])]
    names += [name for _starts, name in sorted(found, key=lambda f: f[0]) if name not in _NOT_NAMES]
    return {"prompt": build_listening_prompt(question), "languages": storyteller["languages"],
            "spellings": list(dict.fromkeys(names))[:MAX_SPELLINGS]}
