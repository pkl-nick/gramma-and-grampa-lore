"""Who has been here, and how the microphone did."""

import pytest

from app import app
from app.copilot.config import COPILOT_CONFIG
from app.services import visits

IPAD = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"


@pytest.fixture(autouse=True)
def fresh(clock, no_catch_up, monkeypatch):
    monkeypatch.setattr(visits, "_lately", [])
    monkeypatch.setitem(COPILOT_CONFIG, "addresses", {"gramma": "gramma.test", "grandpa": "grandpa.test"})


def tell(client, what="opened", page="question", host="gramma.test", ip="1.2.3.4:5000", **more):
    return client.post("/seen", json={"what": what, "page": page, "zone": "America/Denver", "touch": True, **more},
                       base_url=f"https://{host}", headers={"User-Agent": IPAD, "X-Forwarded-For": f"9.9.9.9, {ip}"})


def test_a_device_is_known_again_and_can_be_named(clock):
    client = app.test_client()
    assert tell(client).status_code == 204 and tell(client).status_code == 204        # one visit, not two
    clock("2026-12-01 17:14")
    tell(client, "tapped"), tell(client, "failed", detail="NotAllowedError: Permission denied")
    seen = visits.everything()
    [device] = seen["devices"]
    assert device["about"] == "iPad, Safari · Gramma's site · Denver time · connection 1 · last here today at 5:14 PM"
    assert [e["text"] for e in seen["events"]] == ["The microphone was blocked, or they didn't tap Allow",
                                                   "Tapped the microphone button", "Opened the question"]
    assert seen["events"][0]["trouble"] and not seen["events"][1]["trouble"]
    assert client.post(f"/admin/visits/gramma/{device['id']}", data={"name": " <Gramma> "}).status_code == 200
    page = client.get("/admin").get_data(as_text=True)
    assert "&lt;Gramma&gt; · Gramma&#39;s site · today at 5:14 PM" in page and "1.2.3.4" not in page
    assert client.post("/admin/visits/gramma/nobody", data={"name": "x"}).status_code == 404


def test_the_family_is_told_apart_by_the_admin_page_and_the_connection():
    gramma, nick, grandpa = (app.test_client() for _ in range(3))
    tell(gramma), tell(nick, page="admin", ip="5.6.7.8:1"), tell(grandpa, host="grandpa.test", ip="1.2.3.4:77")
    about = {d["about"].split(" · last")[0] for d in visits.everything()["devices"]}
    assert about == {"iPad, Safari · Gramma's site · Denver time · connection 1",
                     "iPad, Safari · Gramma's site · Denver time · connection 2 · has opened the admin page",
                     "iPad, Safari · Grandpa's site · Denver time · connection 1"}


def test_nonsense_and_floods_are_kept_out():
    client = app.test_client()
    assert tell(client, "hacked").status_code == tell(client, page="x").status_code == client.post("/seen", data="x").status_code == 400
    for number in range(visits.MOST_A_MINUTE + 5):
        assert tell(client, "tapped").status_code == 204
    assert len(visits.read_json(visits.visits_path("gramma"))["events"]) == visits.MOST_A_MINUTE


def test_ipv6_is_one_house_and_a_strange_address_is_none():
    assert visits._connection("[2001:db8:1:2::5]:80") == visits._connection("2001:db8:1:2:9::1") != ""
    assert visits._connection("") == visits._connection("nonsense") == ""


@pytest.mark.parametrize("browser, touch, kind", [
    (IPAD, True, "iPad, Safari"), (IPAD, False, "Mac, Safari"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) AppleWebKit Version/18.0 Mobile Safari/604.1", True, "iPhone, Safari"),
    ("Mozilla/5.0 (Windows NT 10.0) Chrome/140.0 Safari/537.36 Edg/140.0", False, "Windows computer, Edge"), ("curl", False, "Unknown device")])
def test_what_kind_of_device(browser, touch, kind):
    assert visits.kind_of(browser, touch) == kind


def test_every_page_tells_which_it_is():
    client = app.test_client()
    for path, page in (("/", "question"), ("/stories", "stories"), ("/chat", "chat"), ("/admin", "admin")):
        assert f'data-page="{page}"' in client.get(path, base_url="https://gramma.test").get_data(as_text=True)
