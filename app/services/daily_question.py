"""
The question, sent to each grandparent on the first day of it, and once more on its last day,
for any last thoughts (days.next_after). Both go out at the time set on the admin page.

It goes out from your own Gmail, so it arrives from a name they know, and a reply comes
straight back to you. A text through Twilio is optional and carries the same message.

A thread checks once a minute whether it is anyone's time. What was sent is written in
the day document, so a restart never sends twice.
"""

import smtplib
import ssl
import threading
import time
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.utils import formataddr

import httpx
from jinja2 import Environment, PackageLoader

from ..copilot.config import COPILOT_CONFIG
from . import catch_up, days, storytellers

# How late the message may still go out when the app was down at the usual time.
LATEST_HOURS = 6

# Seconds before trying again when a message could not be sent.
TRY_AGAIN = 15 * 60

_templates = Environment(loader=PackageLoader("app"), autoescape=True)
# The most emails sent by hand in a day.
BY_HAND_A_DAY = 30

_try_again_at = {}
_by_hand = {}       # day -> how many of those went out
_started = False


# ── the message ─────────────────────────────────────────────────────────────
def link_for(storyteller: dict, record: dict) -> str:
    own = COPILOT_CONFIG["addresses"].get(storyteller["id"])       # which says whose it is
    return f"{storytellers.address_of(storyteller)}{'' if own else '/' + storyteller['id']}/{record['day']}"


def is_last_day(storyteller: dict, record: dict) -> bool:
    """Whether the next question comes tomorrow. A question of a single day has no last day."""
    today = storytellers.now_for(storyteller).date()
    return today == days.next_after(storyteller, record) - timedelta(days=1) and today.isoformat() != record["day"]


def _opening(storyteller: dict, record: dict) -> str:
    return ("Today is the last day for this question. Any last thoughts before we move on to a new one tomorrow?"
            if is_last_day(storyteller, record) else "Here's a new question for you!")


def time_for_it(storyteller: dict, record: dict) -> str:
    """How long they have, so they can pick a good moment. Sent by hand on a later day, the
    question has fewer days left, so then it names the last one."""
    if is_last_day(storyteller, record):
        return ""       # the opening says so
    today, following = storytellers.now_for(storyteller).date(), days.next_after(storyteller, record)
    left, last = (following - today).days, following - timedelta(days=1)
    if left < 1:
        return ""
    have = (f"You have {left} day{'s' if left > 1 else ''} to answer before the next question goes out"
            if left == storyteller["days_each"] else
            f"You have until the end of {last:%A}, {last:%B} {last.day}. The next question goes out")
    return f"{'No rush! ' if left > 1 else ''}{have} on {following:%A}, {following:%B} {following.day}."


def compose_email(storyteller: dict, record: dict) -> EmailMessage:
    today, question = storytellers.now_for(storyteller).date(), record["card"]["question"]
    hello, link, sender = storytellers.hello(storyteller), link_for(storyteller, record), COPILOT_CONFIG["sender_name"]
    opening, rush = _opening(storyteller, record), time_for_it(storyteller, record)
    about = "Last day for this question" if is_last_day(storyteller, record) else f"A new question for {storyteller['name']}"
    message = EmailMessage()
    # The date makes every subject different. Otherwise mail apps stack the days into
    # one conversation, and they would open an old question.
    message["Subject"] = f"{about}: {today:%A}, {today:%B} {today.day}"
    message["From"] = formataddr((sender, COPILOT_CONFIG["gmail_address"]))
    message["To"] = storyteller["email"]
    message.set_content(f"{hello}\n\n{opening}\n\n{question}\n\n"
                        + (f"{rush}\n\n" if rush else "") +
                        f"Tap here to tell me!\n{link}\n" + (f"\nLove, {sender}\n" if sender else ""))
    message.add_alternative(_templates.get_template("email.html").render(
        hello=hello, card=record["card"], link=link, sender=sender, opening=opening, rush=rush), subtype="html")
    return message


def compose_text(storyteller: dict, record: dict) -> str:
    rush = time_for_it(storyteller, record)
    return (f"{storytellers.hello(storyteller)} {_opening(storyteller, record)} {record['card']['question']} {rush + ' ' if rush else ''}"
            f"Tap here to tell me! {link_for(storyteller, record)}")


# ── the two ways to send it ─────────────────────────────────────────────────
def email_configured() -> bool:
    return bool(COPILOT_CONFIG["gmail_address"] and COPILOT_CONFIG["gmail_app_password"])


def text_configured() -> bool:
    return all(COPILOT_CONFIG[name] for name in ("twilio_account_sid", "twilio_auth_token", "twilio_from"))


def send_now(storyteller: dict, address: str) -> bool:
    """The current question, right now. To their own saved address it is the real thing, and
    counts as sent; to any other address it is a test. Returns whether it counted. The admin
    page is open to anyone, so there is an end to how many go out from your Gmail in a day."""
    today = date.today()
    if _by_hand.get(today, 0) >= BY_HAND_A_DAY:
        raise RuntimeError(f"That was {BY_HAND_A_DAY} emails by hand today, which is the most it sends")
    record = days.today_for(storyteller)
    send_email({**storyteller, "email": address}, record)
    _by_hand[today] = _by_hand.get(today, 0) + 1
    if address.lower() != storyteller["email"].lower():
        return False
    _mark_sent(storyteller, record, "email")
    return True


def _key(storyteller: dict, record: dict, way: str) -> str:
    return f"{way}_last_day" if is_last_day(storyteller, record) else way


def _was_sent(storyteller: dict, record: dict, way: str) -> bool:
    """The last day moves when the family gives them more days, so that one is kept by date."""
    sent = record.get("sent", {}).get(_key(storyteller, record, way), "")
    return sent.startswith(storytellers.day_for(storyteller)) if is_last_day(storyteller, record) else bool(sent)


def _mark_sent(storyteller: dict, record: dict, way: str) -> None:
    now = storytellers.now_for(storyteller).isoformat(timespec="seconds")
    record["sent"] = {**record.get("sent", {}), _key(storyteller, record, way): now}
    days.mark(storyteller["id"], record["day"], sent=record["sent"])


def send_email(storyteller: dict, record: dict) -> None:
    message = compose_email(storyteller, record)
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as gmail:
        gmail.starttls(context=ssl.create_default_context())
        gmail.login(COPILOT_CONFIG["gmail_address"], COPILOT_CONFIG["gmail_app_password"])
        gmail.send_message(message)


def send_text(storyteller: dict, record: dict) -> None:
    account = COPILOT_CONFIG["twilio_account_sid"]
    response = httpx.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{account}/Messages.json",
        auth=(account, COPILOT_CONFIG["twilio_auth_token"]), timeout=30,
        data={"To": storyteller["phone"], "From": COPILOT_CONFIG["twilio_from"],
              "Body": compose_text(storyteller, record)})
    if response.is_error:
        raise RuntimeError(f"Twilio answered {response.status_code}: {response.text[:300]}")


# ── on time ─────────────────────────────────────────────────────────────────
def _due_at(storyteller: dict, now: datetime) -> datetime:
    return datetime.combine(now.date(), datetime.strptime(storyteller["send_at"], "%H:%M").time(), now.tzinfo)


def _is_time(storyteller: dict) -> bool:
    now = storytellers.now_for(storyteller)
    due = _due_at(storyteller, now)
    return due <= now < due + timedelta(hours=LATEST_HOURS)


def _should_go(storyteller: dict, record: dict) -> bool:
    if is_last_day(storyteller, record):        # one they never got comes again tomorrow, as new
        return bool(record.get("sent") or days.story_of(record))
    # Not when they were up early and have told it already.
    return record["day"] == storytellers.day_for(storyteller) and not days.story_of(record)


def next_on(storyteller: dict) -> date:
    """The day the next question goes out."""
    now = storytellers.now_for(storyteller)
    today = days.get_day(storyteller["id"], now.date().isoformat())
    over = now >= _due_at(storyteller, now) + timedelta(hours=LATEST_HOURS)
    if today:
        waiting = not over and not today.get("sent") and not days.story_of(today)
        return now.date() if waiting else days.next_after(storyteller, today)
    day = days.new_question_on(storyteller)
    return day + timedelta(days=storyteller["days_each"]) if over and day == now.date() else day


def send_due() -> None:
    """Send every message whose time has come. One that fails does not hold up the rest."""
    for storyteller in storytellers.looked_after():
        ways = {"email": (email_configured, send_email), "phone": (text_configured, send_text)}
        ways = {way: send for way, (configured, send) in ways.items() if storyteller[way] and configured()}
        if not ways or not _is_time(storyteller):
            continue
        record = days.today_for(storyteller)
        if not _should_go(storyteller, record):
            continue
        for way, send in ways.items():
            key = storyteller["id"], way
            if _was_sent(storyteller, record, way) or time.monotonic() < _try_again_at.get(key, 0):
                continue
            try:
                send(storyteller, record)
            except Exception as e:  # noqa: BLE001
                _try_again_at[key] = time.monotonic() + TRY_AGAIN
                print(f"[daily-question] could not reach {storyteller['id']} by {way}, trying again in "
                      f"{TRY_AGAIN // 60} minutes: {type(e).__name__}: {e}")
                continue
            _mark_sent(storyteller, record, way)
            print(f"[daily-question] sent to {storyteller['id']} by {way}")
        catch_up.soon(storyteller["id"])    # a card was drawn, so the deck may need new ones


def _loop() -> None:
    while True:
        try:
            send_due()
        except Exception as e:  # noqa: BLE001
            print(f"[daily-question] {type(e).__name__}: {e}")
        time.sleep(60)


def start() -> None:
    """Start the daily messages for this process. Not from a laptop: a message with a
    localhost link would be no use to anyone."""
    global _started
    if _started or not (email_configured() or text_configured()):
        return
    if not COPILOT_CONFIG["app_base_url"].startswith("https://"):
        print("[daily-question] off: APP_BASE_URL is not a public https address")
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="daily-question").start()
