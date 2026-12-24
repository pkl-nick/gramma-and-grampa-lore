"""
ASGI entry point: `uvicorn asgi:application`.

Pages go to Flask and the live audio connection to app/main/listen.py, by path, as in
the Startups Data Agent. Run ONE process: recordings in progress and the per-person
locks live in its memory. (Gramma and Grandpa may each have an app of their own; see
services/storytellers.py.)
"""

import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv()
sys.stdout.reconfigure(line_buffering=True)     # log lines reach App Service as they happen

from a2wsgi import WSGIMiddleware  # noqa: E402
from starlette.websockets import WebSocket  # noqa: E402

from app import app as flask_app  # noqa: E402
from app.copilot.config import COPILOT_CONFIG  # noqa: E402
from app.main import family  # noqa: E402
from app.main.listen import listen  # noqa: E402
from app.services import catch_up, daily_question, storytellers  # noqa: E402
from app.shared_utils.azure_clients import aoai_configured, get_live_client  # noqa: E402

_pages = WSGIMiddleware(flask_app)


def _start_up() -> None:
    if not family.is_on():
        print(f"[family page] Off. Set FAMILY_PAGE_KEY to at least {family.SHORTEST_KEY} random characters.")
    if aoai_configured():
        get_live_client().realtime      # loads slowly the first time; do not make them wait for it
    else:
        print("[aoai] Off. Set AZURE_OPENAI_ENDPOINT: until then the app cannot hear anyone.")
    for storyteller in storytellers.looked_after():
        catch_up.soon(storyteller["id"])
    daily_question.start()


async def application(scope, receive, send):
    if scope["type"] == "lifespan":
        await receive()
        if os.getenv("WEBSITE_HOSTNAME") and not COPILOT_CONFIG["storage_account_name"]:
            # Better no app than one that loses every story at the next restart.
            return await send({"type": "lifespan.startup.failed", "message":
                               "On App Service, STORAGE_ACCOUNT_NAME has to be set: files kept in the app itself are lost."})
        try:
            await asyncio.to_thread(_start_up)
        except Exception as e:  # noqa: BLE001 - the pages can still work without it
            print(f"[start-up] {type(e).__name__}: {e}")
        await send({"type": "lifespan.startup.complete"})
        await receive()
        await send({"type": "lifespan.shutdown.complete"})
    elif scope["type"] == "websocket":
        await listen(WebSocket(scope, receive, send))
    else:
        await _pages(scope, receive, send)
