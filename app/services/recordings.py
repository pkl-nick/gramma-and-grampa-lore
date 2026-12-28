"""
Recordings in progress: one for each press of the microphone.

A recording does not belong to the browser's connection. Wi-Fi drops, iPads lock, people
walk off without tapping "done", and none of that may cost them a story:
  - The browser keeps everything it recorded until we say it is saved. When it connects
    again we tell it how much we have, and it sends the rest. After a restart of this
    app that is simply all of it.
  - When nothing has been heard for a few minutes, the recording ends and saves itself.
  - Saving is tried until it works.

The family's own talks on the admin page are recorded in the same way (`open_notes`). Only
where the words go is different.

Everything here runs on the event loop of the one worker process.
"""

import asyncio
import re
import time
from functools import partial

from ..copilot.prompts import build_notes_listening_prompt
from . import catch_up, days, knowledge, notes, storytellers
from .transcription import BYTES_PER_SECOND, LiveTranscript, to_wav

# End a recording by itself after this long without a voice, or at this length.
QUIET_LIMIT = 180
LONGEST = 60 * 60

# The family talks things over, looks for a photo, makes coffee.
NOTES_QUIET_LIMIT = 15 * 60
NOTES_LONGEST = 2 * 60 * 60
# Nobody tries again later to complete the words of these, so wait longer for the last ones.
NOTES_PATIENCE = 120

# Seconds between looks at the clock, and between tries to save.
CHECK = 5
TRY_AGAIN = 5

_open = {}


class Recording:
    """`save(recording, complete)` files it, and returns what the browser gets to know."""

    def __init__(self, recording_id: str, storyteller: dict, hints: dict, save, for_notes: bool = False):
        self.id, self.storyteller, self.for_notes = recording_id, storyteller, for_notes
        self.started = storytellers.now_for(storyteller).isoformat(timespec="seconds")
        self.transcript = LiveTranscript(**hints)
        self.story = None           # what `save` returned, once this one is saved
        self.telling = None         # the task sending words to the browser
        self._save = save
        self._done = asyncio.Event()
        self._life = asyncio.create_task(self._until_saved())

    def done(self) -> None:
        """They tapped the button, or closed the page."""
        self._done.set()

    async def _until_saved(self) -> None:
        while not self._done.is_set() and not self._ran_out():
            try:
                await asyncio.wait_for(self._done.wait(), CHECK)
            except TimeoutError:
                pass
        complete = await self.transcript.finish(**({"patience": NOTES_PATIENCE} if self.for_notes else {}))
        while self.story is None:
            try:
                self.story = await asyncio.to_thread(self._save, self, complete)
            except Exception as e:  # noqa: BLE001
                print(f"[recordings] could not save, trying again: {type(e).__name__}: {e}")
                await asyncio.sleep(TRY_AGAIN)
        _open.pop(self.id, None)
        self.transcript.changed.set()       # wakes the task that tells the browser

    def _ran_out(self) -> bool:
        quiet, longest = (NOTES_QUIET_LIMIT, NOTES_LONGEST) if self.for_notes else (QUIET_LIMIT, LONGEST)
        return time.monotonic() - self.transcript.last_sign > quiet or self.transcript.seconds() > longest


async def _opened(recording_id: str, prepare) -> Recording:
    """The recording with this id: the one in progress, or a new one."""
    if recording_id not in _open:
        prepared = await asyncio.to_thread(prepare)
        if recording_id not in _open:
            _open[recording_id] = Recording(recording_id, **prepared)
    return _open[recording_id]


# ── a story ─────────────────────────────────────────────────────────────────
async def open_recording(storyteller_id: str, day: str, recording_id: str) -> Recording:
    def prepare():
        storyteller = storytellers.get(storyteller_id)
        record = days.get_day(storyteller_id, day) or days.today_for(storyteller)
        return {"storyteller": storyteller, "save": partial(_save_story, record["day"]),
                "hints": knowledge.listening_hints(storyteller, record["card"]["question"])}
    return await _opened(recording_id, prepare)


def _save_story(day: str, recording: Recording, complete: bool) -> dict:
    """File the recording under its day. Returns what the day's story is now."""
    storyteller_id, transcript = recording.storyteller["id"], recording.transcript
    text = transcript.text()
    if complete and not text:           # they never said anything
        return days.told_so_far(days.get_day(storyteller_id, day))
    record = days.save_recording(storyteller_id, day, {
        "id": recording.id, "started": recording.started, "seconds": transcript.seconds(),
        "text": text, "timing": transcript.timing(), "complete": complete,
    }, wav=to_wav(bytes(transcript.audio)))
    print(f"[recordings] saved {transcript.seconds():.0f}s for {storyteller_id} on {day}"
          + ("" if complete else " (some words still to be transcribed)"))
    catch_up.soon(storyteller_id, after=catch_up.AFTER_A_STORY)
    return days.told_so_far(record)


def already_saved(storyteller_id: str, day: str, recording_id: str, size: int):
    """The day's story, when a recording of this many bytes has been saved already: it
    ended by itself while the browser was away. None when there is more to send."""
    if recording_id in _open:
        return None
    record = days.get_day(storyteller_id, day) or {"recordings": []}
    saved = next((r for r in record["recordings"] if r["id"] == recording_id), None)
    if saved and size <= round(saved["seconds"] * BYTES_PER_SECOND):
        return days.told_so_far(record)
    return None


# ── the family's notes ──────────────────────────────────────────────────────
async def open_notes(storyteller_id: str, field: str, recording_id: str) -> Recording:
    def prepare():
        storyteller = storytellers.get(storyteller_id)
        hints = knowledge.listening_hints(storyteller, "")
        return {"storyteller": storyteller, "save": partial(_save_notes, field), "for_notes": True,
                "hints": {**hints, "prompt": build_notes_listening_prompt(storyteller["name"])}}
    return await _opened(recording_id, prepare)


def _save_notes(field: str, recording: Recording, complete: bool) -> dict:
    storyteller_id, transcript = recording.storyteller["id"], recording.transcript
    text = transcript.text()
    if complete and not text:
        return notes.result(storyteller_id, field)
    saved = notes.add(storyteller_id, field, recording.id, text, len(transcript.audio), complete,
                      to_wav(bytes(transcript.audio)))
    print(f"[recordings] saved {transcript.seconds():.0f}s of notes about {storyteller_id}"
          + ("" if complete else " (some words are missing)"))
    catch_up.soon(storyteller_id, after=catch_up.AFTER_A_STORY)
    return saved


def notes_already_saved(storyteller_id: str, field: str, recording_id: str, size: int):
    return None if recording_id in _open else notes.already_saved(storyteller_id, field, recording_id, size)


# An id becomes part of a file name.
_ID = re.compile(r"[\w-]{1,64}")


def is_an_id(value) -> bool:
    return isinstance(value, str) and bool(_ID.fullmatch(value))
