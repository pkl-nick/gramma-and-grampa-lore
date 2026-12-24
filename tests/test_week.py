"""A few questions a week, on days nobody can predict."""

from datetime import date, timedelta

import pytest

from app import app
from app.services import daily_question, days, knowledge, storytellers

MONDAY = date(2026, 12, 7)


def person(per_week, who="gramma"):
    return {**storytellers.get(who), "per_week": per_week}


def week_of(someone, start):
    return [n for n in range(7) if storytellers.gets_a_question(someone, start + timedelta(days=n))]


@pytest.mark.parametrize("per_week", range(1, 8))
def test_every_week_has_as_many_as_you_asked_for(per_week):
    weeks = [week_of(person(per_week), MONDAY + timedelta(weeks=n)) for n in range(60)]
    assert {len(week) for week in weeks} == {per_week}
    assert weeks == [week_of(person(per_week), MONDAY + timedelta(weeks=n)) for n in range(60)]    # after a restart too


def test_the_days_differ_and_are_never_back_to_back():
    monday = date(2027, 1, 4)
    weeks = [week_of(person(3), monday + timedelta(weeks=n)) for n in range(52)]
    in_a_row = [7 * n + day for n, week in enumerate(weeks) for day in week]
    assert all(b - a > 1 for a, b in zip(in_a_row, in_a_row[1:]))
    assert len({tuple(week) for week in weeks}) > 5 and {day for week in weeks for day in week} == set(range(7))
    assert weeks != [week_of(person(3, "grandpa"), monday + timedelta(weeks=n)) for n in range(52)]


@pytest.fixture
def three(gramma, clock):
    storytellers.save({**gramma, "per_week": 3, "email": "gramma@home.test"})
    return storytellers.get("gramma")


def the_days(someone, count=21):
    return [(MONDAY + timedelta(days=n), storytellers.gets_a_question(someone, MONDAY + timedelta(days=n))) for n in range(count)]


def test_on_other_days_the_last_question_stays(three, clock):
    asked = None
    for day, new in the_days(three):
        clock(f"{day} 10:00")
        record = days.today_for(three)
        assert record["day"] == (day.isoformat() if new or asked is None else asked["day"])
        asked = record
    assert len(knowledge.load("gramma")) in (9, 10)         # the first day always has one


def test_emails_go_out_on_those_days_only_and_the_admin_page_knows_which(three, clock, monkeypatch):
    monkeypatch.setattr(daily_question, "email_configured", lambda: True)
    sent = []
    monkeypatch.setattr(daily_question, "send_email", lambda someone, record: sent.append(record["day"]))
    for day, _new in the_days(three):
        clock(f"{day} 08:00")
        expected = daily_question.next_on(three)
        clock(f"{day} 09:01")
        daily_question.send_due()
        daily_question.send_due()
        assert (sent[-1:] == [day.isoformat()]) == (expected == day)
        assert daily_question.next_on(three) > day
    assert sent == [day.isoformat() for day, new in the_days(three) if new] and len(sent) == 9


def test_you_choose_how_many(three, clock, no_catch_up, monkeypatch):
    monkeypatch.setattr(daily_question, "email_configured", lambda: True)
    client = app.test_client()
    page = client.get("/admin").get_data(as_text=True)
    assert 'name="per_week" value="3"' in page and "The next question goes out" in page and "at 9:00 AM." in page
    form = {"born": "", "about": "", "leave_alone": "", "email": "", "send_at": "14:30"}
    for asked, kept in (("5", 5), ("0", 1), ("99", 7), ("", 3)):
        answer = client.post("/admin/gramma", data={**form, "per_week": asked}).get_json()
        assert storytellers.get("gramma")["per_week"] == kept and "without an email address" in answer["next"]
    answer = client.post("/admin/gramma", data={**form, "per_week": "7", "email": "g@home.test"}).get_json()
    assert answer["next"] == "The next question goes out today at 2:30 PM."


def test_it_starts_out_at_three():
    import re
    from pathlib import Path
    assert re.search(r'"per_week": 3,', Path(storytellers.__file__).read_text(encoding="utf-8"))


def test_the_question_you_see_and_pick_is_the_one_that_goes_out(three, clock, no_catch_up, monkeypatch):
    for name in ("gmail_address", "gmail_app_password"):
        monkeypatch.setitem(days.COPILOT_CONFIG, name, "x")
    sent = []
    monkeypatch.setattr(daily_question, "send_email", lambda someone, record: sent.append((record["day"], record["card"]["question"])))
    off, on = next((a, b) for (a, new), (b, then) in zip(the_days(three), the_days(three)[1:]) if not new and then)
    clock(f"{off} 15:00")
    first = days.today_for(three)["card"]["question"]
    picked = days.change_question(three)["card"]["question"]
    assert picked != first
    clock(f"{on} 09:01")
    daily_question.send_due()
    assert sent == [(on.isoformat(), picked)]
    [entry] = knowledge.load("gramma")
    assert entry["day"] == on.isoformat() and entry["passed"] == [first] and days.get_day("gramma", off.isoformat()) is None
    later = next(day for day, new in the_days(three) if new and day > on)
    clock(f"{later} 09:01")
    daily_question.send_due()
    assert sent[1][0] == later.isoformat() and sent[1][1] != picked        # it went out, so it is not asked twice
    assert len(knowledge.load("gramma")) == 2
