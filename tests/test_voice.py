"""A story played back in their own voice."""

import io
import wave

import pytest

from app import app
from app.services import days, knowledge
from app.services.transcription import BYTES_PER_SECOND, to_wav

URL = "/gramma/stories/2026-12-01/voice.wav"
ONE, TWO = b"\x01\x00" * 24000, b"\x02\x00" * 12000


@pytest.fixture
def client(no_catch_up):
    days._stitched.cache_clear()
    return app.test_client()


def sound(data):
    with wave.open(io.BytesIO(data)) as wav:
        return wav.readframes(wav.getnframes())


def test_all_the_parts_play_as_one(client, tell):
    tell("2026-12-01", "It was winter.", "a", wav=to_wav(ONE))
    tell("2026-12-01", "And cold.", "b", wav=to_wav(TWO))
    whole = client.get(URL)
    heard = sound(whole.data)
    assert whole.mimetype == "audio/wav" and heard.startswith(ONE) and heard.endswith(TWO)
    assert len(heard) == len(ONE) + len(TWO) + BYTES_PER_SECOND // 2
    piece = client.get(URL, headers={"Range": "bytes=0-1"})         # how an iPhone begins
    assert piece.status_code == 206 and piece.data == b"RI" and piece.headers["Content-Range"].endswith(f"/{len(whole.data)}")


def test_it_follows_the_story(client, tell):
    tell("2026-12-01", "It was winter.", "a", wav=to_wav(ONE))
    tell("2026-12-01", "No, wait.", "b", wav=to_wav(TWO))
    days.edit_story("gramma", "2026-12-01", "It was a cold winter. No, wait.", ["a", "b"])
    days.undo("gramma", "2026-12-01"), days.undo("gramma", "2026-12-01")
    assert sound(client.get(URL).data) == ONE                       # what she took out stays out
    page = client.get("/admin").get_data(as_text=True)
    assert f'data-play="{URL}">' in page
    days.start_over("gramma", "2026-12-01")
    assert client.get(URL).status_code == 404 and f'data-play="{URL}" hidden>' in client.get("/admin").get_data(as_text=True)


def test_a_typed_story_has_nothing_to_play(client, gramma, clock):
    days.today_for(gramma)
    days.edit_story("gramma", "2026-12-01", "I typed this.", [])
    assert client.get(URL).status_code == 404 and not knowledge.load("gramma")[0]["seconds"]
    assert f'data-play="{URL}" hidden>' in client.get("/admin").get_data(as_text=True)
    assert client.get("/gramma/stories/nonsense/voice.wav").status_code == 404
