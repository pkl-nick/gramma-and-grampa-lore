"""The daily email and text. Nothing leaves this computer: SMTP and Twilio are stand-ins."""

from urllib.parse import parse_qs

import httpx
import pytest

from app.copilot.config import COPILOT_CONFIG
from app.services import daily_question, days, storytellers


class Gmail:
    """smtplib.SMTP, as far as this app uses it."""
    sent, steps, broken = [], [], False

    def __init__(self, host, port, timeout):
        assert (host, port) == ("smtp.gmail.com", 587)
        if Gmail.broken:
            raise OSError("no network")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def starttls(self, context):
        Gmail.steps.append("encrypted")

    def login(self, user, password):
        Gmail.steps.append((user, password))

    def send_message(self, message):
        Gmail.sent.append(message)


@pytest.fixture
def gmail(monkeypatch, no_catch_up, clock):
    Gmail.sent, Gmail.steps, Gmail.broken = [], [], False
    monkeypatch.setattr(daily_question.smtplib, "SMTP", Gmail)
    monkeypatch.setattr(daily_question, "_try_again_at", {})
    for name, value in {"gmail_address": "nick@gmail.test", "gmail_app_password": "abcdefgh",
                        "sender_name": "Nick"}.items():
        monkeypatch.setitem(COPILOT_CONFIG, name, value)
    storytellers.save({"id": "gramma", "name": "Gramma", "email": "gramma@home.test", "send_at": "09:00"})
    return Gmail


def test_it_goes_out_once_at_the_time_they_like(gmail, clock):
    clock("2026-12-23 08:59")
    daily_question.send_due()
    assert not gmail.sent
    for moment in ("09:00", "09:01", "11:00"):
        clock(f"2026-12-23 {moment}")
        daily_question.send_due()
    assert len(gmail.sent) == 1 and gmail.steps == ["encrypted", ("nick@gmail.test", "abcdefgh")]
    clock("2026-12-24 09:00")
    daily_question.send_due()
    assert len(gmail.sent) == 2


def test_the_email_has_the_question_and_the_way_in(gmail, clock):
    clock("2026-12-23 09:00")
    daily_question.send_due()
    [message] = gmail.sent
    question = days.get_day("gramma", "2026-12-23")["card"]["question"]
    assert message["To"] == "gramma@home.test" and message["From"] == "Nick <nick@gmail.test>"
    assert message["Subject"] == "A new question for Gramma: Wednesday, December 23"
    plain, html = (part.get_content() for part in message.iter_parts())
    for body in (plain, html.replace("&#39;", "'")):
        assert question in body and "https://stories.test/gramma/2026-12-23" in body and "Love, Nick" in body
        assert "Good morning, Gramma!" in body and "Here's a new question for you!" in body


def test_with_an_app_for_each_of_them_every_app_keeps_to_its_own_person(gmail, clock, monkeypatch):
    storytellers.save({"id": "grandpa", "name": "Grandpa", "email": "grandpa@home.test"})
    monkeypatch.setitem(COPILOT_CONFIG, "addresses", {"gramma": "gramma.test", "grandpa": "grandpa.test"})
    clock("2026-12-23 09:00")
    for app in ("https://gramma.test", "https://grandpa.test"):
        monkeypatch.setitem(COPILOT_CONFIG, "app_base_url", app)
        daily_question.send_due()
        message = gmail.sent[-1]
        name = app.split("//")[1].split(".")[0]
        assert message["To"] == f"{name}@home.test" and f"{app}/2026-12-23" in message.as_string()
    assert len(gmail.sent) == 2


def test_one_app_with_two_addresses_does_everything(gmail, monkeypatch):
    monkeypatch.setitem(COPILOT_CONFIG, "addresses", {"gramma": "gramma.test", "grandpa": "grandpa.test"})
    assert storytellers.looked_after() == storytellers.everyone()


def test_every_day_has_its_own_subject(gmail, clock):
    for day in ("2026-12-23", "2026-12-24"):
        clock(f"{day} 09:00")
        daily_question.send_due()
    assert len({message["Subject"] for message in gmail.sent}) == 2


def test_the_page_shows_the_question_from_the_email(gmail, clock, gramma):
    storytellers.save({"id": "gramma", "name": "Gramma", "email": "gramma@home.test"})
    clock("2026-12-23 09:00")
    daily_question.send_due()
    clock("2026-12-23 15:00")
    assert days.today_for(storytellers.get("gramma"))["card"]["question"] in gmail.sent[0].as_string().replace("=\n", "")


def test_no_email_when_they_told_the_story_before_breakfast(gmail, clock):
    clock("2026-12-23 06:00")
    days.today_for(storytellers.get("gramma"))
    days.save_recording("gramma", "2026-12-23", {"id": "r", "started": "", "seconds": 9.0, "text": "Up early.",
                                               "complete": True})
    clock("2026-12-23 09:00")
    daily_question.send_due()
    assert not gmail.sent


def test_a_failure_is_tried_again_after_a_while_and_not_every_minute(gmail, clock, monkeypatch):
    clock("2026-12-23 09:00")
    gmail.broken = Gmail.broken = True
    daily_question.send_due()
    Gmail.broken = False
    daily_question.send_due()
    assert not gmail.sent
    monkeypatch.setattr(daily_question.time, "monotonic", lambda: 10 ** 9)
    daily_question.send_due()
    assert len(gmail.sent) == 1


def test_an_app_that_wakes_up_at_night_does_not_wake_them(gmail, clock):
    clock("2026-12-23 21:00")
    daily_question.send_due()
    assert not gmail.sent


def test_a_grandparent_without_an_email_address_gets_none(gmail, clock):
    storytellers.save({"id": "gramma", "name": "Gramma"})
    clock("2026-12-23 09:00")
    daily_question.send_due()
    assert not gmail.sent


def test_the_text_carries_the_same_message(gmail, clock, monkeypatch):
    for name, value in {"twilio_account_sid": "AC1", "twilio_auth_token": "t", "twilio_from": "+15550001"}.items():
        monkeypatch.setitem(COPILOT_CONFIG, name, value)
    texts = []

    def twilio(request):
        texts.append((str(request.url), {k: v[0] for k, v in parse_qs(request.content.decode()).items()}))
        return httpx.Response(201, json={"sid": "SM1"})
    monkeypatch.setattr(daily_question.httpx, "post", httpx.Client(transport=httpx.MockTransport(twilio)).post)
    storytellers.save({"id": "gramma", "name": "Gramma", "phone": "+15550002"})
    clock("2026-12-23 09:00")
    daily_question.send_due()
    daily_question.send_due()
    [(url, text)] = texts
    assert url == "https://api.twilio.com/2010-04-01/Accounts/AC1/Messages.json"
    assert text["To"] == "+15550002" and text["From"] == "+15550001"
    assert text["Body"].startswith("Good morning, Gramma! ")
    assert text["Body"].endswith("https://stories.test/gramma/2026-12-23")
    assert not gmail.sent


def test_it_never_starts_from_a_laptop_or_without_an_account(gmail, monkeypatch):
    started = []
    monkeypatch.setattr(daily_question, "_started", False)
    monkeypatch.setattr(daily_question.threading, "Thread",
                        lambda **k: type("T", (), {"start": lambda self: started.append(k["name"])})())
    monkeypatch.setitem(COPILOT_CONFIG, "app_base_url", "http://localhost:8000")
    daily_question.start()
    monkeypatch.setitem(COPILOT_CONFIG, "app_base_url", "https://stories.test")
    monkeypatch.setitem(COPILOT_CONFIG, "gmail_app_password", "")
    daily_question.start()
    assert not started
    monkeypatch.setitem(COPILOT_CONFIG, "gmail_app_password", "abcdefgh")
    daily_question.start()
    daily_question.start()
    assert started == ["daily-question"]
