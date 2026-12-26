"""A new question every few days, and all of those days to answer it."""

from datetime import date, timedelta

import pytest

from app import app
from app.services import daily_question, days, knowledge, storytellers

START = date(2026, 12, 7)


@pytest.fixture
def three(gramma, clock):
    storytellers.save({**gramma, "days_each": 3, "email": "gramma@home.test"})
    return storytellers.get("gramma")


@pytest.fixture
def sent(monkeypatch):
    """The emails that went out: (day, question)."""
    for name in ("gmail_address", "gmail_app_password"):
        monkeypatch.setitem(days.COPILOT_CONFIG, name, "x")
    out = []
    monkeypatch.setattr(daily_question, "send_email", lambda someone, record: out.append((record["day"], record["card"]["question"])))
    return out


def on(n):
    return (START + timedelta(days=n)).isoformat()


@pytest.mark.parametrize("each", [1, 2, 3, 7])
def test_a_new_one_comes_every_so_many_days(gramma, clock, sent, each):
    storytellers.save({**gramma, "days_each": each, "email": "gramma@home.test"})
    someone = storytellers.get("gramma")
    for n in range(15):
        clock(f"{on(n)} 08:00")
        expected = daily_question.next_on(someone)
        clock(f"{on(n)} 09:01")
        daily_question.send_due()
        daily_question.send_due()
        assert (expected.isoformat() == on(n)) == (n % each == 0) == (sent[-1][0] == on(n))
        assert days.today_for(someone)["day"] == on(n - n % each)
        assert daily_question.next_on(someone).isoformat() == on(n - n % each + each)
    assert [day for day, _ in sent] == [on(n) for n in range(0, 15, each)]


def test_an_answer_does_not_bring_the_next_one_sooner(three, clock, sent):
    clock(f"{on(0)} 09:01")
    daily_question.send_due()
    days.save_recording("gramma", on(0), {"id": "r", "started": "x", "seconds": 9.0, "text": "It was winter.", "complete": True})
    clock(f"{on(2)} 23:59")
    daily_question.send_due()
    assert days.today_for(three)["day"] == on(0) and len(sent) == 1
    clock(f"{on(3)} 09:01")
    daily_question.send_due()
    assert [day for day, _ in sent] == [on(0), on(3)]


def test_sent_by_hand_they_get_all_their_days_from_then_on(three, clock, sent):
    clock(f"{on(0)} 16:00")
    asked = days.today_for(three)["card"]["question"]
    clock(f"{on(2)} 19:00")
    assert daily_question.send_now(three, three["email"]) and daily_question.next_on(three).isoformat() == on(5)
    clock(f"{on(3)} 19:00")
    daily_question.send_now(three, three["email"])          # a reminder adds no days
    assert daily_question.next_on(three).isoformat() == on(5)
    clock(f"{on(4)} 09:01")
    daily_question.send_due()
    assert {question for _, question in sent} == {asked} and len(sent) == 2
    clock(f"{on(5)} 09:01")
    daily_question.send_due()
    assert sent[2][0] == on(5) and sent[2][1] != asked


def test_the_question_you_see_and_pick_is_the_one_that_goes_out(three, clock, no_catch_up, sent):
    clock(f"{on(0)} 16:00")                                 # too late in the day for an email
    first = days.today_for(three)["card"]["question"]
    picked = days.change_question(three)["card"]["question"]
    assert picked != first and daily_question.next_on(three).isoformat() == on(3)
    for n in range(4):
        clock(f"{on(n)} 16:00" if n == 0 else f"{on(n)} 09:01")
        daily_question.send_due()
    assert sent == [(on(3), picked)]
    [entry] = knowledge.load("gramma")
    assert entry["day"] == on(3) and entry["passed"] == [first] and days.get_day("gramma", on(0)) is None


def test_the_email_says_how_long_they_have(three, clock):
    clock("2026-12-25 09:00")
    record = days.today_for(three)
    line = "No rush! You have until the end of Sunday, December 27."
    message = daily_question.compose_email(three, record)
    assert all(line in part.get_content() for part in message.iter_parts()) and line in daily_question.compose_text(three, record)
    record["sent"] = {"email": "2026-12-25T09:00:30-08:00"}
    clock("2026-12-26 12:00")
    assert daily_question.no_rush(three, record) == line    # sent again: still the same day
    assert daily_question.no_rush({**three, "days_each": 1}, record) == ""


def test_as_it_was_on_the_day_this_changed(three, clock, sent):
    """Gramma's went out on the 25th. Grandpa's was drawn on the 24th and never went out."""
    clock("2026-12-25 09:01")
    daily_question.send_due()
    storytellers.save({"id": "grandpa", "name": "Grandpa", "days_each": 3})
    clock("2026-12-24 15:04")
    drawn = days.today_for(storytellers.get("grandpa"))["card"]["question"]
    storytellers.save({**storytellers.get("grandpa"), "email": "grandpa@home.test"})
    clock("2026-12-26 09:01")
    daily_question.send_due()
    assert len(sent) == 1
    assert [daily_question.next_on(p).isoformat() for p in storytellers.everyone()] == ["2026-12-28", "2026-12-27"]
    clock("2026-12-27 09:01")
    daily_question.send_due()
    assert sent[1:] == [("2026-12-27", drawn)]
    clock("2026-12-28 09:01")
    daily_question.send_due()
    assert [day for day, _ in sent] == ["2026-12-25", "2026-12-27", "2026-12-28"]


def test_you_choose_how_many(three, clock, no_catch_up, monkeypatch):
    monkeypatch.setattr(daily_question, "email_configured", lambda: True)
    client = app.test_client()
    page = client.get("/admin").get_data(as_text=True)
    assert 'name="days_each" value="3"' in page and "The next question goes out" in page and "at 9:00 AM." in page
    form = {"born": "", "about": "", "leave_alone": "", "email": "", "send_at": "14:30"}
    for asked, kept in (("5", 5), ("0", 1), ("99", 30), ("", 3)):
        answer = client.post("/admin/gramma", data={**form, "days_each": asked}).get_json()
        assert storytellers.get("gramma")["days_each"] == kept and "without an email address" in answer["next"]
    answer = client.post("/admin/gramma", data={**form, "days_each": "2", "email": "g@home.test"}).get_json()
    assert answer["next"] == "The next question goes out today at 2:30 PM."


def test_it_starts_out_at_three():
    import re
    from pathlib import Path
    assert re.search(r'"days_each": 3,', Path(storytellers.__file__).read_text(encoding="utf-8"))
