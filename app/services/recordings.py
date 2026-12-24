"""
Recordings in progress: one for each press of the microphone.

A recording does not belong to the browser's connection. Wi-Fi drops, iPads lock, people
walk off without tapping "done", and none of that may cost them a story:
  - The browser keeps everything it recorded until we say it is saved. When it connects
    again we tell it how much we have, and it sends the rest. After a restart of this
    app that is simply all of it.
  - When nothing has been heard for a few minutes, the recording ends and saves itself.
  - Saving is tried until it works.

Everything here runs on the event loop of the one worker process.
"""

import asyncio
import time

from . import catch_up, days, knowledge, storytellers
from .transcription import BYTES_PER_SECOND, LiveTranscript, to_wav

# End a recording by itself after this long without a voice, or at this length.
QUIET_LIMIT = 180
LONGEST = 60 * 60

# Seconds between looks at the clock, and between tries to save.
CHECK = 5
TRY_AGAIN = 5

_open = {}


class Recording:
    def __init__(self, recording_id: str, storyteller: dict, day: str, hints: dict):
        self.id, self.storyteller, self.day = recording_id, storyteller, day
        self.started = storytellers.now_for(storyteller).isoformat(timespec="seconds")
        self.transcript = LiveTranscript(**hints)
        self.story = None           # days.told_so_far, once this one is saved
        self.telling = None         # the task sending words to the browser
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
        complete = await self.transcript.finish()
        while self.story is None:
            try:
                self.story = await asyncio.to_thread(self._save, complete)
            except Exception as e:  # noqa: BLE001
                print(f"[recordings] could not save, trying again: {type(e).__name__}: {e}")
                await asyncio.sleep(TRY_AGAIN)
        _open.pop(self.id, None)
        self.transcript.changed.set()       # wakes the task that tells the browser

    def _ran_out(self) -> bool:
        return (time.monotonic() - self.transcript.last_sign > QUIET_LIMIT
                or self.transcript.seconds() > LONGEST)

    def _save(self, complete: bool) -> dict:
        """File the recording under its day. Returns what the day's story is now."""
        storyteller_id, text = self.storyteller["id"], self.transcript.text()
        if complete and not text:           # they never said anything
            return days.told_so_far(days.get_day(storyteller_id, self.day))
        record = days.save_recording(storyteller_id, self.day, {
            "id": self.id, "started": self.started, "seconds": self.transcript.seconds(),
            "text": text, "complete": complete,
        }, wav=to_wav(bytes(self.transcript.audio)))
        print(f"[recordings] saved {self.transcript.seconds():.0f}s for {storyteller_id} on {self.day}"
              + ("" if complete else " (some words still to be transcribed)"))
        catch_up.soon(storyteller_id, after=catch_up.AFTER_A_STORY)
        return days.told_so_far(record)


async def open_recording(storyteller_id: str, day: str, recording_id: str) -> Recording:
    """The recording with this id: the one in progress, or a new one."""
    if recording_id not in _open:
        prepared = await asyncio.to_thread(_prepare, storyteller_id, day)
        if recording_id not in _open:
            _open[recording_id] = Recording(recording_id, *prepared)
    return _open[recording_id]


def _prepare(storyteller_id: str, day: str) -> tuple:
    storyteller = storytellers.get(storyteller_id)
    record = days.get_day(storyteller_id, day) or days.today_for(storyteller)
    return storyteller, record["day"], knowledge.listening_hints(storyteller, record["card"]["question"])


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
