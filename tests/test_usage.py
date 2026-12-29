"""The numbers behind the plots on the admin page."""

import pytest

from app import app
from app.services import days, usage, visits


@pytest.fixture(autouse=True)
def quiet(clock, gramma, no_catch_up):
    pass


def seen(*moments, site="gramma", device="hers", family=False, what="opened", page="question"):
    kept = visits.read_json(visits.visits_path(site)) or {"devices": {}, "events": []}
    kept["devices"][device] = {"name": "", "family": family, "kind": "iPad", "zone": "", "connection": "", "last": moments[-1]}
    kept["events"] += [{"at": f"{at}:00-08:00", "device": device, "page": page, "what": what, "detail": ""} for at in moments]
    visits.write_json(visits.visits_path(site), kept)


def plot(title, last_days=30, with_family=False):
    numbers = usage.plots(last_days, with_family)
    found = next(p for p in numbers["plots"] if p["title"] == title)
    return found["total"], {bar["label"]: sum(bar["values"]) for bar in found["bars"] if sum(bar["values"])}


def test_a_visit_ends_after_half_an_hour_without_a_sign():
    seen("2026-11-30T09:00", "2026-11-30T09:25", "2026-11-30T09:50", "2026-11-30T10:21", "2026-12-01T09:05")
    assert plot("Visits") == ("3 visits", {"Monday, Nov 30": 2, "Tuesday, Dec 1": 1})
    assert plot("Time of day")[1] == {"9 AM to 10 AM": 2, "10 AM to 11 AM": 1}
    assert plot("What they open")[1] == {"Question": 5}


def test_the_family_is_left_out_until_you_ask():
    seen("2026-12-01T08:00"), seen("2026-12-01T09:00", device="nick", family=True, page="admin")
    assert plot("Visits")[0] == "1 visit" and plot("Visits", with_family=True)[0] == "2 visits"
    assert "Admin" not in plot("What they open")[1] and plot("What they open", with_family=True)[1]["Admin"] == 1


def test_minutes_count_on_the_day_they_were_said_also_when_taken_out(tell, clock):
    tell("2026-11-20", "It was winter.")
    days.save_recording("gramma", "2026-11-20", {"id": "later", "started": "2026-11-30T22:00:00-08:00", "seconds": 90.0,
                                               "text": "And cold.", "complete": True})
    both = ("6.5 min in 2 recordings", {"Friday, Nov 20": 5.0, "Monday, Nov 30": 1.5})
    clock("2026-12-01 10:00")
    assert plot("Minutes recorded", 0) == both
    days.undo("gramma", "2026-11-20"), days.start_over("gramma", "2026-11-20")
    assert plot("Minutes recorded", 0) == both


def test_the_microphone_and_the_last_visit(clock):
    clock("2026-12-01 10:00")
    assert [f["value"] for f in usage.plots(30, False)["facts"]] == ["None yet", "None yet", "Not tried"]
    seen("2026-12-01T09:00"), seen("2026-12-01T09:01", "2026-12-01T09:05", what="tapped"), seen("2026-12-01T09:02", what="nothing")
    assert [f["value"] for f in usage.plots(30, False)["facts"]] == ["Today at 9:05 AM", "None yet", "1 of 2 tries"]


@pytest.mark.parametrize("first, last_days, bars, each", [
    ("2026-12-01", 30, 7, "day"), ("2026-10-01", 30, 30, "day"), ("2026-10-01", 7, 7, "day"), ("2026-10-01", 0, 9, "week"),
    ("2026-01-15", 0, 12, "month"), ("2026-01-15", 90, 13, "week")])
def test_a_bar_is_a_day_a_week_or_a_month(first, last_days, bars, each):
    seen(f"{first}T09:00", "2026-12-01T09:00")
    visits_plot = usage.plots(last_days, False)["plots"][0]
    assert (len(visits_plot["bars"]), visits_plot["across"].lower()) == (bars, each)
    assert sum(sum(bar["values"]) for bar in visits_plot["bars"]) == (1 if last_days else 2)


def test_the_page_asks_for_its_numbers():
    client = app.test_client()
    assert 'data-numbers="/admin/usage"' in client.get("/admin").get_data(as_text=True)
    assert client.get("/admin/usage?days=nonsense&who=them").get_json()["people"] == ["Gramma", "Grandpa"]
