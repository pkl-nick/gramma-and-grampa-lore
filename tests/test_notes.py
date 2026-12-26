"""The family talking on the admin page: the words go into a box, and stay there."""

import json

import pytest
from websockets.sync.client import connect

from app import app as pages
from app.services import knowledge, notes, recordings, storytellers
from app.services.transcription import from_wav
from app.shared_utils.blob_factory import read_bytes

from .support.fake_azure import say, silence, words_in
from .support.server import RunningApp
from .test_listen import Browser


class Family(Browser):
    path = "/admin/gramma/listen"

    def __init__(self, address, field="about", recording="talk-1"):
        super().__init__(address, recording)
        self.field, self.saved = field, None

    def connect(self):
        self.socket = connect(f"ws://{self.address}{self.path}").__enter__()
        self.socket.send(json.dumps({"field": self.field, "recording": self.recording, "bytes": len(self.audio)}))
        first = self._next()
        if first["type"] == "ready":
            self.received = first["received"]
            self._send(self.audio[self.received:])
        return self

    def _next(self):
        message = json.loads(self.socket.recv(timeout=10))
        if message["type"] == "words":
            self.passages[message["from"]:] = message["passages"]
        elif message["type"] == "saved":
            self.saved = message
        return message

    def finish(self):
        self.socket.send("done")
        while self.saved is None:
            self._next()
        return self.saved


@pytest.fixture
def app(clock, gramma, live, no_catch_up, monkeypatch):
    monkeypatch.setattr(recordings, "CHECK", 0.1)
    with RunningApp() as running:
        no_catch_up.clear()
        yield running.address


def test_what_they_say_goes_into_the_box_by_itself(app, live, no_catch_up):
    family = Family(app).connect().talk(say(1, 2)).until("w1 w2")
    assert family.finish() == {"type": "saved", "box": "Grew up in Saskatoon.\n\nW1 w2.", "added": "W1 w2.", "unfinished": False}
    gramma = storytellers.get("gramma")
    assert gramma["about"] == "Grew up in Saskatoon.\n\nW1 w2." and no_catch_up == ["gramma"]
    assert words_in(from_wav(read_bytes(gramma["dictated"]["talk-1"]["audio"]))) == "w1 w2"
    assert "their Gramma" in live.sessions[0]["prompt"] and "Saskatoon" in live.sessions[0]["keywords"]


def test_every_subject_to_avoid_gets_a_line(app):
    storytellers.save({**storytellers.get("gramma"), "leave_alone": ["The accident"]})
    Family(app, "leave_alone").connect().talk(say(1) + silence(2.5) + say(2)).finish()
    assert storytellers.get("gramma")["leave_alone"] == ["The accident", "W1", "W2"]


def test_closing_the_page_keeps_what_was_said(app):
    family = Family(app).connect().talk(say(1, 2)).until("w1 w2")
    family.socket.close(code=1001)
    again = Family(app)
    again.audio = family.audio
    again.connect()
    while again.saved is None:
        again._next()
    assert storytellers.get("gramma")["about"].endswith("W1 w2.")


def test_coming_back_with_more_replaces_the_shorter_version(app):
    first = Family(app).connect().talk(say(1))
    first.finish()
    same = Family(app)
    same.audio = first.audio
    assert same.connect().saved["added"] == "W1."
    more = Family(app)
    more.audio = first.audio + say(2)
    more.connect().finish()
    assert storytellers.get("gramma")["about"] == "Grew up in Saskatoon.\n\nW1 w2."


def test_nothing_said_changes_nothing(app, no_catch_up):
    assert Family(app).connect().talk(silence(1)).finish()["added"] == ""
    assert storytellers.get("gramma")["about"] == "Grew up in Saskatoon." and not no_catch_up


@pytest.mark.parametrize("path, field, recording", [
    ("/admin/nobody/listen", "about", "x"), ("/admin/gramma/listen", "email", "x"), ("/admin/gramma/listen", "about", "../x")])
def test_anything_else_is_turned_away(app, path, field, recording):
    family = Family(app, field, recording)
    family.path = path
    with pytest.raises(Exception, match="1008"):
        family.connect()


def test_it_can_be_taken_out_again_and_the_rest_of_the_page_keeps_it(gramma, clock, no_catch_up):
    notes.add("gramma", "about", "talk-1", "Pete was her brother.", 10, True, b"")
    client = pages.test_client()
    client.post("/admin/gramma", data={"born": "1938", "about": storytellers.get("gramma")["about"], "leave_alone": "",
                                       "email": "", "send_at": "09:00", "days_each": "3"})
    assert "talk-1" in storytellers.get("gramma")["dictated"]
    client.post("/admin/gramma/notes", data={"field": "about", "text": "Grew up in Saskatoon."})
    assert storytellers.get("gramma")["about"] == "Grew up in Saskatoon." and storytellers.get("gramma")["born"] == 1938
    assert client.post("/admin/gramma/notes", data={"field": "email", "text": "x"}).status_code == 400


def test_names_in_a_long_talk_are_not_crowded_out(gramma):
    talk = " ".join(f"Sentence{n} was about nothing." for n in range(150)) + " Then we saw Walter Kowalski in Omaha."
    spellings = knowledge.listening_hints({**gramma, "about": talk}, "")["spellings"]
    assert spellings[:2] == ["Walter Kowalski", "Omaha"] and len(spellings) == knowledge.MAX_SPELLINGS
