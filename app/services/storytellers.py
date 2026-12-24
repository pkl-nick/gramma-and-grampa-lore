"""
The grandparents this app is for.

One small JSON document, changed on the admin page (app/main/family.py). When one
app serves both, a storyteller's id is also their address: Gramma's page is /gramma.
"""

import random
import threading
from datetime import date, datetime
from functools import lru_cache
from itertools import combinations, pairwise
from zoneinfo import ZoneInfo

from ..copilot.config import COPILOT_CONFIG, storytellers_path
from ..shared_utils.blob_factory import read_json, write_json

# Who the app starts out with, before anything has been saved.
FAMILY = {"gramma": {"name": "Gramma"}, "grandpa": {"name": "Grandpa"}}

DEFAULTS = {
    "born": 0,              # the year, which turns "when I was nine" into a place on the timeline
    "about": "",            # what the family knows: background for the questions
    "leave_alone": [],      # subjects never to ask about
    "languages": ["en"],    # what they speak, as a hint for the live transcription
    "email": "",
    "phone": "",
    "dictated": {},         # the family's own recordings about them (services/notes.py)
    "send_at": "09:00",     # when a question goes out, where they live
    "per_week": 3,          # on how many days of the week there is a new question
}

# How the page and the email say hello: a few for each part of the day.
HELLOS = {
    "morning": ["Good morning, {}!", "Good morning, {}! Did you sleep well?", "Good morning, {}! How are you today?"],
    "afternoon": ["Good afternoon, {}!", "Hello, {}! How's your afternoon?", "Good afternoon, {}! How are you today?"],
    "evening": ["Good evening, {}!", "Hello, {}! How was your day?", "Good evening, {}! I hope it was a good day!"],
}

_locks = {}


def lock_for(storyteller_id: str) -> threading.RLock:
    """Held while one storyteller's documents are read, changed and written back. It only
    covers this process, which is why the app runs as a single worker."""
    return _locks.setdefault(storyteller_id, threading.RLock())


def _saved() -> dict:
    return read_json(storytellers_path()) or FAMILY


def everyone() -> list:
    return [{**DEFAULTS, **person, "timezone": COPILOT_CONFIG["timezone"], "id": storyteller_id}
            for storyteller_id, person in _saved().items()]


def get(storyteller_id: str):
    return next((person for person in everyone() if person["id"] == storyteller_id), None)


def save(storyteller: dict) -> None:
    person = {key: value for key, value in storyteller.items() if key not in ("id", "timezone")}
    write_json(storytellers_path(), {**_saved(), storyteller["id"]: person})


# ── a web address of their own ──────────────────────────────────────────────
def address_of(storyteller: dict) -> str:
    """Where their pages are."""
    own = COPILOT_CONFIG["addresses"].get(storyteller["id"])
    return f"https://{own}" if own else COPILOT_CONFIG["app_base_url"]


def id_at(host: str) -> str:
    """The id of the one whose own address this is, or "". Needs no storage."""
    return next((who for who, own in COPILOT_CONFIG["addresses"].items() if own and own == host.lower()), "")


def at(host: str):
    """The one whose own address this is, or None when it is everyone's."""
    return get(id_at(host))


def looked_after() -> list:
    """Whose emails, notes and new questions are this app's job. When each of them has an
    app, every app keeps to its own person, so no email goes out twice."""
    return [p for p in everyone() if address_of(p) == COPILOT_CONFIG["app_base_url"]] or everyone()


# ── the time where they live ────────────────────────────────────────────────
def now_for(storyteller: dict) -> datetime:
    return datetime.now(ZoneInfo(storyteller["timezone"]))


def day_for(storyteller: dict) -> str:
    """Today's date where they live, so the question changes at their midnight."""
    return now_for(storyteller).date().isoformat()


def gets_a_question(storyteller: dict, day: date) -> bool:
    """Whether this is one of the days with a new question. Which days those are is different
    every week, so it never feels like a duty, and they are as far apart as they can be. The
    week itself decides, so nothing has to be remembered and a restart changes nothing."""
    year, week, weekday = day.isocalendar()
    return weekday - 1 in _question_days(storyteller["id"], storyteller["per_week"], year, week)


@lru_cache(maxsize=1000)
def _question_days(storyteller_id: str, per_week: int, year: int, week: int) -> tuple:
    """The days of one week, Monday is 0."""
    before = _question_days(storyteller_id, per_week, year, week - 1) if week > 1 else ()

    def back_to_back(days):
        return sum(b - a == 1 for a, b in pairwise(days)) + (6 in before and 0 in days)
    choices = list(combinations(range(7), per_week))
    fewest = min(map(back_to_back, choices))
    return random.Random(f"{storyteller_id} {year} {week}").choice([c for c in choices if back_to_back(c) == fewest])


def hello(storyteller: dict) -> str:
    """By the time of day where they live, and a little different every day."""
    now = now_for(storyteller)
    hellos = HELLOS["morning" if 4 <= now.hour < 12 else "afternoon" if 12 <= now.hour < 18 else "evening"]
    return hellos[now.toordinal() % len(hellos)].format(storyteller["name"])
