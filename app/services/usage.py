"""
How and when the app is used, as numbers for the plots on the admin page.

Visits come from what the pages tell (services/visits.py), and minutes from the recordings
themselves, also the ones that were taken out again: they were talking all the same.
Everything is counted in the time where they live.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from ..copilot.config import visits_path
from ..shared_utils.blob_factory import read_json
from . import days, knowledge, storytellers, visits

A_NEW_VISIT = timedelta(minutes=30)     # the same device after this long without a sign is back again
FEWEST_DAYS = 7                         # so that the first days do not fill the whole plot
MOST_DAYS, MOST_WEEKS = 31, 26          # past these, a bar is a week, and then a month


def plots(last_days: int, with_family: bool) -> dict:
    """What static/js/usage.js draws. `last_days` 0 is everything there is."""
    people, now = storytellers.everyone(), visits._now()
    names = {person["id"]: person["name"] for person in people}
    events = [event for site in [*names, ""] for event in _events(site, now.tzinfo, with_family)]
    recordings = [recording for person in people for recording in _recordings(person["id"], now.tzinfo)]
    if any(not event["site"] for event in events):
        names[""] = "Shared address"

    today = now.date()
    earliest = min([thing["at"].date() for thing in events + recordings] + [today - timedelta(days=FEWEST_DAYS - 1)])
    start = max(earliest, today - timedelta(days=last_days - 1)) if last_days else earliest
    lately, came, told = ([thing for thing in things if thing["at"].date() >= start] for things in (events, _visits(events), recordings))
    spans, each = _spans(start, today)

    def over_time(things, amount):
        return [{**label, "values": [round(sum(amount(t) for t in things if t["site"] == site and first <= t["at"].date() <= last), 1)
                                     for site in names]} for first, last, label in spans]

    def by(things, key, options):
        return [{"label": words, "tick": tick, "values": [sum(t["site"] == site and t[key] == option for t in things) for site in names]}
                for option, tick, words in options]

    opened = {e["page"] for e in lately}
    minutes = sum(t["seconds"] for t in told) / 60
    tries = sum(e["what"] == "tapped" for e in lately)
    trouble = sum(e["what"] in ("failed", "nothing") for e in lately)
    return {
        "people": list(names.values()),
        "facts": [*({"label": f"{person['name']}'s site, last visit", "value": _last(events, person["id"])} for person in people),
                  {"label": "Microphone trouble", "value": f"{trouble} of {_count(max(tries, trouble), 'try', 'tries')}" if tries or trouble else "Not tried"}],
        "plots": [
            {"title": "Visits", "total": _count(len(came), "visit"), "about": f"Each {each}. Half an hour away makes it a new visit.",
             "unit": ["visit", "visits"], "across": each.capitalize(), "bars": over_time(came, lambda t: 1)},
            {"title": "Minutes recorded", "total": f"{minutes:.1f} min in {_count(len(told), 'recording')}", "about": f"Each {each}.",
             "unit": ["minute", "minutes"], "across": each.capitalize(), "bars": over_time(told, lambda t: t["seconds"] / 60)},
            {"title": "Time of day", "total": "", "about": "When visits start, Mountain Time." if "Denver" in str(now.tzinfo) else "When visits start.",
             "unit": ["visit", "visits"], "across": "Hour", "from_start": True,
             "bars": by(came, "hour", [(hour, _hour(hour), f"{_hour(hour)} to {_hour((hour + 1) % 24)}") for hour in range(24)])},
            {"title": "What they open", "total": "", "about": "How many times each page was opened.",
             "unit": ["time", "times"], "across": "Page", "sideways": True,
             "bars": by([e for e in lately if e["what"] == "opened"], "page",
                        [(page, words, words) for page, words in PAGES.items() if page in opened or page not in ("home", "admin")])},
        ]}


PAGES = {"question": "Question", "stories": "Storybook", "story": "A story", "chat": "Chat", "home": "Front page", "admin": "Admin"}


# ── what there is to count ──────────────────────────────────────────────────
def _events(site: str, zone, with_family: bool) -> list:
    kept = read_json(visits_path(site)) or {"devices": {}, "events": []}
    family = set() if with_family else {d for d, device in kept["devices"].items() if device["family"]}
    return [{**event, "site": site, "at": datetime.fromisoformat(event["at"]).astimezone(zone)}
            for event in kept["events"] if event["device"] not in family]


def _visits(events: list) -> list:
    """The first event of every visit."""
    first, last = [], {}
    for event in sorted(events, key=lambda e: e["at"]):
        who = event["site"], event["device"]
        if who not in last or event["at"] - last[who] > A_NEW_VISIT:
            first.append({**event, "hour": event["at"].hour})
        last[who] = event["at"]
    return first


def _recordings(storyteller_id: str, zone) -> list:
    with ThreadPoolExecutor(8) as several:
        records = list(several.map(lambda entry: days.get_day(storyteller_id, entry["day"]), knowledge.load(storyteller_id)))
    found = {}
    for record in filter(None, records):
        taken_out = [r for kind, entry in record.get("undone", []) if kind != "edit"
                     for r in (entry["recordings"] if kind == "story" else [entry])]
        found.update({r["id"]: r for r in record["recordings"] + taken_out})
    return [{"site": storyteller_id, "seconds": r["seconds"], "at": datetime.fromisoformat(r["started"]).astimezone(zone)}
            for r in found.values()]


# ── in words ────────────────────────────────────────────────────────────────
def _spans(start: date, today: date) -> tuple:
    """([(first day, last day, label)], "day", "week" or "month")."""
    length = (today - start).days + 1
    if length <= MOST_DAYS:
        every = [start + timedelta(days=n) for n in range(length)]
        return [(day, day, {"label": f"{day:%A}, {_date(day)}", "tick": _date(day)}) for day in every], "day"
    if length <= MOST_WEEKS * 7:
        firsts = [today - timedelta(days=7 * n + 6) for n in range(-(-length // 7))][::-1]
        return [(max(first, start), first + timedelta(days=6),
                 {"label": f"{_date(max(first, start))} to {_date(first + timedelta(days=6))}", "tick": _date(max(first, start))})
                for first in firsts], "week"
    months, first = [], start.replace(day=1)
    while first <= today:
        following = (first + timedelta(days=32)).replace(day=1)
        months.append((max(first, start), following - timedelta(days=1), {"label": f"{first:%B %Y}", "tick": f"{first:%b}"}))
        first = following
    return months, "month"


def _date(day: date) -> str:
    return f"{day:%b} {day.day}"


def _hour(hour: int) -> str:
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


def _count(number: int, one: str, many: str = "") -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def _last(events: list, site: str) -> str:
    latest = max((event["at"] for event in events if event["site"] == site), default=None)
    when = visits._when(latest.isoformat()) if latest else "none yet"
    return when[0].upper() + when[1:]
