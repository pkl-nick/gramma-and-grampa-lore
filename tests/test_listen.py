"""The live connection, from the browser's side: real server, real WebSockets."""

import contextlib
import json
import time

import pytest
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from app.copilot.config import COPILOT_CONFIG
from app.services import days, recordings
from app.services.transcription import BYTES_PER_SECOND, from_wav

from .support.fake_azure import say, silence, words_in
from .support.server import RunningApp

DAY = "2026-12-01"


class Browser:
    """What app/static/js/today.js does: keeps the audio, sends what we do not have."""

    path = "/gramma/listen"

    def __init__(self, address, recording="rec-1", day=DAY):
        self.address, self.recording, self.day = address, recording, day
        self.audio, self.passages, self.story = b"", [], None

    def connect(self):
        self.socket = connect(f"ws://{self.address}{self.path}").__enter__()
        self.socket.send(json.dumps({"day": self.day, "recording": self.recording, "bytes": len(self.audio)}))
        first = self._next()
        if first["type"] == "ready":
            self.received = first["received"]
            self._send(self.audio[self.received:])
        return self

    def talk(self, audio):
        self.audio += audio
        self._send(audio)
        return self

    def _send(self, audio):
        for start in range(0, len(audio), 4800):
            self.socket.send(audio[start:start + 4800])

    def _next(self):
        message = json.loads(self.socket.recv(timeout=10))
        if message["type"] == "words":
            self.passages[message["from"]:] = message["passages"]
        elif message["type"] == "saved":
            self.story = message["story"]
        return message

    def words(self):
        return " ".join(p["text"] for p in self.passages if p["text"])

    def until(self, words):
        while self.words() != words:
            self._next()
        return self

    def finish(self):
        self.socket.send("done")
        return self.until_saved()

    def until_saved(self):
        while self.story is None:
            self._next()
        return self.story


@pytest.fixture
def app(clock, gramma, live, no_catch_up, monkeypatch):
    monkeypatch.setattr(recordings, "CHECK", 0.1)
    days.today_for(gramma)
    with RunningApp() as running:
        no_catch_up.clear()     # starting up asks for one
        yield running.address


def the_recordings():
    return days.get_day("gramma", DAY)["recordings"]


def test_talking_shows_the_words_and_saves_the_story(app, no_catch_up):
    browser = Browser(app).connect().talk(say(1, 2))
    browser.until("w1 w2")
    assert not browser.passages[0]["final"]
    browser.talk(silence(2.5) + say(3)).until("W1 w2. w3")
    assert browser.finish() == "W1 w2. W3."
    [recording] = the_recordings()
    assert recording["text"] == "W1 w2. W3." and recording["complete"]
    assert words_in(from_wav(days.read_audio(recording))) == "w1 w2 w3"
    assert no_catch_up == ["gramma"]


def test_after_a_dropped_connection_only_the_rest_is_sent(app):
    browser = Browser(app).connect().talk(say(1, 2) + silence(2.5)).until("W1 w2.")
    browser.socket.socket.close()       # the Wi-Fi goes, without a goodbye
    browser.audio += say(3)             # they keep talking
    browser.passages = []
    browser.connect()
    assert browser.received == len(say(1, 2) + silence(2.5))
    assert browser.until("W1 w2. w3").finish() == "W1 w2. W3."
    assert len(the_recordings()) == 1


def test_what_arrives_late_over_an_old_connection_is_not_counted_twice(app):
    old = Browser(app).connect().talk(say(1)).until("w1")
    new = Browser(app)
    new.audio = old.audio + say(2)
    assert new.connect().received == len(old.audio)
    with contextlib.suppress(ConnectionClosed):     # the app may hang up on it at any point
        old._send(say(2))               # was still under way when they came back
    old.socket.close(code=1001)         # and this is not them closing the page
    assert new.until("w1 w2").talk(say(3)).until("w1 w2 w3").finish() == "W1 w2 w3."
    assert the_recordings()[0]["seconds"] == len(new.audio) / BYTES_PER_SECOND


def test_after_a_restart_the_whole_recording_is_sent_again(app):
    browser = Browser(app).connect().talk(say(1, 2)).until("w1 w2")
    recordings._open.clear()
    browser.socket.socket.close()
    browser.audio += say(3)
    assert browser.connect().received == 0
    assert browser.finish() == "W1 w2 w3."
    assert [r["text"] for r in the_recordings()] == ["W1 w2 w3."]


def test_coming_back_to_a_recording_that_ended_by_itself(app, monkeypatch):
    browser = Browser(app).connect().talk(say(1)).until("w1")
    browser.finish()
    again = Browser(app)
    again.audio = browser.audio
    again.connect()
    assert again.story == "W1."                 # nothing new was said: nothing is sent
    more = Browser(app)
    more.audio = browser.audio + say(2)
    assert more.connect().received == 0         # more was said: it replaces the first
    assert more.finish() == "W1 w2." and len(the_recordings()) == 1


def test_closing_the_page_saves_the_story(app):
    browser = Browser(app).connect().talk(say(1, 2)).until("w1 w2")
    browser.socket.close(code=1001)
    deadline = time.monotonic() + 5
    while not the_recordings() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert [r["text"] for r in the_recordings()] == ["W1 w2."]


def test_walking_away_without_tapping_done_saves_the_story(app, monkeypatch):
    browser = Browser(app).connect().talk(say(1)).until("w1")
    monkeypatch.setattr(recordings, "QUIET_LIMIT", 0)
    assert browser.until_saved() == "W1."


def test_adding_to_the_story_starts_a_new_paragraph(app):
    Browser(app, "rec-1").connect().talk(say(1)).finish()
    assert Browser(app, "rec-2").connect().talk(say(2)).finish() == "W1.\n\nW2."


def test_on_a_site_of_their_own_the_name_is_left_out(app, monkeypatch):
    monkeypatch.setitem(COPILOT_CONFIG, "addresses", {"gramma": app, "grandpa": "grandpa.test"})
    browser = Browser(app)
    browser.path = "/listen"
    assert browser.connect().talk(say(1)).finish() == "W1."


def test_the_page_is_told_what_can_be_taken_back(app):
    browser = Browser(app, "rec-1").connect().talk(say(1))
    browser.socket.send("done")
    while (message := browser._next())["type"] != "saved":
        pass
    assert message == {"type": "saved", "story": "W1.", "parts": ["rec-1"], "undo": "recording", "unfinished": False}


def test_a_tap_without_a_word_saves_nothing(app, no_catch_up):
    assert Browser(app).connect().talk(silence(1)).finish() == ""
    assert the_recordings() == [] and no_catch_up == []


def test_storage_being_away_for_a_moment_loses_nothing(app, monkeypatch):
    save, failures = days.save_recording, [OSError("storage"), OSError("storage")]
    monkeypatch.setattr(days, "save_recording",
                        lambda *a, **k: (_ for _ in ()).throw(failures.pop()) if failures else save(*a, **k))
    monkeypatch.setattr(recordings, "TRY_AGAIN", 0.05)
    assert Browser(app).connect().talk(say(1)).finish() == "W1."


def test_a_page_left_open_since_a_day_that_is_gone_still_works(app):
    assert Browser(app, day="2026-01-01").connect().talk(say(1)).finish() == "W1."
    assert len(the_recordings()) == 1
