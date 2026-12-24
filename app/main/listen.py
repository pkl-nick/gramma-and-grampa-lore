"""
The live connection of the question page, at /<storyteller>/listen, or simply /listen on a site
of their own.

The browser says which recording this is, then sends 16-bit mono 24 kHz audio as binary
messages, and "done" when they tap the button. We answer with:
    ready  how much of the recording we already have
    words  the passages from the first one that changed
    saved  the whole story of the day (days.told_so_far); the browser may let go of the audio
"""

import asyncio
import json

from starlette.websockets import WebSocket, WebSocketDisconnect

from ..services import recordings, storytellers

# Words are gathered this long, so the page is not redrawn for every syllable.
GATHER_SECONDS = 0.08


async def listen(websocket: WebSocket) -> None:
    storyteller_id = websocket.url.path.strip("/").split("/")[0].lower()
    if storyteller_id == "listen":
        storyteller_id = storytellers.id_at(websocket.headers.get("host", ""))
    await websocket.accept()
    try:
        hello = json.loads(await websocket.receive_text())
        which = storyteller_id, hello["day"], hello["recording"]
        story = await asyncio.to_thread(recordings.already_saved, *which, hello["bytes"])
        if story is not None:
            return await _say_saved(websocket, story)
        recording = await recordings.open_recording(*which)
        await _follow(websocket, recording)
    except WebSocketDisconnect:
        pass


async def _follow(websocket: WebSocket, recording: recordings.Recording) -> None:
    if recording.telling:
        recording.telling.cancel()      # an earlier connection that never closed
    recording.telling = telling = asyncio.create_task(_tell(websocket, recording))
    try:
        while True:
            message = await websocket.receive()
            if recording.telling is not telling:
                return      # they are back over a newer connection, which sends this as well
            if message["type"] == "websocket.disconnect":
                if message.get("code") == 1001:         # they closed the page
                    recording.done()
                return
            if message.get("bytes"):
                recording.transcript.hear(message["bytes"])
            else:
                recording.done()
    finally:
        telling.cancel()


async def _tell(websocket: WebSocket, recording: recordings.Recording) -> None:
    transcript = recording.transcript
    await websocket.send_json({"type": "ready", "received": len(transcript.audio)})
    transcript.start_over()
    while recording.story is None:
        await transcript.changed.wait()
        await asyncio.sleep(GATHER_SECONDS)
        await websocket.send_json({"type": "words", "trouble": transcript.trouble, **transcript.take_changes()})
    await _say_saved(websocket, recording.story)


async def _say_saved(websocket: WebSocket, story: dict) -> None:
    await websocket.send_json({"type": "saved", **story})
    await websocket.close()
