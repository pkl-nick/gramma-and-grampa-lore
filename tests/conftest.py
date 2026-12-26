"""Every test gets its own empty storage folder and a stand-in for Azure OpenAI."""

import math
from datetime import datetime
from zoneinfo import ZoneInfo

import openai.resources.realtime  # noqa: F401  slow the first time; not while a test is timing words
import pytest

from app.copilot.config import COPILOT_CONFIG, deck_path
from app.services import catch_up, days, questions, storytellers, transcription
from app.shared_utils import azure_clients
from app.shared_utils.blob_factory import read_json, write_json

from .support.fake_azure import FakeGPT, FakeLive


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """No test can reach a real account, whatever is set on this computer."""
    for name, value in {"storage_account_name": "", "local_data_dir": str(tmp_path),
                        "azure_openai_endpoint": "", "azure_openai_live_endpoint": "",
                        "timezone": "America/Los_Angeles", "app_base_url": "https://stories.test", "addresses": {},
                        "gmail_address": "", "gmail_app_password": "", "sender_name": "",
                        "twilio_account_sid": "", "twilio_auth_token": "", "twilio_from": ""}.items():
        monkeypatch.setitem(COPILOT_CONFIG, name, value)
    monkeypatch.setitem(storytellers.DEFAULTS, "days_each", 1)      # a new question every day, unless a test says otherwise
    monkeypatch.setattr(azure_clients, "_live_client", None)
    monkeypatch.setattr(azure_clients, "_gpt_client", None)
    monkeypatch.setattr(azure_clients, "_token", lambda scope: "test-token")
    monkeypatch.setattr(transcription, "CATCH_UP_SPEED", math.inf)
    monkeypatch.setattr(catch_up, "_failed", {})


@pytest.fixture
def live(monkeypatch):
    with FakeLive() as fake:
        monkeypatch.setitem(COPILOT_CONFIG, "azure_openai_live_endpoint", fake.url)
        yield fake


@pytest.fixture
def gpt(monkeypatch):
    fake = FakeGPT()
    monkeypatch.setitem(COPILOT_CONFIG, "azure_openai_endpoint", "https://aoai.test")
    monkeypatch.setattr(azure_clients, "_gpt_client", fake)
    return fake


@pytest.fixture
def gramma():
    storytellers.save({"id": "gramma", "name": "Gramma", "about": "Grew up in Saskatoon."})
    return storytellers.get("gramma")


@pytest.fixture
def deck(gramma):
    """Gramma's cards for the coming days: deck(card("Q?")) sets them, deck() reads them."""
    def cards(*written) -> list:
        if written:
            write_json(deck_path("gramma"), {"cards": list(written), "written_after": "",
                                             "notes": questions.notes_mark(gramma)})
        return (read_json(deck_path("gramma")) or {"cards": []})["cards"]
    return cards


@pytest.fixture
def no_catch_up(monkeypatch):
    """Record requests to catch up instead of starting them."""
    asked = []
    monkeypatch.setattr(catch_up, "soon", lambda storyteller_id, after=0: asked.append(storyteller_id))
    return asked


@pytest.fixture
def clock(monkeypatch):
    """Sets what time it is where the grandparents live: clock("2026-12-23 09:00")."""
    def set_to(moment: str):
        now = datetime.fromisoformat(moment).replace(tzinfo=ZoneInfo("America/Los_Angeles"))
        monkeypatch.setattr(storytellers, "now_for", lambda storyteller: now)
    set_to("2026-12-01 10:00")
    return set_to


@pytest.fixture
def tell(clock, gramma):
    """Gramma tells a story on a day: tell("2026-12-01", "It was winter.")."""
    def on(day: str, story: str, recording_id: str = "", complete: bool = True, wav: bytes = b"") -> dict:
        clock(f"{day} 10:00")
        days.today_for(gramma)
        return days.save_recording("gramma", day, {
            "id": recording_id or f"r-{len(story)}", "started": f"{day}T10:00:00-08:00", "seconds": 300.0,
            "text": story, "complete": complete}, wav=wav)
    return on
