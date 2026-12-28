"""
A stand-in for Azure OpenAI, so the whole app runs with no Azure at all.

FakeLive speaks the realtime transcription protocol over a real WebSocket, so what is
tested is the real openai client and our own session handling, reconnects included.
FakeGPT answers `client.responses.create` with a forced function call.
"""

import asyncio
import base64
import json
import threading
from array import array
from types import SimpleNamespace

from websockets.asyncio.server import serve

from app.services.transcription import BYTES_PER_SECOND, FRAME_BYTES


# ── speech whose words can be read back from the audio ──────────────────────
def say(*words: int) -> bytes:
    """Word n is 0.3 seconds of a square wave with its own loudness, so a test can tell
    exactly which audio arrived, how often, and in what order."""
    return b"".join(array("h", [2000 + 10 * n, -2000 - 10 * n] * (FRAME_BYTES * 3 // 4)).tobytes() for n in words)


def silence(seconds: float) -> bytes:
    return bytes(FRAME_BYTES * round(seconds * 10))


def words_in(audio: bytes) -> str:
    """The words `say` put in."""
    found = []
    for start in range(0, len(audio) - FRAME_BYTES + 1, FRAME_BYTES):
        loudness = array("h", audio[start:start + 2])[0]
        if loudness and (not found or found[-1] != (loudness - 2000) // 10):
            found.append((loudness - 2000) // 10)
    return " ".join(f"w{n}" for n in found)


class FakeLive:
    """Words while audio comes in, final words after a commit, and trouble on request."""

    def __init__(self, words_in=words_in, finish=lambda said: said[:1].upper() + said[1:] + "."):
        self.words_in = words_in    # audio of one passage -> the words in it
        self.finish = finish        # those words -> the final version of them
        self.sessions = []          # the settings each session was accepted with
        self.committed = []         # the audio of every committed passage
        self.refuses = set()        # settings to turn down, as models do
        self.cuts = []              # (seconds, how): end session n after that much audio
        self.fails = {}             # words of a passage -> how many times it fails
        self.finals_late = False    # hold a passage's final words until after the next one's

    def __enter__(self):
        ready = threading.Event()
        self._loop = asyncio.new_event_loop()

        async def run():
            self._stop = asyncio.Event()
            async with serve(self._session, "127.0.0.1", 0) as server:
                self.url = "http://127.0.0.1:%d" % server.sockets[0].getsockname()[1]
                ready.set()
                await self._stop.wait()

        self._thread = threading.Thread(target=self._loop.run_until_complete, args=(run(),), daemon=True)
        self._thread.start()
        ready.wait(5)
        return self

    def __exit__(self, *_):
        self._loop.call_soon_threadsafe(self._stop.set)
        self._thread.join(5)

    async def _session(self, socket):
        async def send(kind, **fields):
            await socket.send(json.dumps({"type": kind, "event_id": "e", **fields}))

        transcription = "conversation.item.input_audio_transcription."
        limit, how = self.cuts.pop(0) if self.cuts else (None, None)
        number, audio, said, received, held = 0, b"", "", 0, []
        session = f"s{len(self.sessions)}"
        await send("session.created", session={"type": "transcription"})
        async for raw in socket:
            message = json.loads(raw)
            item = f"{session}-{number}"
            if message["type"] == "session.update":
                settings = message["session"]["audio"]["input"]["transcription"]
                refused = next((name for name in self.refuses if name in settings), None)
                if refused:
                    await send("error", error={"type": "invalid_request_error", "code": "invalid_value",
                                               "param": f"session.audio.input.transcription.{refused}",
                                               "message": f"'{refused}' is not supported by this model."})
                else:
                    self.sessions.append(settings)
                    await send("session.updated", session=message["session"])
            elif message["type"] == "input_audio_buffer.append":
                chunk = base64.b64decode(message["audio"])
                audio, received = audio + chunk, received + len(chunk)
                words = self.words_in(audio)
                if words != said:
                    await send(transcription + "delta", item_id=item, content_index=0, delta=words[len(said):])
                    said = words
                if limit is not None and received >= limit * BYTES_PER_SECOND:
                    if how == "drop":
                        socket.transport.abort()
                    return      # a normal close
            elif message["type"] == "input_audio_buffer.commit":
                assert len(audio) >= FRAME_BYTES, "committed an empty buffer"
                await send("input_audio_buffer.committed", item_id=item, previous_item_id=None)
                if self.fails.get(said):
                    self.fails[said] -= 1
                    await send(transcription + "failed", item_id=item, content_index=0,
                               error={"type": "server_error", "code": None, "message": "try again", "param": None})
                else:
                    self.committed.append(audio)
                    final = dict(item_id=item, content_index=0, transcript=self.finish(said))
                    held.append(final)
                    if not self.finals_late or len(held) == 2:
                        for final in reversed(held):
                            await send(transcription + "completed", **final)
                            await send(transcription + "delta", item_id=final["item_id"], content_index=0,
                                       delta=" late words")
                        held = []
                number, audio, said = number + 1, b"", ""


class FakeGPT:
    """`answers` holds, per function name, what the model fills in: a dict, or a function
    of the request. An exception is raised instead of answered."""

    def __init__(self, **answers):
        self.answers = answers
        self.also = {"correct_words": {"corrections": []}}      # what is answered when a test does not care
        self.calls = []
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **request):
        name = request["tool_choice"]["name"]
        self.calls.append((name, request))
        answer = self.answers[name] if name in self.answers else self.also[name]
        answer = answer(request) if callable(answer) else answer
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(
            status="completed",
            output=[SimpleNamespace(type="reasoning"),
                    SimpleNamespace(type="function_call", name=name, arguments=json.dumps(answer))],
            usage=SimpleNamespace(input_tokens=1000, output_tokens=200,
                                  input_tokens_details=SimpleNamespace(cached_tokens=0)))

    def asked_for(self, name: str) -> list:
        """The user message of every request for this function."""
        return [request["input"][1]["content"] for called, request in self.calls if called == name]
