"""
Who has been here, for the admin page: which device opened what, and how the microphone did.

Nobody signs in, so a device is told apart by a cookie, and the family can give it a name.
A device that has opened the admin page is marked as the family's by itself. The internet
address is only kept scrambled, to see that two devices share a connection: the admin page is
open to anyone, so it must not show where Gramma and Grandpa are.

One document per site, because each site is an app of its own and both show all of it.
"""

import hashlib
import ipaddress
import secrets
import threading
import time
from datetime import datetime, timedelta

from ..copilot.config import COPILOT_CONFIG, visits_path
from ..shared_utils.blob_factory import read_json, write_json
from . import storytellers

EVENTS_KEPT = 5000          # many months, for the plots (services/usage.py)
DEVICES_KEPT = 100
MOST_A_MINUTE = 60          # anyone can send these, so there is an end to it
SAME_VISIT = timedelta(minutes=10)
SHOWN = 60

PAGES = {"question": "the question", "stories": "the Storybook", "story": "a story", "chat": "the chat",
         "admin": "the admin page", "home": "the front page"}
MICROPHONE = {"tapped": "Tapped the microphone button", "started": "The microphone started",
              "failed": "The microphone didn't start", "nothing": "Recorded, but no words were heard",
              "saved": "Saved a recording"}
PROBLEMS = {"NotAllowedError": "The microphone was blocked, or they didn't tap Allow",
            "NotFoundError": "No microphone was found", "NotSupportedError": "This browser can't record"}

_lock = threading.Lock()
_lately = []


def _now() -> datetime:
    return storytellers.now_for({"timezone": COPILOT_CONFIG["timezone"]})


# ── writing it down ─────────────────────────────────────────────────────────
def note(site: str, device: str, sent: dict, browser: str, address: str) -> str:
    """Write down one thing that happened. Returns the device's id, a new one the first time."""
    what, page = str(sent.get("what")), str(sent.get("page"))
    if page not in PAGES or (what != "opened" and what not in MICROPHONE):
        raise ValueError("Not something we keep")
    now = _now()
    with _lock:
        _lately[:] = [moment for moment in _lately if time.monotonic() - moment < 60]
        if len(_lately) >= MOST_A_MINUTE:
            return device
        _lately.append(time.monotonic())
        kept = read_json(visits_path(site)) or {"devices": {}, "events": []}
        if device not in kept["devices"]:
            device = secrets.token_hex(8)
            kept["devices"][device] = {"name": "", "family": False}
        known = kept["devices"][device]
        known.update(kind=kind_of(browser, bool(sent.get("touch"))), zone=str(sent.get("zone") or "")[:40],
                     connection=_connection(address), last=now.isoformat(timespec="seconds"),
                     family=known["family"] or page == "admin")
        event = {"at": known["last"], "device": device, "page": page, "what": what, "detail": str(sent.get("detail") or "")[:120]}
        if not (what == "opened" and any(
                e["device"] == device and e["page"] == page and e["what"] == what
                and now - datetime.fromisoformat(e["at"]) < SAME_VISIT for e in kept["events"][-20:])):
            kept["events"] = (kept["events"] + [event])[-EVENTS_KEPT:]
        newest = sorted(kept["devices"], key=lambda d: (bool(kept["devices"][d]["name"]), kept["devices"][d]["last"]))[-DEVICES_KEPT:]
        kept["devices"] = {d: kept["devices"][d] for d in kept["devices"] if d in newest}
        write_json(visits_path(site), kept)
    return device


def name_device(site: str, device: str, name: str) -> bool:
    with _lock:
        kept = read_json(visits_path(site)) or {"devices": {}}
        if device not in kept["devices"]:
            return False
        kept["devices"][device]["name"] = name.strip()[:40]
        write_json(visits_path(site), kept)
    return True


def kind_of(browser: str, touch: bool) -> str:
    """ "iPad, Safari". An iPad says it is a Mac, but a Mac has no touch screen."""
    def first(names, otherwise):
        return next((name for sign, name in names if sign in browser), otherwise)
    device = "iPad" if touch and "Macintosh" in browser else first((
        ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Macintosh", "Mac"),
        ("Windows", "Windows computer"), ("CrOS", "Chromebook")), "Unknown device")
    app = first((("Edg", "Edge"), ("CriOS", "Chrome"), ("FxiOS", "Firefox"), ("Firefox", "Firefox"),
                 ("Chrome", "Chrome"), ("Safari", "Safari")), "")
    return f"{device}, {app}" if app else device


def _connection(address: str) -> str:
    """The same for every device in one house. `address` is what Azure passes on: the last
    one in it is the real one, with a port."""
    last = address.split(",")[-1].strip()
    try:
        ip = ipaddress.ip_address(last[1:].split("]")[0] if last.startswith("[") else last.rsplit(":", 1)[0] if last.count(":") == 1 else last)
    except ValueError:
        return ""
    house = str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else str(ip)
    return hashlib.sha256(house.encode()).hexdigest()[:12]


# ── for the admin page ──────────────────────────────────────────────────────
def everything() -> dict:
    """{devices, events}, newest first, in words."""
    names = {person["id"]: f"{person['name']}'s site" for person in storytellers.everyone()}
    devices, events = [], []
    for site in [*names, ""]:
        kept = read_json(visits_path(site)) or {"devices": {}, "events": []}
        devices += [{**device, "id": d, "site_id": site or "all", "site": names.get(site, "")} for d, device in kept["devices"].items()]
        events += [{**event, "site": names.get(site, ""), "by": (site or "all", event["device"])} for event in kept["events"]]
    devices.sort(key=lambda d: d["last"])
    houses = list(dict.fromkeys(d["connection"] for d in devices if d["connection"]))
    called = {}
    for device in devices:
        called[device["site_id"], device["id"]] = device["name"] or device["kind"] + (" (family)" if device["family"] else "")
        device["about"] = " · ".join(filter(None, (
            device["kind"], device["site"], f"{device['zone'].split('/')[-1].replace('_', ' ')} time" if device["zone"] else "",
            f"connection {houses.index(device['connection']) + 1}" if device["connection"] else "",
            "has opened the admin page" if device["family"] else "", f"last here {_when(device['last'])}")))
    shown = [{"when": _when(e["at"]), "who": called.get(e["by"], "A device from before"), "site": e["site"],
              "text": _words(e), "trouble": e["what"] in ("failed", "nothing")}
             for e in sorted(events, key=lambda e: e["at"])[::-1][:SHOWN]]
    return {"devices": devices[::-1], "events": shown}


def _words(event: dict) -> str:
    if event["what"] == "opened":
        return f"Opened {PAGES[event['page']]}"
    if event["what"] == "failed":
        cause = event["detail"].split(":")[0]
        return PROBLEMS.get(cause) or MICROPHONE["failed"] + (f" ({event['detail']})" if event["detail"] else "")
    return MICROPHONE[event["what"]]


def _when(at: str) -> str:
    moment = datetime.fromisoformat(at)
    ago = (_now().date() - moment.date()).days
    day = {0: "today", 1: "yesterday"}.get(ago) or f"{moment:%B} {moment.day}"
    return f"{day} at {moment.hour % 12 or 12}:{moment:%M %p}"
