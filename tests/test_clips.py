"""The part of a recording a quote is from."""

import asyncio

import pytest

from app import app
from app.services import clips, days
from app.services.transcription import to_wav, transcribe_again

from .support.fake_azure import say, silence

DAY = "2026-12-01"


def part(recording_id, seconds, timing, **changes):
    return {"id": recording_id, "started": recording_id, "seconds": seconds, "text": " ".join(text for text, _ in timing),
            "timing": timing, "complete": True, "audio": recording_id, **changes}


TWO = {"recordings": [
    part("a", 20.0, [["We had a farm.", [[1.0, 3.0]]], ["The creek came up. I took the mare.", [[6.0, 8.0], [9.0, 11.0]]]]),
    part("b", 10.0, [["She was gray.", [[2.0, 4.0]]]])]}


def test_a_quote_leads_to_the_moment_it_was_said():
    assert clips.find(TWO, "we had a farm") == {"quote": "We had a farm.", "start": 0.8, "end": 3.3}
    assert clips.find(TWO, "I took the mare.") == {"quote": "I took the mare.", "start": 8.8, "end": 11.3}
    # The second recording comes after the first one and a breath.
    assert clips.find(TWO, "She was gray.") == {"quote": "She was gray.", "start": 22.3, "end": 24.8}


def test_a_quote_the_model_changed_a_little_is_shown_the_way_it_was_said():
    assert clips.find(TWO, "The creek came up and I took the mare")["quote"] == "The creek came up. I took the mare."
    assert clips.find(TWO, "Her father owned a bank in the city") is None and clips.find(TWO, "") is None


def test_words_that_were_changed_since_still_have_their_place():
    fixed = {**TWO, "edits": [{"covers": ["a"], "text": "We had a ranch. The creek came up. I took the bear. And typed this one."}]}
    assert clips.find(fixed, "We had a ranch.") == {"quote": "We had a ranch.", "start": 0.8, "end": 3.3}
    assert clips.find(fixed, "I took the bear.")["start"] == 8.8
    assert clips.find(fixed, "And typed this one.") == {"quote": "And typed this one."}        # nobody said it


def test_the_transcription_keeps_when_they_spoke(live):
    audio = silence(1) + say(1, 2) + silence(1) + say(3) + silence(2.5) + say(4)
    text, timing, complete = asyncio.run(transcribe_again(audio))
    assert complete and text == "W1 w2 w3. W4."
    assert timing == [["W1 w2 w3.", [[1.0, 1.6], [2.6, 2.9]]], ["W4.", [[5.4, 5.7]]]]


@pytest.mark.parametrize("quote, end", [
    ("We had a farm.", "We%20had%20a%20farm."),
    ("one two, three four five six seven eight nine-ten", "one%20two%2C%20three%20four,six%20seven%20eight%20nine%2Dten")])
def test_the_chat_gives_the_part_and_marks_the_words(no_catch_up, gpt, tell, quote, end):
    tell(DAY, quote, "a", wav=to_wav(say(1)))
    record = days.get_day("gramma", DAY)
    record["recordings"][0].update(timing=[[quote, [[1.0, 5.0]]]])
    days.save_recording("gramma", DAY, record["recordings"][0])
    gpt.answers = {"answer_family": {"answer": "Yes.", "passages": [{"story": DAY, "quote": quote}]}}
    [passage] = app.test_client().post("/chat/gramma", json={"messages": [{"role": "user", "text": "?"}]}).get_json()["passages"]
    assert passage["address"] == f"/gramma/stories/{DAY}#:~:text={end}"
    assert (passage["voice"], passage["start"], passage["end"]) == (f"/gramma/stories/{DAY}/voice.wav", 0.8, 5.3)
