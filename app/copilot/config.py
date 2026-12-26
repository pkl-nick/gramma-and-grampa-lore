"""
Copilot Configuration — Grandparents Download

Everything that differs between deployments lives here, and every value can be set
from App Service configuration without a code change. The three text deployments are
named in shared_utils/reasoning_model_wrapper.py, one per kind of call.

There is deliberately no default AOAI endpoint or storage account: this app holds a
family's stories, so it must never fall back to a shared or work resource.
"""

import os
from pathlib import Path


def _host(address: str) -> str:
    """ "https://Gramma.azurewebsites.net/" -> "gramma.azurewebsites.net" """
    return address.strip().lower().split("://")[-1].strip("/")


COPILOT_CONFIG = {
    "copilot_id": "grandparents",

    # Root for all blob paths.
    "copilot_base_path": os.getenv("COPILOT_BASE_PATH", "GrandparentsDownload").strip().rstrip("/"),

    # Azure infrastructure. With no storage account, everything is kept in a local
    # folder instead. That folder is outside the repo because the repo may sit in a
    # synced directory (OneDrive), and recordings should not be copied there.
    "storage_account_name": os.getenv("STORAGE_ACCOUNT_NAME", "").strip(),
    "container_name": os.getenv("STORAGE_CONTAINER_NAME", "grandparents").strip(),
    "local_data_dir": os.getenv("LOCAL_DATA_DIR", str(Path.home() / "grandparents-download-data")),

    "azure_openai_endpoint": os.getenv("AZURE_OPENAI_ENDPOINT", "").strip().rstrip("/"),

    # Live transcription. Same resource by default; set the second endpoint only when
    # the text models live in a region that does not offer gpt-live-transcribe.
    "azure_openai_live_endpoint": (os.getenv("AZURE_OPENAI_LIVE_ENDPOINT", "").strip().rstrip("/")
                                   or os.getenv("AZURE_OPENAI_ENDPOINT", "").strip().rstrip("/")),
    "live_transcribe_deployment": os.getenv("LIVE_TRANSCRIBE_DEPLOYMENT", "gpt-live-transcribe").strip(),

    # Where this app is. App Service sets WEBSITE_HOSTNAME.
    "app_base_url": (os.getenv("APP_BASE_URL", "").strip().rstrip("/")
                     or (f"https://{_host(os.environ['WEBSITE_HOSTNAME'])}" if os.getenv("WEBSITE_HOSTNAME")
                         else "http://localhost:8000")),

    # Optional: a web address for each of them, so there is nothing to choose or remember.
    # Azure gives an app one name, so that takes two apps: the same code, the same settings
    # and the same storage account. See services/storytellers.py for who does what.
    "addresses": {"gramma": _host(os.getenv("GRAMMA_ADDRESS", "")),
                  "grandpa": _host(os.getenv("GRANDPA_ADDRESS", ""))},

    # The daily email goes out from this Gmail account. The app password comes from
    # https://myaccount.google.com/apppasswords; it is not the account's own password.
    # Google shows it in groups of four, so spaces are taken out.
    "gmail_address": os.getenv("GMAIL_ADDRESS", "").strip(),
    "gmail_app_password": os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", ""),
    "sender_name": os.getenv("SENDER_NAME", "").strip(),    # the name they see, ex. "Nick"

    # Optional: the same message as a text, through a Twilio number.
    "twilio_account_sid": os.getenv("TWILIO_ACCOUNT_SID", "").strip(),
    "twilio_auth_token": os.getenv("TWILIO_AUTH_TOKEN", "").strip(),
    "twilio_from": os.getenv("TWILIO_FROM", "").strip(),

    # Where they live: Mountain Time, with daylight saving. Decides when "today" starts, when
    # the email goes out and which hello they get.
    "timezone": os.getenv("TIMEZONE", "America/Denver"),
}


# =====================================================================
# DERIVED BLOB PATH HELPERS
# =====================================================================

def storytellers_path() -> str:
    """The grandparents: what they are called, the family's notes, where to email them."""
    return f"{COPILOT_CONFIG['copilot_base_path']}/storytellers.json"


def day_path(storyteller_id: str, day: str) -> str:
    """One day: the question asked and the story told. The source of truth."""
    return f"{COPILOT_CONFIG['copilot_base_path']}/{storyteller_id}/days/{day}.json"


def audio_path(storyteller_id: str, name: str) -> str:
    return f"{COPILOT_CONFIG['copilot_base_path']}/{storyteller_id}/audio/{name}.wav"


def notes_audio_path(storyteller_id: str, name: str) -> str:
    """The family talking about one of them, on the admin page."""
    return f"{COPILOT_CONFIG['copilot_base_path']}/{storyteller_id}/notes/{name}.wav"


def knowledge_base_path(storyteller_id: str) -> str:
    """What has been learned so far. Derived from the days, so it can be rebuilt."""
    return f"{COPILOT_CONFIG['copilot_base_path']}/{storyteller_id}/knowledge_base.json"


def photos_path() -> str:
    """The family's photos: a list, newest first, with one file per photo beside it."""
    return f"{COPILOT_CONFIG['copilot_base_path']}/photos/photos.json"


def photo_path(photo_id: str) -> str:
    return f"{COPILOT_CONFIG['copilot_base_path']}/photos/{photo_id}.jpg"


def deck_path(storyteller_id: str) -> str:
    """Question cards already written for the coming days."""
    return f"{COPILOT_CONFIG['copilot_base_path']}/{storyteller_id}/deck.json"


def visits_path(site: str) -> str:
    """Who opened the pages of one site, and how the microphone did."""
    return f"{COPILOT_CONFIG['copilot_base_path']}/visits/{site or 'all'}.json"
