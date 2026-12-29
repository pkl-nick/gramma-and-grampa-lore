"""The pages, as the server sends them. How they behave is checked in a browser."""

import re

import pytest

from app import app
from app.copilot.config import COPILOT_CONFIG
from app.copilot.prompts import CHAPTERS
from app.services import days, knowledge, storytellers

from .support.notes import notes


@pytest.fixture
def client(no_catch_up):
    return app.test_client()


def read(client, address, status=200):
    response = client.get(address)
    assert response.status_code == status
    return response.get_data(as_text=True).replace("&#39;", "'")


def test_today_shows_the_question_and_the_button(client, gramma, clock, no_catch_up):
    page = read(client, "/gramma")
    assert days.today_for(gramma)["card"]["question"] in page
    assert 'data-state="ready"' in page and "Tap here and start talking" in page and "Good morning, Gramma!" in page
    assert no_catch_up == ["gramma"]


@pytest.mark.parametrize("moment, hello", [
    ("2026-12-01 04:00", "Good morning, Gramma"), ("2026-12-02 11:59", "Good morning, Gramma"),
    ("2026-12-01 12:00", "Hello, Gramma!\nHow's your afternoon?"), ("2026-12-03 17:59", "Good afternoon, Gramma"),
    ("2026-12-03 18:00", "Good evening, Gramma"), ("2026-12-02 02:00", "Good evening, Gramma")])
def test_the_page_opens_with_a_hello_for_the_time_of_day(client, gramma, clock, moment, hello):
    clock(moment)
    assert f'<p id="hello">{hello}' in read(client, "/gramma")


def test_the_hello_is_not_the_same_every_day(gramma, clock):
    hellos = set()
    for day in range(1, 8):
        clock(f"2026-12-{day:02} 09:00")
        hellos.add(storytellers.hello(gramma))
    assert len(hellos) == 3


def test_an_email_opened_late_leads_to_the_question_that_was_in_it(client, tell, gramma, clock):
    clock("2026-12-01 10:00")
    asked = days.today_for(gramma)["card"]["question"]
    clock("2026-12-02 10:00")
    page = read(client, "/gramma/2026-12-01")
    assert asked in page and 'data-day="2026-12-01"' in page
    tell("2026-12-01", "It was winter.")
    clock("2026-12-02 11:00")
    page = read(client, "/gramma/2026-12-01")
    assert asked not in page and 'data-day="2026-12-02"' in page and 'data-state="ready"' in page


@pytest.mark.parametrize("day", ["2026-01-01", "soon", "..", "storybook"])
def test_any_other_day_leads_to_todays_question(client, gramma, clock, day):
    assert 'data-day="2026-12-01"' in read(client, f"/gramma/{day}")


def test_the_address_works_with_a_capital_letter(client, gramma, clock):
    assert 'data-listen="/gramma/listen"' in read(client, "/Gramma")


def test_a_story_told_earlier_today_is_there_again(client, tell):
    tell("2026-12-01", "It was winter.\n\nThe snow was high.")
    page = read(client, "/gramma")
    assert 'data-state="saved"' in page and "<p>It was winter.</p><p>The snow was high.</p>" in page


def test_my_stories_lists_told_days_newest_first(client, tell, clock, gramma):
    tell("2026-11-30", "First.")
    clock("2026-12-01 10:00")
    days.today_for(gramma)                    # not answered: not in the list
    tell("2026-12-02", "Second.")
    knowledge.update_day("gramma", "2026-12-02", memory={**notes("The blue bicycle"), "read": "x"})
    page = read(client, "/gramma/stories")
    order = [page.index(text) for text in ("December 2026", "The blue bicycle", "Wednesday, December 2",
                                           "November 2026", "Monday, November 30")]
    assert order == sorted(order) and "December 1<" not in page


def test_a_day_shows_its_question_summary_and_words(client, tell):
    tell("2026-12-01", "It was winter.\n\nThe snow was high.")
    assert "will be here in a few minutes" in read(client, "/gramma/stories/2026-12-01")
    knowledge.update_day("gramma", "2026-12-01", memory={**notes("The snow"), "read": "x"})
    page = read(client, "/gramma/stories/2026-12-01")
    assert knowledge.load("gramma")[0]["card"]["question"] in page
    assert "You told about the snow." in page and "<p>The snow was high.</p>" in page
    assert "Back to your question" in page and "My Storybook" in page


def test_an_old_story_without_a_summary_does_not_promise_one(client, tell, clock):
    tell("2026-12-01", "It was winter.")
    clock("2026-12-05 10:00")
    page = read(client, "/gramma/stories/2026-12-01")
    assert "In short" not in page and "It was winter." in page


def test_no_stories_yet(client, gramma):
    page = read(client, "/gramma/stories")
    assert "Gramma's Storybook</h1>" in page and "Every story you tell will be kept here!" in page


def test_a_new_app_starts_out_with_gramma_and_grandpa(client, clock):
    page = read(client, "/")
    assert 'href="/gramma"' in page and 'href="/grandpa"' in page
    assert "Hello, Gramma and Grandpa!" in page and "Good morning, Grandpa!" in read(client, "/grandpa")


def test_at_an_address_of_their_own_there_is_nothing_to_choose(client, clock, monkeypatch):
    monkeypatch.setitem(COPILOT_CONFIG, "addresses", {"gramma": "gramma.test", "grandpa": "grandpa.test"})
    for host, name in (("gramma.test", "Gramma"), ("Grandpa.test", "Grandpa")):
        for address in ("/", "/a-wrong-turn"):
            page = client.get(address, base_url=f"https://{host}").get_data(as_text=True)
            assert f"Good morning, {name}!" in page and 'data-listen="/listen"' in page
    assert "Tap your name." in client.get("/", base_url="https://stories.test").get_data(as_text=True)


SITES = {"gramma": "gramma.test", "grandpa": "grandpa.test"}


@pytest.fixture
def on_her_site(client, tell, monkeypatch):
    """Gets a page from Gramma's own site, with one story on it."""
    monkeypatch.setitem(COPILOT_CONFIG, "addresses", SITES)
    tell("2026-12-01", "It was winter.")
    knowledge.update_day("gramma", "2026-12-01", memory={**notes("The snow", moments=[
        {"what": "It snowed", "kind": "event", "when": "", "year": 1950}]), "read": "x"})
    return lambda path, **how: client.open(path, base_url="https://gramma.test", **how)


def test_on_their_own_site_no_address_has_a_name_in_it(on_her_site):
    for path in ("/", "/2026-12-01", "/stories", "/stories/2026-12-01", "/chat", "/admin", "/admin/timeline"):
        response = on_her_site(path)
        page = response.get_data(as_text=True)
        assert response.status_code == 200
        seen = re.findall(r'(?:href|data-undo|data-put-back|data-words)="([^"]*)"', page)
        assert seen and not [address for address in seen if re.search("(?<!/)/(gramma|grandpa)", address)], path
    assert 'href="https://grandpa.test/stories"' in on_her_site("/admin").get_data(as_text=True)
    assert 'data-listen="/listen"' in on_her_site("/").get_data(as_text=True)
    assert "It was winter." in on_her_site("/stories/2026-12-01").get_data(as_text=True)


def test_everything_can_be_changed_at_a_plain_address(on_her_site):
    fixed = on_her_site("/2026-12-01/words", method="POST", json={"text": "It was summer.", "parts": ["r-14"]})
    assert fixed.get_json()["story"] == "It was summer."
    assert on_her_site("/2026-12-01/undo", method="POST").get_json()["story"] == "It was winter."
    assert on_her_site("/admin/grandpa/coming-up").status_code == 200


def test_they_live_in_mountain_time_whatever_was_saved_before(monkeypatch):
    from app.shared_utils.blob_factory import write_json
    from app.copilot.config import storytellers_path
    monkeypatch.setitem(COPILOT_CONFIG, "timezone", "America/Denver")
    write_json(storytellers_path(), {"gramma": {"name": "Gramma", "timezone": "America/Los_Angeles"}})
    assert storytellers.now_for(storytellers.get("gramma")).tzinfo.key == "America/Denver"


def test_saving_one_of_them_keeps_the_other(client):
    storytellers.save({**storytellers.get("gramma"), "email": "gramma@home.test"})
    assert [person["id"] for person in storytellers.everyone()] == ["gramma", "grandpa"]
    assert storytellers.get("gramma")["email"] == "gramma@home.test"


@pytest.mark.parametrize("address", ["/nobody", "/nobody/2026-12-01", "/gramma/stories/2026-01-01", "/gramma/stories/soon"])
def test_a_wrong_address_offers_the_names(client, gramma, address):
    assert "Tap your name." in read(client, address, status=404)


def test_words_that_look_like_code_are_just_words(client, tell):
    tell("2026-12-01", "I said <b>no</b> & left.")
    assert "I said &lt;b&gt;no&lt;/b&gt; &amp; left." in client.get("/gramma").get_data(as_text=True)


def test_every_chapter_has_a_card_color():
    colors = app.jinja_env.get_template("colors.html").module.CARD_COLORS
    assert set(colors) == set(CHAPTERS)
    assert all(re.fullmatch("#[0-9a-f]{6}", color) for color in colors.values())


def test_large_text_on_an_iphone_is_handled_before_the_page_shows(no_catch_up, gramma, clock):
    page = app.test_client().get("/gramma").get_data(as_text=True)
    head = page[:page.index("</head>")]
    assert head.index("css/app.css") < head.index("getComputedStyle(page).fontSize")      # the size comes from there
