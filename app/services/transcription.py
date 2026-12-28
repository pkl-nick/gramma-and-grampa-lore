"""
Live transcription: their voice in, their words out while they are still talking.

HOW IT WORKS
============
The browser sends the microphone's audio to us, and we pass it on to gpt-live-transcribe
over a realtime session. Words come back about as fast as they are said.

That model never decides on its own that a sentence is over. PauseFinder listens for
pauses, and at each one we "commit": the words so far become final and a new passage
starts. Older people pause to think, so the pause it waits for is a long one.

WHY THE WHOLE RECORDING STAYS IN MEMORY
=======================================
A story that is lost halfway will not be told the same way again. So audio is never
passed straight through: it goes into `audio`, and the sender reads from there. When the
connection to Azure drops, the next one starts again at the first passage that was not
final, a few times faster than real time, while the person simply keeps talking.
"""

import asyncio
import base64
import io
import math
import time
import wave
from array import array
from collections import deque
from dataclasses import dataclass, field

from ..copilot.config import COPILOT_CONFIG
from ..shared_utils.azure_clients import get_live_client

# 16-bit mono at 24 kHz: the one raw format the realtime API takes.
SAMPLE_RATE = 24000
BYTES_PER_SECOND = SAMPLE_RATE * 2
FRAME_SECONDS = 0.1
FRAME_BYTES = int(BYTES_PER_SECOND * FRAME_SECONDS)

# How much faster than real time audio is sent when catching up.
CATCH_UP_SPEED = 5

# A new paragraph after a pause this long, or once the current one has this many words.
PARAGRAPH_PAUSE = 3.5
PARAGRAPH_WORDS = 90


class PauseFinder:
    """Decides where a passage ends, a tenth of a second at a time."""

    QUIET_TO_END = 2.0          # a pause this long ends a passage
    LONG_PASSAGE = 45.0         # after this, any small pause will do
    SMALL_PAUSE = 0.3
    LONGEST_PASSAGE = 75.0      # and after this, no pause is needed

    # Loudness on the 16-bit scale. Anything above twice the background noise counts as
    # speech, but the bar never drops below a silent room or rises to a normal voice.
    LOWEST_BAR, HIGHEST_BAR = 180, 900

    def __init__(self):
        self._levels = deque(maxlen=100)    # the last ten seconds
        self.quiet = 0.0                    # how long the current silence has lasted
        self.start_passage()

    def start_passage(self) -> None:
        self.length = self.speech = 0.0

    def hear(self, frame: bytes) -> bool:
        """Take in one frame. Returns whether they were speaking."""
        samples = array("h", frame)
        level = math.sqrt(math.sumprod(samples, samples) / len(samples))
        self._levels.append(level)
        background = sorted(self._levels)[len(self._levels) // 10]
        speaking = level > min(max(self.LOWEST_BAR, 2.2 * background), self.HIGHEST_BAR)
        self.length += FRAME_SECONDS
        if speaking:
            self.speech += FRAME_SECONDS
            self.quiet = 0.0
        else:
            self.quiet += FRAME_SECONDS
        return speaking

    def passage_is_over(self) -> bool:
        return (self.speech >= 0.3 and self.quiet >= self.QUIET_TO_END
                or self.length >= self.LONG_PASSAGE and self.quiet >= self.SMALL_PAUSE
                or self.length >= self.LONGEST_PASSAGE)


@dataclass(eq=False)
class Passage:
    """What was said between two pauses. `start` and `end` are positions in the audio."""
    start: int
    end: int = None             # None while they are still saying it
    text: str = ""
    final: bool = False
    spoken: bool = False        # we heard a voice in it
    pause: float = 0.0          # how long they were quiet before it
    failures: int = 0
    voice: list = field(default_factory=list)       # when they were speaking: [start, end] in seconds


@dataclass
class _Session:
    """What only makes sense within one connection to Azure."""
    connection: object
    items: dict = field(default_factory=dict)           # the service's item id -> Passage
    committed: deque = field(default_factory=deque)     # committed, not yet confirmed
    heard: set = field(default_factory=set)             # passages with words from this connection


class LiveTranscript:
    """One recording being transcribed. Create it inside a running event loop."""

    # Settings the service may turn down without the session being any less usable.
    OPTIONAL = ("delay", "keywords", "prompt", "languages")

    def __init__(self, prompt: str = "", spellings: list = (), languages: list = ()):
        self.audio = bytearray()
        self.passages = [Passage(start=0)]
        self.changed = asyncio.Event()      # new words, or trouble starting or ending
        self.trouble = False                # Azure cannot be reached right now
        self.last_sign = time.monotonic()   # when we last heard a voice or got a word
        self._pauses = PauseFinder()
        self._analysed = 0                  # bytes PauseFinder has been through
        self._more_audio = asyncio.Event()
        self._finished = False
        self._gave_up = False
        self._changed_from = 0
        self._settings = {
            "model": COPILOT_CONFIG["live_transcribe_deployment"],
            "delay": "low",
            # A keyword with a line break or an angle bracket in it is refused.
            "keywords": [word for word in (" ".join(w.translate({60: None, 62: None}).split())[:60]
                                           for w in spellings) if word],
            "prompt": prompt,
            "languages": list(languages),
        }
        self._settings = {name: value for name, value in self._settings.items() if value}
        self._running = asyncio.create_task(self._run())

    # ── audio in ────────────────────────────────────────────────────────────
    def hear(self, pcm: bytes) -> None:
        """Take in audio, in pieces of any size."""
        self.audio += pcm
        while len(self.audio) - self._analysed >= FRAME_BYTES:
            frame = bytes(self.audio[self._analysed:self._analysed + FRAME_BYTES])
            self._analysed += FRAME_BYTES
            passage, quiet_before = self.passages[-1], self._pauses.quiet
            if self._pauses.hear(frame):
                self.last_sign = time.monotonic()
                if not passage.spoken:
                    passage.spoken, passage.pause = True, quiet_before
                self._speaking(passage)
            if self._pauses.passage_is_over():
                passage.end = self._analysed
                self.passages.append(Passage(start=self._analysed))
                self._pauses.start_passage()
        self._more_audio.set()

    def _speaking(self, passage: Passage) -> None:
        """Add the last frame to the times they were speaking, over gaps too short to be a pause."""
        end = round(self._analysed / BYTES_PER_SECOND, 1)
        start = round(end - FRAME_SECONDS, 1)
        if passage.voice and start - passage.voice[-1][1] <= PauseFinder.SMALL_PAUSE:
            passage.voice[-1][1] = end
        else:
            passage.voice.append([start, end])

    async def finish(self, patience: float = 15) -> bool:
        """They are done. Waits for the last words, and returns whether every word made
        it: if not, the recording can be transcribed again from the saved audio."""
        self.passages[-1].end = len(self.audio) - len(self.audio) % 2
        self._finished = True
        self._more_audio.set()
        try:
            await asyncio.wait_for(self._running, patience)
        except TimeoutError:
            print(f"[live] gave up waiting for the last words after {patience:.0f}s")
        return all(passage.final for passage in self.passages) and not self._gave_up

    # ── words out ───────────────────────────────────────────────────────────
    def layout(self) -> list:
        """Every passage in order, each marked when it should start a new paragraph."""
        rows, before, words = [], "", 0
        for passage in self.passages:
            ended = before.rstrip("\"'”’)").endswith((".", "!", "?", "…"))
            paragraph = ended and (passage.pause >= PARAGRAPH_PAUSE or words >= PARAGRAPH_WORDS)
            text = passage.text.strip()
            rows.append({"text": text, "final": passage.final, "paragraph": paragraph})
            if text:
                before = text
                words = (0 if paragraph else words) + len(before.split())
        return rows

    def text(self) -> str:
        story = ""
        for row in self.layout():
            if row["text"]:
                story += ("" if not story else "\n\n" if row["paragraph"] else " ") + row["text"]
        return story

    def timing(self) -> list:
        """What was said when: (words, [[start, end], ...]) for every passage. See services/clips.py."""
        return [[p.text.strip(), p.voice] for p in self.passages if p.text.strip()]

    def start_over(self) -> None:
        """Someone new is watching: the next take_changes gives them everything."""
        self._changed_from = 0
        self.changed.set()

    def take_changes(self) -> dict:
        """The passages from the first one that changed since the last call."""
        start, self._changed_from = self._changed_from, len(self.passages)
        self.changed.clear()
        return {"from": start, "passages": self.layout()[start:]}

    def seconds(self) -> float:
        return len(self.audio) / BYTES_PER_SECOND

    def _has_changed(self, passage: Passage) -> None:
        self._changed_from = min(self._changed_from, self.passages.index(passage))
        self.changed.set()

    def _set_trouble(self, trouble: bool) -> None:
        if self.trouble != trouble:
            self.trouble = trouble
            self.changed.set()

    # ── the connection to Azure ─────────────────────────────────────────────
    def _done(self) -> bool:
        return self._finished and all(passage.final for passage in self.passages)

    async def _run(self) -> None:
        """Hold a session open until every passage is final, over as many connections as
        that takes."""
        wait = 0.5
        while not self._done():
            finals = sum(passage.final for passage in self.passages)
            try:
                async with get_live_client().realtime.connect(
                        extra_query={"intent": "transcription"}) as connection:
                    async with asyncio.timeout(10):
                        await self._configure(connection)
                    self._set_trouble(False)
                    session = _Session(connection)
                    async with asyncio.TaskGroup() as both:
                        both.create_task(self._send(session))
                        both.create_task(self._receive(session))
            except Exception as error:
                if isinstance(error, ExceptionGroup):
                    error = error.exceptions[0]
                print(f"[live] connection lost: {type(error).__name__}: {error}")
                self._set_trouble(True)
                wait = 0.5 if sum(p.final for p in self.passages) > finals else min(wait * 2, 5)
                await asyncio.sleep(wait)

    async def _configure(self, connection) -> None:
        """Describe the session, and wait until it is accepted: audio sent earlier would
        be handled with the wrong settings."""
        while True:
            await connection.session.update(session={
                "type": "transcription",
                "audio": {"input": {
                    "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                    "transcription": self._settings,
                    "turn_detection": None,
                }},
            })
            while (event := await connection.recv()).type not in ("session.updated", "error"):
                pass
            if event.type == "session.updated":
                return
            # Models differ in which hints they take. Drop the one it names and go on.
            complaint = f"{event.error.param} {event.error.message}"
            refused = next((name for name in self.OPTIONAL if name in self._settings and name in complaint), None)
            if refused is None:
                raise RuntimeError(f"Session refused: {event.error.message}")
            print(f"[live] {self._settings['model']} does not take '{refused}', going on without it")
            del self._settings[refused]

    async def _send(self, session: _Session) -> None:
        """Send every passage that is not final yet, then keep pace with the voice."""
        audio = session.connection.input_audio_buffer
        index = 0
        while index < len(self.passages):
            passage = self.passages[index]
            index += 1
            if passage.final:
                continue
            position = passage.start
            while passage.end is None or position < passage.end:
                available = self._analysed if passage.end is None else passage.end
                if position == available:
                    self._more_audio.clear()
                    await self._more_audio.wait()
                    continue
                chunk = bytes(self.audio[position:min(position + FRAME_BYTES, available)])
                await audio.append(audio=base64.b64encode(chunk).decode("ascii"))
                position += len(chunk)
                if len(self.audio) - position > BYTES_PER_SECOND:
                    await asyncio.sleep(FRAME_SECONDS / CATCH_UP_SPEED)
            # A commit of (nearly) nothing is an error, and one of silence is a waste.
            if (passage.spoken or passage.text) and passage.end - passage.start >= FRAME_BYTES:
                session.committed.append(passage)
                await audio.commit()
            else:
                passage.final = True
                self._has_changed(passage)
        if self._done():
            await session.connection.close()

    async def _receive(self, session: _Session) -> None:
        async for event in session.connection:
            if event.type == "error":
                raise RuntimeError(event.error.message)
            if event.type == "input_audio_buffer.committed":
                if session.committed:
                    session.items[event.item_id] = session.committed.popleft()
            elif event.type.startswith("conversation.item.input_audio_transcription."):
                passage = self._passage_of(session, event.item_id)
                if passage is None or passage.final:
                    continue        # words that arrive after the final ones
                self._update(session, passage, event)
                if self._done():
                    return await session.connection.close()
        if not self._done():
            raise ConnectionError("The service closed the session")

    def _passage_of(self, session: _Session, item_id: str):
        """Words arrive before their passage is committed, so an id we have not seen
        belongs to the first passage that has none."""
        if item_id not in session.items:
            taken = list(session.items.values())
            session.items[item_id] = next((p for p in self.passages if not p.final and p not in taken), None)
        return session.items[item_id]

    def _update(self, session: _Session, passage: Passage, event) -> None:
        kind = event.type.rsplit(".", 1)[-1]
        if kind == "delta":
            # After a reconnect the earlier words stay on screen until new ones come.
            passage.text = (passage.text if passage in session.heard else "") + event.delta
            session.heard.add(passage)
        elif kind == "completed":
            passage.text, passage.final = event.transcript.strip(), True
        elif kind == "failed":
            passage.failures += 1
            if passage.failures < 2:
                raise RuntimeError(f"Passage failed: {event.error.message}")
            passage.final = self._gave_up = True
        self.last_sign = time.monotonic()
        self._has_changed(passage)


async def transcribe_again(audio: bytes, **hints) -> tuple:
    """Transcribe a stored recording. Returns (text, timing, whether every word made it), or
    raises when Azure cannot be reached: then it says nothing about the recording."""
    transcript = LiveTranscript(**hints)
    transcript.hear(audio)
    complete = await transcript.finish(patience=60 + transcript.seconds() / CATCH_UP_SPEED * 2)
    if transcript.trouble and not complete:
        raise ConnectionError("The live transcription could not be reached")
    return transcript.text(), transcript.timing(), complete


def to_wav(pcm: bytes) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)
    return file.getvalue()


def from_wav(data: bytes) -> bytes:
    with wave.open(io.BytesIO(data), "rb") as wav:
        return wav.readframes(wav.getnframes())
