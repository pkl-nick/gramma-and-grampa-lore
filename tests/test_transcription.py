"""The live transcription, against a stand-in that speaks the realtime protocol."""

import asyncio
import time

from app.copilot.config import COPILOT_CONFIG
from app.services import transcription
from app.services.transcription import LiveTranscript, PauseFinder, transcribe_again

from .support.fake_azure import say, silence, words_in

A_PAUSE = silence(2.5)


async def until(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "waited too long"
        await asyncio.sleep(0.01)


def tell(audio: bytes, **hints):
    """Transcribe a whole recording. Returns (text, complete)."""
    text, _timing, complete = asyncio.run(transcribe_again(audio, **hints))
    return text, complete


def test_words_show_up_while_they_are_still_talking(live):
    async def scenario():
        transcript = LiveTranscript()
        transcript.hear(say(1, 2, 3))
        await until(lambda: transcript.text() == "w1 w2 w3")
        assert not transcript.passages[0].final and not live.committed

        transcript.hear(A_PAUSE)                    # now the words become final
        await until(lambda: transcript.passages[0].final)
        assert transcript.text() == "W1 w2 w3."

        transcript.hear(say(4))
        await until(lambda: transcript.text() == "W1 w2 w3. w4")
        assert await transcript.finish()
        assert transcript.text() == "W1 w2 w3. W4."
    asyncio.run(scenario())


def test_a_passage_ends_at_a_pause_and_never_inside_a_word(live):
    text, complete = tell(say(1, 2) + silence(1) + say(3) + A_PAUSE + say(4, 5) + A_PAUSE)
    assert complete and text == "W1 w2 w3. W4 w5."
    assert [words_in(audio) for audio in live.committed] == ["w1 w2 w3", "w4 w5"]


def test_someone_who_never_pauses_is_still_split_up():
    finder = PauseFinder()

    def seconds_until_over(audio):
        finder.start_passage()
        for start in range(0, len(audio), 4800):
            finder.hear(audio[start:start + 4800])
            if finder.passage_is_over():
                return round(finder.length)
    assert seconds_until_over(say(*range(400))) == 75
    assert seconds_until_over(say(*range(155)) + silence(0.5) + say(*range(60))) == 47


def test_a_new_paragraph_after_a_long_pause(live):
    text, _ = tell(say(1) + silence(5) + say(2) + A_PAUSE + say(3))
    assert text == "W1.\n\nW2. W3."


def test_nothing_is_lost_or_doubled_when_the_connection_drops(live):
    live.cuts = [(3.0, "drop"), (1.0, "close"), (6.0, "drop")]
    story = b"".join(say(*range(n, n + 5)) + A_PAUSE for n in range(0, 40, 5))
    text, complete = tell(story)
    assert complete and len(live.sessions) == 4
    assert text.lower().replace(".", "").split() == [f"w{n}" for n in range(40)]


def test_words_stay_on_screen_while_reconnecting(live):
    async def scenario():
        live.cuts = [(0.9, "drop")]
        transcript, seen = LiveTranscript(), []
        transcript.hear(say(1, 2, 3))
        await until(lambda: transcript.trouble)
        while transcript.trouble:
            seen.append(transcript.text())
            await asyncio.sleep(0.01)
        assert len(set(seen)) == 1 and seen[0].startswith("w1 w2")
        transcript.hear(say(4))
        assert await transcript.finish()
        assert transcript.text() == "W1 w2 w3 w4."
    asyncio.run(scenario())


def test_final_words_may_arrive_late_and_out_of_order(live):
    live.finals_late = True
    text, complete = tell(say(1) + A_PAUSE + say(2) + A_PAUSE)
    assert complete and text == "W1. W2."


def test_a_setting_the_model_does_not_take_is_dropped(live):
    live.refuses = {"delay", "keywords"}
    text, complete = tell(say(1), spellings=["Ruthie"], languages=["en"])
    assert complete and text == "W1."
    assert live.sessions == [{"model": "gpt-live-transcribe", "languages": ["en"]}]


def test_names_are_passed_on_without_characters_the_service_refuses(live):
    tell(say(1), spellings=["Ruthie", "Mr.\r\nKowalski", "<b>Saskatoon</b>", "  "], prompt="A story")
    assert live.sessions[0]["keywords"] == ["Ruthie", "Mr. Kowalski", "bSaskatoon/b"]
    assert live.sessions[0]["prompt"] == "A story"


def test_a_passage_that_fails_once_is_tried_again(live):
    live.fails = {"w1 w2": 1}
    assert tell(say(1, 2) + A_PAUSE + say(3)) == ("W1 w2. W3.", True)


def test_a_passage_that_keeps_failing_keeps_its_words_and_is_reported(live):
    live.fails = {"w1 w2": 2}
    assert tell(say(1, 2) + A_PAUSE + say(3)) == ("w1 w2 W3.", False)


def test_silence_is_an_empty_story(live):
    assert tell(silence(4)) == ("", True)
    assert not live.committed


def test_without_azure_the_recording_is_kept(monkeypatch):
    monkeypatch.setitem(COPILOT_CONFIG, "azure_openai_live_endpoint", "http://127.0.0.1:9")

    async def scenario():
        transcript = LiveTranscript()
        transcript.hear(say(1, 2, 3))
        assert not await transcript.finish(patience=1)
        assert words_in(transcript.audio) == "w1 w2 w3"
    asyncio.run(scenario())


def test_a_recording_survives_the_trip_to_a_wav_file():
    audio = say(1, 2) + silence(0.5)
    assert transcription.from_wav(transcription.to_wav(audio)) == audio
