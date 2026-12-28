"""
What happens after a story, while nobody is waiting for it.

`catch_up` goes through what is stored and does whatever is still missing:
  1. transcribes again any recording whose words were cut short,
  2. corrects words that were misheard,
  3. takes notes on new and changed stories, which also writes their summary,
  4. writes fresh question cards once something new has been learned, from a story or
     from the family's notes.

Because it only looks at what is missing, it can run at any time and any number of
times. It runs after a story, when a page is opened and when the app starts, so whatever
fails or is cut off by a restart is put right by a later run.
"""

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..shared_utils.azure_clients import aoai_configured
from . import days, knowledge, misheard, questions, storytellers
from .transcription import from_wav, transcribe_again

# Seconds to wait after a story: people often tap the microphone again to add something.
AFTER_A_STORY = 60

# How many times a recording is transcribed again before we settle for what we have. Not
# counting the times Azure could not be reached.
MAX_TRIES = 3

# What fails is left alone for this long, and for twice as long after every further
# failure. Azure opens the page every five minutes to keep the app awake, so without this
# a story that the content filter refuses would be sent, and paid for, 288 times a day.
FIRST_WAIT = 10 * 60

# One at a time, so no story is ever read twice at once. Nobody is waiting for this.
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="catch-up")
_lock = threading.Lock()
_queued = set()
_failed = {}        # what failed, and with what to go on -> (how long to leave it, until when)


def soon(storyteller_id: str, after: float = 0) -> None:
    """Queue a catch-up, unless one is already waiting to start."""
    with _lock:
        if storyteller_id in _queued:
            return
        _queued.add(storyteller_id)
    timer = threading.Timer(after, _pool.submit, (_run, storyteller_id))
    timer.daemon = True
    timer.start()


def _run(storyteller_id: str) -> None:
    with _lock:
        _queued.discard(storyteller_id)
    try:
        if aoai_configured():
            catch_up(storytellers.get(storyteller_id))
    except Exception as e:  # noqa: BLE001 - storage was away; the next run starts from the top
        print(f"[catch-up] {type(e).__name__}: {e}")


def _attempt(what: str, given: str, work, *args) -> None:
    """One step failing must not stop the others. It is tried again on a later run, or on
    the very next one when there is something new to go on (`given`)."""
    wait, until = _failed.get((what, given), (0, 0))
    if time.monotonic() < until:
        return
    try:
        work(*args)
        _failed.pop((what, given), None)
    except Exception as e:  # noqa: BLE001
        wait = 2 * wait or FIRST_WAIT
        _failed[what, given] = wait, time.monotonic() + wait
        print(f"[catch-up] could not {what}, leaving it for {wait // 60} minutes: {type(e).__name__}: {e}")


def catch_up(storyteller: dict) -> None:
    storyteller_id = storyteller["id"]

    for entry in knowledge.load(storyteller_id):
        if entry["unfinished"]:
            _attempt(f"finish transcribing {storyteller_id} on {entry['day']}", entry["told"],
                     _finish_transcribing, storyteller, entry["day"])

    for entry in knowledge.load(storyteller_id):
        if entry["told"] and entry.get("unchecked"):
            _attempt(f"check the words of {storyteller_id} on {entry['day']}", entry["told"],
                     misheard.look_again, storyteller, entry["day"])

    for entry in knowledge.load(storyteller_id):
        if entry["told"] and (entry["memory"] or {}).get("read") != entry["told"]:
            _attempt(f"take notes on {storyteller_id} on {entry['day']}", entry["told"],
                     _take_notes, storyteller, entry["day"])

    so_far = knowledge.load(storyteller_id)
    if not questions.deck_is_current(storyteller, so_far):
        _attempt(f"write new questions for {storyteller_id}",
                 questions.last_story_mark(so_far) + questions.notes_mark(storyteller),
                 questions.draft_deck, storyteller, so_far,
                 lambda day: days.story_of(days.get_day(storyteller_id, day)))


def _finish_transcribing(storyteller: dict, day: str) -> None:
    record = days.get_day(storyteller["id"], day)
    hints = knowledge.listening_hints(storyteller, record["card"]["question"])
    for recording in record["recordings"]:
        if recording["complete"]:
            continue
        text, timing, complete = asyncio.run(transcribe_again(from_wav(days.read_audio(recording)), **hints))
        tries = recording.get("tries", 0) + 1
        if not complete and len(text) <= len(recording["text"]):
            text, timing = recording["text"], recording.get("timing", [])
        days.save_recording(storyteller["id"], day, {
            **recording,
            "text": text,
            "timing": timing,
            "complete": complete or tries >= MAX_TRIES,
            "tries": tries,
        })


def _take_notes(storyteller: dict, day: str) -> None:
    record = days.get_day(storyteller["id"], day)
    knowledge.remember(storyteller, day, record["card"]["question"], days.story_of(record))
