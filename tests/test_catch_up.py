"""The work after a story: words completed, notes taken, new questions written."""

import time
from types import SimpleNamespace

from app.copilot.config import COPILOT_CONFIG, deck_path
from app.services import catch_up, days, knowledge, transcription
from app.services.transcription import LiveTranscript, to_wav
from app.shared_utils.blob_factory import read_json

from .support.fake_azure import say, silence
from .support.notes import card, cards, notes


def test_a_story_is_read_once_and_then_left_alone(gpt, gramma, tell):
    gpt.answers = {"record_story": notes(), "write_cards": cards("What was on the radio that night?")}
    tell("2026-12-01", "My brother hid a radio.")
    catch_up.catch_up(gramma)
    assert [name for name, _ in gpt.calls] == ["correct_words", "record_story", "write_cards"]
    assert knowledge.load("gramma")[0]["memory"]["summary"] == "You told about the radio."
    catch_up.catch_up(gramma)
    assert len(gpt.calls) == 3


def test_adding_to_a_story_has_it_read_again(gpt, gramma, tell):
    gpt.answers = {"record_story": notes(), "write_cards": cards("What was on the radio that night?")}
    tell("2026-12-01", "My brother hid a radio.")
    catch_up.catch_up(gramma)
    tell("2026-12-01", "And one night my father found it.", recording_id="later")
    catch_up.catch_up(gramma)
    assert len(gpt.calls) == 6
    assert "My brother hid a radio.\n\nAnd one night my father found it." in gpt.asked_for("record_story")[1]


class ContentFilter(Exception):
    status_code = 400


def test_one_story_that_cannot_be_read_does_not_hold_up_the_rest(gpt, gramma, tell):
    def read(request):
        return ContentFilter() if "the war" in request["input"][1]["content"] else notes("The bakery")
    gpt.answers = {"record_story": read, "write_cards": cards("Who worked beside you?")}
    tell("2026-12-01", "It was the war.")
    tell("2026-12-02", "I worked at a bakery.")
    catch_up.catch_up(gramma)
    assert [bool(d["memory"]) for d in knowledge.load("gramma")] == [False, True]
    assert read_json(deck_path("gramma"))["cards"][0]["question"] == "Who worked beside you?"


def test_what_keeps_failing_is_tried_less_and_less_often(gpt, gramma, tell, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(catch_up, "time", SimpleNamespace(monotonic=lambda: now[0]))
    gpt.answers = {"record_story": ContentFilter(), "write_cards": ContentFilter()}
    tell("2026-12-01", "It was the war.")
    for _ in range(24 * 12):        # one day: Azure opens the page every five minutes to keep the app awake
        catch_up.catch_up(gramma)
        now[0] += 5 * 60
    assert len(gpt.asked_for("record_story")) == len(gpt.asked_for("write_cards")) == 8
    tell("2026-12-01", "Then my brother came home.", recording_id="later")
    catch_up.catch_up(gramma)
    assert len(gpt.asked_for("record_story")) == 9      # a story that has changed is tried at once


def test_words_that_were_cut_short_are_completed_from_the_recording(gpt, live, gramma, tell):
    gpt.answers = {"record_story": notes(), "write_cards": cards("Who worked beside you?")}
    tell("2026-12-01", "w1", recording_id="cut", complete=False, wav=to_wav(say(1, 2) + silence(2.5) + say(3)))
    catch_up.catch_up(gramma)
    recording = days.get_day("gramma", "2026-12-01")["recordings"][0]
    assert recording["text"] == "W1 w2. W3." and recording["complete"]
    assert "W1 w2. W3." in gpt.asked_for("record_story")[0]


def test_a_recording_that_never_works_is_given_up_with_the_words_we_have(gpt, live, gramma, tell):
    gpt.answers = {"record_story": notes(), "write_cards": cards("Who worked beside you?")}
    live.fails = {"w1": 100}
    tell("2026-12-01", "w1 and more", recording_id="bad", complete=False, wav=to_wav(say(1)))
    for _ in range(catch_up.MAX_TRIES + 2):
        catch_up.catch_up(gramma)
    recording = days.get_day("gramma", "2026-12-01")["recordings"][0]
    assert recording["complete"] and recording["tries"] == catch_up.MAX_TRIES
    assert recording["text"] == "w1 and more"


def test_azure_being_away_does_not_use_up_the_tries(gpt, live, gramma, tell, monkeypatch):
    gpt.answers = {"record_story": notes(), "write_cards": cards("Who worked beside you?")}
    monkeypatch.setattr(catch_up, "FIRST_WAIT", 0)
    finish, away = LiveTranscript.finish, OSError("no way through")
    with monkeypatch.context() as outage:
        outage.setattr(transcription, "get_live_client", lambda: (_ for _ in ()).throw(away))
        outage.setattr(LiveTranscript, "finish", lambda self, patience: finish(self, 0.2))
        tell("2026-12-01", "w1", recording_id="cut", complete=False, wav=to_wav(say(1, 2)))
        for _ in range(catch_up.MAX_TRIES + 1):
            catch_up.catch_up(gramma)
    assert not days.get_day("gramma", "2026-12-01")["recordings"][0]["complete"]
    catch_up.catch_up(gramma)
    recording = days.get_day("gramma", "2026-12-01")["recordings"][0]
    assert recording["text"] == "W1 w2." and recording["complete"]


def test_the_first_cards_are_written_from_the_family_notes(gpt, gramma, clock):
    gpt.answers = {"write_cards": cards(card("Whose coat was that?", mode="new_leaf"))}
    catch_up.catch_up(gramma)
    assert "Grew up in Saskatoon." in gpt.asked_for("write_cards")[0]
    assert days.today_for(gramma)["card"]["question"] == "Whose coat was that?"


def test_asking_twice_queues_one_run_and_nothing_runs_without_azure(monkeypatch, gpt, gramma):
    runs = []
    monkeypatch.setattr(catch_up, "catch_up", lambda storyteller: runs.append(storyteller["id"]))
    catch_up.soon("gramma", after=0.2)
    catch_up.soon("gramma")
    time.sleep(0.6)
    assert runs == ["gramma"]
    monkeypatch.setitem(COPILOT_CONFIG, "azure_openai_endpoint", "")
    catch_up.soon("gramma")
    time.sleep(0.3)
    assert runs == ["gramma"]
