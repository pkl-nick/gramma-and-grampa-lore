"""
Try the whole app without Azure: `python -m tests.support.demo`, then open
http://localhost:8000, or http://localhost:8000/admin for the admin
page, or http://localhost:8000/chat for the chat. Everything is thrown away when it stops.

The microphone is real, the ears are not: for as long as it hears a voice, the stand-in
transcription types out a story of its own.
"""

import math
import os
import tempfile
from array import array
from datetime import date, datetime, timedelta

_folder = tempfile.TemporaryDirectory(prefix="grandparents-demo-")
os.environ.update(LOCAL_DATA_DIR=_folder.name, STORAGE_ACCOUNT_NAME="", GMAIL_ADDRESS="", TWILIO_FROM="",
                  AZURE_OPENAI_ENDPOINT="https://aoai.test", AZURE_OPENAI_LIVE_ENDPOINT="http://not-yet")

import uvicorn  # noqa: E402

from app.copilot.config import COPILOT_CONFIG  # noqa: E402
from app.copilot.prompts import STARTER_CARDS  # noqa: E402
from app.services import catch_up, days, knowledge, storytellers, visits  # noqa: E402
from app.services.transcription import FRAME_BYTES  # noqa: E402
from app.shared_utils import azure_clients  # noqa: E402

from .fake_azure import FakeGPT, FakeLive  # noqa: E402
from .notes import card, cards, notes  # noqa: E402

STORY = """My brother Pete had a radio he wasn't supposed to have. He kept it under the floorboards, under his
side of the bed, wrapped up in an old flour sack. We were up in the attic room then, on Dundas Street, and you could
hear the trains. After the lights went out he would lift that board so slowly, you never heard slower, and we would
lie on our stomachs with one ear each on the speaker. It was hockey, mostly. Some nights there was a dance band
from Chicago and Pete would conduct it with a pencil. One night I laughed out loud, and we heard my father's feet on
the stairs. He stood in the door a long time. Then he said, turn it up a little, I can't hear it from downstairs."""

PAST = [
    ("Mr. Kowalski's day-old bread", "Growing Up",
     [("Swept Mr. Kowalski's bakery for quarters and day-old bread", "event", "I was thirteen", 1951),
      ("The blue bicycle was stolen the very first week", "event", "that spring", 1952)],
     "Tell me about the first money you ever earned, and what became of it.",
     "You were thirteen when Mr. Kowalski gave you a job at his bakery on Dundas Street. He paid you in quarters and "
     "day-old bread. You saved for a blue bicycle, and it was stolen the first week.",
     "I was thirteen. Mr. Kowalski had the bakery on Dundas, and he needed somebody to sweep.\n\nHe paid me in "
     "quarters, and whatever bread was left from the day before. I walked home with it under my arm.\n\nI saved up "
     "for a blue bicycle. It took me the whole winter. And do you know, it was stolen the very first week."),
    ("The front door on Elm Street", "Setting Out",
     [("One room of her own over a shoe shop on Elm Street", "event", "", 1957),
      ("Found out she needed very little to feel rich", "thought", "", 1957)],
     "Walk me through the front door of the first place that was really yours.",
     "Your first place was one room over a shoe shop on Elm Street. The door stuck, so you learned to kick it at the "
     "bottom. You ate your first supper there sitting on a suitcase.",
     "It was one room, over a shoe shop. The door stuck, and you had to give it a kick, right at the bottom.\n\nI "
     "didn't have a chair. I sat on my suitcase and ate beans out of the pot, and I thought I was the richest girl "
     "in the world."),
]


def _hear(live):
    words = STORY.split()

    def count(audio):
        frames = (array("h", audio[i:i + FRAME_BYTES]) for i in range(0, len(audio) - FRAME_BYTES + 1, FRAME_BYTES))
        return sum(math.sqrt(math.sumprod(f, f) / len(f)) > 400 for f in frames) // 3

    def words_in(audio):
        start = sum(count(earlier) for earlier in live.committed)
        return " ".join(words[(start + n) % len(words)] for n in range(count(audio)))
    return words_in


def _fill() -> None:
    """A few days of stories for Gramma. Grandpa has not told any yet."""
    storytellers.save({"id": "gramma", "name": "Gramma", "born": 1938,
                       "about": "Grew up in Toronto with her brother Pete."})
    gramma = storytellers.get("gramma")
    today = date.fromisoformat(storytellers.day_for(gramma))
    for ago, (title, chapter, moments, question, summary, story) in enumerate(PAST, 1):
        day = (today - timedelta(days=ago * 9)).isoformat()
        starter = next(c for c in STARTER_CARDS if c["question"] == question)
        days.write_json(days.day_path("gramma", day), {"day": day, "card": starter, "recordings": []})
        knowledge.update_day("gramma", day, card=starter)
        days.save_recording("gramma", day, {"id": f"demo-{ago}", "started": f"{day}T10:00:00-07:00", "seconds": 340.0, "text": story,
                                          "complete": True})
        moments = [dict(zip(("what", "kind", "when", "year"), moment)) for moment in moments]
        knowledge.update_day("gramma", day, memory={
            **notes(title, summary=summary, chapters=[chapter], moments=moments),
            "read": knowledge.load("gramma")[0]["told"]})
    _visit(today)


def _visit(today: date) -> None:
    """Three weeks of visits, for the plots on the admin page."""
    zone = storytellers.now_for(storytellers.get("gramma")).tzinfo
    for site, every in (("gramma", 1), ("grandpa", 4)):
        events = [{"at": datetime(day.year, day.month, day.day, hour, ago * 7 % 60, tzinfo=zone).isoformat(), "device": "demo",
                   "page": page, "what": "opened", "detail": ""}
                  for ago in range(20, 0, -every) for day in [today - timedelta(days=ago)]
                  for hour, page in ((9, "question"), (15 + ago % 5, "stories"))[:1 + ago % 2]]
        visits.write_json(visits.visits_path(site), {"events": events, "devices": {"demo": {
            "name": "", "family": False, "kind": "iPad, Safari", "zone": "", "connection": "", "last": events[-1]["at"]}}})


if __name__ == "__main__":
    with FakeLive(finish=lambda said: said[:1].upper() + said[1:].rstrip(".,") + ("." if said else "")) as live:
        live.words_in = _hear(live)
        COPILOT_CONFIG["azure_openai_live_endpoint"] = live.url
        azure_clients._token = lambda scope: "demo"
        azure_clients._gpt_client = FakeGPT(
            answer_family={"answer": "At thirteen, Gramma swept Mr. Kowalski's bakery on Dundas Street. He paid her "
                                     "“in quarters, and whatever bread was left from the day before.”\n\n"
                                     "She saved all winter for a blue bicycle, and it was stolen the very first week.",
                           "passages": []},
            record_story=notes("The radio under the floorboards", summary="Your brother Pete kept a radio under the "
                               "floorboards, wrapped in a flour sack. When your father caught you listening, he "
                               "asked you to turn it up so he could hear it downstairs."),
            write_cards=cards(
                card("Your brother's radio, under the floorboards. Take me through one night of listening to it."),
                card("Mr. Kowalski paid you in quarters and bread. Whose table did that bread end up on?"),
                card("Who taught you to drive, and how did the first lesson go?"),
                card("Somebody took your blue bicycle. What did you do the day you found it gone?"),
                card("Tell me about a door you were glad to close behind you.")))
        catch_up.AFTER_A_STORY = 5
        _fill()
        azure_clients._gpt_client.answers["answer_family"]["passages"] = [
            {"story": knowledge.load("gramma")[-1]["day"], "quote": quote} for quote in (
                "Mr. Kowalski had the bakery on Dundas, and he needed somebody to sweep.",
                "He paid me in quarters, and whatever bread was left from the day before.")]
        import asgi
        uvicorn.run(asgi.application, host="127.0.0.1", port=int(os.environ.get("PORT", 8000)), log_level="warning")
