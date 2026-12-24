"""
What the family knows, told out loud on the admin page instead of typed.

A long talk is saved here the moment it ends, with its sound, and not when somebody
remembers to press Save. The words go to the end of what is already in the box, where they
can be changed like anything that was typed.
"""

import re

from ..copilot.config import notes_audio_path
from ..shared_utils.blob_factory import write_bytes
from . import storytellers

# The boxes that can be filled by talking, and what goes between two pieces.
BETWEEN = {"about": "\n\n", "leave_alone": "\n"}

# How many recordings are remembered by id, for a browser that comes back after a while.
REMEMBERED = 20


def in_the_box(storyteller: dict, field: str) -> str:
    value = storyteller[field]
    return value if isinstance(value, str) else "\n".join(value)


def write(storyteller: dict, field: str, text: str) -> dict:
    """The storyteller with this text in the box."""
    if field == "leave_alone":
        return {**storyteller, field: [line.strip() for line in text.splitlines() if line.strip()]}
    return {**storyteller, field: text.strip()}


def _as_lines(text: str) -> str:
    """One subject on each line: a sentence is a subject."""
    return "\n".join(s.strip().rstrip(".") for s in re.split(r"(?<=[.!?…])\s+", text) if s.strip(" ."))


def add(storyteller_id: str, field: str, recording_id: str, text: str, size: int, complete: bool, wav: bytes) -> dict:
    """Keep a recording and put its words in the box. When it was saved before, because the
    connection was gone for a long time, the longer version takes the place of the first."""
    audio = notes_audio_path(storyteller_id, recording_id)
    write_bytes(audio, wav, "audio/wav")
    added = _as_lines(text) if field == "leave_alone" else text
    with storytellers.lock_for(storyteller_id):
        person = storytellers.get(storyteller_id)
        box, before = in_the_box(person, field), person["dictated"].get(recording_id, {}).get("added")
        if before and before in box:
            box = box.replace(before, added, 1)
        else:
            box = BETWEEN[field].join(part for part in (box, added) if part)
        saved = {"field": field, "added": added, "bytes": size, "complete": complete, "audio": audio}
        dictated = {**{k: v for k, v in person["dictated"].items() if k != recording_id}, recording_id: saved}
        storytellers.save({**write(person, field, box), "dictated": dict(list(dictated.items())[-REMEMBERED:])})
    return result(storyteller_id, field, saved)


def result(storyteller_id: str, field: str, saved: dict = None) -> dict:
    """What the page needs to know once a recording is over."""
    return {"box": in_the_box(storytellers.get(storyteller_id), field), "added": saved["added"] if saved else "",
            "unfinished": bool(saved) and not saved["complete"]}


def already_saved(storyteller_id: str, field: str, recording_id: str, size: int):
    """As recordings.already_saved: None when there is more to send."""
    saved = storytellers.get(storyteller_id)["dictated"].get(recording_id)
    return result(storyteller_id, field, saved) if saved and size <= saved["bytes"] else None
