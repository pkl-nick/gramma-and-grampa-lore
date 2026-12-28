"""A new question every few days, and all of those days to answer it."""

import html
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


def last_days(each):
    """The days, out of the fifteen, with a second email: none when a question has a single day."""
    return [n for n in range(15) if each > 1 and n % each == each - 1]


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
        assert len(sent) == n // each + 1 + sum(m <= n for m in last_days(each))
        assert days.today_for(someone)["day"] == on(n - n % each)
        assert daily_question.next_on(someone).isoformat() == on(n - n % each + each)
    assert [day for day, _ in sent] == sorted([on(n) for n in range(0, 15, each)] + [on(n - each + 1) for n in last_days(each)])


def test_an_answer_does_not_bring_the_next_one_sooner(three, clock, sent):
    clock(f"{on(0)} 09:01")
    daily_question.send_due()
    days.save_recording("gramma", on(0), {"id": "r", "started": "x", "seconds": 9.0, "text": "It was winter.", "complete": True})
    clock(f"{on(2)} 23:59")
    daily_question.send_due()
    assert days.today_for(three)["day"] == on(0) and len(sent) == 1        # too late at night for the reminder
    clock(f"{on(3)} 09:01")
    daily_question.send_due()
    assert [day for day, _ in sent] == [on(0), on(3)]


def test_sending_it_by_hand_never_moves_the_schedule(three, clock, sent):
    clock(f"{on(0)} 16:00")
    asked = days.today_for(three)["card"]["question"]
    for n in (1, 2):
        clock(f"{on(n)} 19:00")
        assert daily_question.send_now(three, three["email"]) and daily_question.next_on(three).isoformat() == on(3)
    clock(f"{on(3)} 09:01")
    daily_question.send_due()
    assert [question for _, question in sent[:2]] == [asked] * 2 and sent[2][0] == on(3) and sent[2][1] != asked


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
    line = "No rush! You have 3 days to answer before the next question goes out on Monday, December 28."
    message = daily_question.compose_email(three, record)
    assert all(line in part.get_content() for part in message.iter_parts()) and line in daily_question.compose_text(three, record)
    assert "You have 5 days" in daily_question.time_for_it({**three, "days_each": 5}, record)
    assert daily_question.time_for_it({**three, "days_each": 1}, record) == (
        "You have 1 day to answer before the next question goes out on Saturday, December 26.")
    clock("2026-12-26 12:00")                               # sent by hand, a day later
    assert daily_question.time_for_it(three, record) == (
        "No rush! You have until the end of Sunday, December 27. The next question goes out on Monday, December 28.")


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
    assert answer["next"] == "The next question goes out today at 2:30 PM. Each one gets a second email on its last day."


def test_it_starts_out_at_three():
    import re
    from pathlib import Path
    assert re.search(r'"days_each": 3,', Path(storytellers.__file__).read_text(encoding="utf-8"))


def test_the_last_day_asks_for_last_thoughts(three, clock, sent):
    clock(f"{on(0)} 09:01")
    daily_question.send_due()
    days.save_recording("gramma", on(0), {"id": "r", "started": "x", "seconds": 9.0, "text": "It was winter.", "complete": True})
    clock(f"{on(1)} 09:01")
    daily_question.send_due()
    assert len(sent) == 1
    clock(f"{on(2)} 08:59")
    daily_question.send_due()
    assert len(sent) == 1
    clock(f"{on(2)} 09:00")
    daily_question.send_due()
    daily_question.send_due()
    assert [day for day, _ in sent] == [on(0)] * 2              # told already or not: there may be more
    record = days.today_for(three)
    message = daily_question.compose_email(three, record)
    assert message["Subject"] == "Last day for this question: Wednesday, December 9"
    line = "Today is the last day for this question. Any last thoughts before we move on to a new one tomorrow?"
    for body in [html.unescape(part.get_content()) for part in message.iter_parts()] + [daily_question.compose_text(three, record)]:
        assert line in body and record["card"]["question"] in body and "No rush" not in body and "new question for you" not in body


def test_more_days_move_the_last_one(three, clock, sent):
    for n in (0, 2):
        clock(f"{on(n)} 09:01")
        daily_question.send_due()
    storytellers.save({**three, "days_each": 5})
    for n in (3, 4, 5):
        clock(f"{on(n)} 09:01")
        daily_question.send_due()
    assert [day for day, _ in sent] == [on(0), on(0), on(0), on(5)]


def test_by_hand_on_the_last_day_it_is_the_reminder(three, clock, sent):
    clock(f"{on(0)} 09:01")
    daily_question.send_due()
    clock(f"{on(2)} 08:00")
    assert daily_question.send_now(three, three["email"])
    clock(f"{on(2)} 09:01")
    daily_question.send_due()
    assert len(sent) == 2 and set(days.get_day("gramma", on(0))["sent"]) == {"email", "email_last_day"}


def test_no_reminder_of_a_question_they_never_got(three, clock, sent):
    clock(f"{on(0)} 16:00")
    days.today_for(three)
    clock(f"{on(2)} 09:01")
    daily_question.send_due()
    assert not sent
