"""
Where in a recording something was said, so that an answer in the chat plays just that part.

The live transcription says which words belong to a stretch of sound, not when each word was
said. PauseFinder knows to a tenth of a second when they were speaking, though. So the words of
a stretch are spread over the time they spoke in it, the long words taking longer, which puts
every word within a second or two of its place. A clip then begins and ends at the nearest pause.

The words on the page may have been changed since, by hand or by services/misheard.py, so they
are first matched with the words that came from the sound.
"""

import re
from bisect import bisect_left
from difflib import SequenceMatcher

from . import days

# How far outside or inside the estimate a clip may begin or end at a pause, and what it gets
# without one. Tried on real speech with known times: starts were 0.4 seconds off on average,
# 2.6 too early at worst and never too late.
TO_A_PAUSE = 2.5
INWARD = 1.6
WITHOUT_ONE = 0.8

# How much of a quote has to be in the story, in case the model did not copy it exactly.
ENOUGH = 0.7


def find(record: dict, quote: str):
    """The part of the story this quote is from: {"quote": as it is in the story, "start", "end"},
    in seconds of days.voice_of. Without a start when it was typed. None when nobody said it."""
    words = days.story_of(record).split()
    place = _place_of(_plain(quote.split()), _plain(words))
    if place is None:
        return None
    first, last = place
    found = {"quote": " ".join(words[first:last + 1])}
    spoken, voices = _spoken(record)
    heard = _matching(_plain(words), [word for word, _start, _end in spoken])
    known = [heard[n] for n in range(first, last + 1) if n in heard]
    if 2 * len(known) < last - first + 1:
        return found
    # A changed word at either end of the quote still has its time: the ones around it know it.
    start = max(known[0] - (next(n for n in range(first, last + 1) if n in heard) - first), 0)
    end = min(known[-1] + last - next(n for n in range(last, first - 1, -1) if n in heard), len(spoken) - 1)
    return {**found, **_clip(spoken[start][1], spoken[end][2], voices)}


def _plain(words: list) -> list:
    return [re.sub(r"\W", "", word).lower() or word for word in words]


def _place_of(quote: list, story: list):
    """(first, last) word of the quote in the story."""
    if not quote:
        return None
    for n in range(len(story) - len(quote) + 1):
        if story[n:n + len(quote)] == quote:
            return n, n + len(quote) - 1
    blocks = [b for b in SequenceMatcher(None, quote, story, autojunk=False).get_matching_blocks() if b.size]
    if not blocks:
        return None
    main = max(blocks, key=lambda b: b.size)
    near = [b for b in blocks if abs((b.b - b.a) - (main.b - main.a)) <= len(quote) // 4 + 2]
    if sum(b.size for b in near) < ENOUGH * len(quote):
        return None
    return near[0].b, near[-1].b + near[-1].size - 1


def _matching(story: list, spoken: list) -> dict:
    """Word of the story -> the word that was heard there."""
    if story == spoken:
        return dict(enumerate(range(len(story))))
    return {block.a + n: block.b + n for block in SequenceMatcher(None, story, spoken, autojunk=False).get_matching_blocks()
            for n in range(block.size)}


def _spoken(record: dict) -> tuple:
    """Every word that was said, [(word, start, end)], and the times somebody was speaking."""
    spoken, voices, offset = [], [], 0.0
    for recording in record["recordings"]:
        if not recording.get("audio"):
            continue
        for text, times in recording.get("timing", []):
            times = [(offset + start, offset + end) for start, end in times]
            voices += times
            spoken += _spread(text.split(), times)
        offset += recording["seconds"] + days.BREATH
    return spoken, voices


def _spread(words: list, times: list) -> list:
    if not words or not times:
        return []
    ends, total = [], 0.0       # speaking time used up at the end of each stretch
    for start, end in times:
        total += end - start
        ends.append(total)
    each = total / sum(len(word) + 1 for word in words)

    def moment(speaking, last):
        n = min(bisect_left(ends, speaking + (-1e-6 if last else 1e-6)), len(ends) - 1)
        return times[n][1] - (ends[n] - speaking)

    placed, used = [], 0.0
    for word, plain in zip(words, _plain(words)):
        length = (len(word) + 1) * each
        placed.append((plain, moment(used, False), moment(used + length, True)))
        used += length
    return placed


def _clip(start: float, end: float, voices: list) -> dict:
    begins = [s for s, _e in voices if start - TO_A_PAUSE <= s <= start + INWARD]
    stops = [e for _s, e in voices if end - INWARD <= e <= end + TO_A_PAUSE]
    begin = min(begins, key=lambda s: abs(s - start)) - 0.2 if begins else start - WITHOUT_ONE
    stop = min(stops, key=lambda e: abs(e - end)) + 0.3 if stops else end + WITHOUT_ONE
    return {"start": round(max(begin, 0), 1), "end": round(stop, 1)}
