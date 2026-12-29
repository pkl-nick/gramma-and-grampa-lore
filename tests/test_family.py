"""The admin page: its address, notes, photos, the daily email and the timeline."""

import re
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import app
from app.copilot.config import COPILOT_CONFIG
from app.services import daily_question, days, knowledge, photos, storytellers

from .support.notes import card, notes

ADMIN = "/admin"
JPEG = b"\xff\xd8%s\xff\xd9"
FORM = {"born": "1938", "about": "Grew up in Toronto.", "leave_alone": "The accident\n\n  Uncle Ray \n",
        "email": " gramma@home.test ", "send_at": "08:30", "days_each": "2"}


@pytest.fixture
def client(no_catch_up, clock):
    return app.test_client()


def read(client, address):
    response = client.get(address)
    assert response.status_code == 200
    return response.get_data(as_text=True).replace("&#39;", "'")


def add(client, name="photo", shape=1.5):
    return client.post(f"{ADMIN}/photos?shape={shape}", data=JPEG % name.encode()).get_json()


# ── the address ─────────────────────────────────────────────────────────────
def test_the_admin_page_is_simply_there(client):
    assert "<h1>Admin</h1>" in read(client, "/admin") and "<h1>Admin</h1>" in read(client, "/admin/")


def test_nothing_the_grandparents_see_leads_to_it(client, tell):
    tell("2026-12-01", "It was winter.")
    email = daily_question.compose_email(storytellers.get("gramma"), days.get_day("gramma", "2026-12-01"))
    theirs = [read(client, page) for page in ("/", "/gramma", "/gramma/stories", "/gramma/stories/2026-12-01", "/chat")]
    assert all("/admin" not in shown for shown in [*theirs, *(part.get_content() for part in email.iter_parts())])


# ── what you know ───────────────────────────────────────────────────────────
def test_what_you_save_is_there_next_time_and_brings_new_questions(client, gpt, no_catch_up):
    answer = client.post(f"{ADMIN}/gramma", data=FORM).get_json()
    assert (answer["message"], answer["writing"]) == ("Saved.", True) and no_catch_up == ["gramma"]
    saved = storytellers.get("gramma")
    assert (saved["born"], saved["leave_alone"], saved["email"]) == (1938, ["The accident", "Uncle Ray"], "gramma@home.test")
    page = read(client, ADMIN)
    assert 'value="1938"' in page and "The accident\nUncle Ray</textarea>" in page
    assert 'value="08:30"' in page and "(Mountain Time)" in page and '<select name' not in page and "/chat" not in page


def test_a_change_that_is_not_about_them_writes_no_new_questions(client, gpt, no_catch_up):
    client.post(f"{ADMIN}/gramma", data=FORM)
    no_catch_up.clear()
    assert client.post(f"{ADMIN}/gramma", data={**FORM, "send_at": "10:00"}).get_json()["writing"] is False
    assert not no_catch_up and storytellers.get("gramma")["send_at"] == "10:00"


def test_a_number_saved_earlier_survives_while_texting_is_off(client):
    storytellers.save({**storytellers.get("gramma"), "phone": "+15550002"})
    client.post(f"{ADMIN}/gramma", data=FORM)
    assert storytellers.get("gramma")["phone"] == "+15550002" and 'name="phone"' not in read(client, ADMIN)


# ── questions ───────────────────────────────────────────────────────────────
def test_you_see_todays_question_and_what_is_coming_up(client, gramma, deck):
    deck(card("Whose coat was that?"), card("Who taught you to drive?"))
    page = read(client, ADMIN)
    assert "<blockquote>Whose coat was that?</blockquote>" in page and "<li>Who taught you to drive?</li>" in page
    assert client.get(f"{ADMIN}/gramma/coming-up").get_json() == {"questions": ["Who taught you to drive?"]}


def test_you_can_pick_a_different_question(client, gramma, deck):
    deck(card("Whose coat was that?"), card("Who taught you to drive?"))
    read(client, ADMIN)
    answer = client.post(f"{ADMIN}/gramma/another").get_json()
    assert answer["question"] == "Who taught you to drive?" and answer["can_change"] and answer["questions"] == []
    assert "Who taught you to drive?" in read(client, "/gramma")


def test_an_answered_question_cannot_be_swapped(client, tell):
    tell("2026-12-01", "It was winter.")
    page = read(client, ADMIN)
    assert re.search(r'data-another="/admin/gramma/another" hidden>Pick a different one', page)
    assert "Gramma has already answered this one, so it stays until the next one." in page
    assert "Grandpa has already" not in page and re.search(r'data-another="/admin/grandpa/another">Pick', page)


def test_an_emailed_question_says_why_it_stays(client, gramma):
    days.today_for(gramma)
    days.mark("gramma", "2026-12-01", sent={"email": "2026-12-01T09:00:30-08:00"})
    assert "already been emailed to Gramma" in read(client, ADMIN)


# ── the daily email ─────────────────────────────────────────────────────────
@pytest.fixture
def sent(monkeypatch):
    monkeypatch.setitem(COPILOT_CONFIG, "gmail_address", "nick@gmail.test")
    monkeypatch.setitem(COPILOT_CONFIG, "gmail_app_password", "abcdefgh")
    monkeypatch.setattr(daily_question, "_by_hand", {})
    addresses = []
    monkeypatch.setattr(daily_question, "send_email", lambda person, record: addresses.append(person["email"]))
    return addresses


def send_now(client, address):
    return client.post(f"{ADMIN}/gramma/send-now", data={"email": address}).get_json()["message"]


def test_a_test_email_goes_where_you_say_and_does_not_count(client, sent):
    assert "Send the email now" in read(client, ADMIN)
    assert send_now(client, " nick@home.test ") == "Sent to nick@home.test, as a test: it is not the address saved for Gramma."
    assert sent == ["nick@home.test"] and "sent" not in days.get_day("gramma", "2026-12-01")
    assert storytellers.get("gramma")["email"] == ""


@pytest.mark.parametrize("address", ["", "nick", "a@b.test, c@d.test", "a@b.test\nBcc: c@d.test"])
def test_only_one_real_address_at_a_time(client, sent, address):
    assert "Fill in an email address" in send_now(client, address) and not sent


def test_to_their_own_address_it_is_the_real_one(client, sent, clock, monkeypatch):
    storytellers.save({**storytellers.get("gramma"), "email": "Gramma@home.test"})
    answer = client.post(f"{ADMIN}/gramma/send-now", data={"email": "gramma@home.test"}).get_json()
    assert answer["message"] == "Sent to gramma@home.test." and not answer["can_change"]
    assert "Wednesday, December 2" in answer["next"] and "email" in days.get_day("gramma", "2026-12-01")["sent"]
    monkeypatch.setitem(storytellers.DEFAULTS, "send_at", "10:00")
    daily_question.send_due()
    assert sent == ["gramma@home.test"]                 # not a second time today
    first = days.get_day("gramma", "2026-12-01")["card"]["question"]
    clock("2026-12-02 10:00")
    daily_question.send_due()
    assert days.get_day("gramma", "2026-12-02")["card"]["question"] != first


def test_there_is_an_end_to_the_emails_by_hand(client, sent, monkeypatch):
    monkeypatch.setattr(daily_question, "BY_HAND_A_DAY", 2)
    messages = [send_now(client, "nick@home.test") for _ in range(3)]
    assert len(sent) == 2 and "It did not go out" in messages[2]


def test_a_refused_password_is_explained(client, sent, monkeypatch):
    def refuse(person, record):
        raise OSError("Username and Password not accepted")
    monkeypatch.setattr(daily_question, "send_email", refuse)
    assert "Username and Password not accepted" in send_now(client, "nick@home.test")


# ── helping them tell a story again ─────────────────────────────────────────
def test_you_can_delete_a_story_for_them(client, tell, clock):
    tell("2026-12-01", "It was winter.")
    assert "Delete and tell it again" in read(client, ADMIN)
    change = lambda what: client.post(f"{ADMIN}/gramma/stories/2026-12-01/{what}")
    answer = change("start-over").get_json()
    assert "waiting on the main page" in answer["message"] and answer["can_change"] and answer["why_not"] == ""
    assert change("put-back").get_json()["message"] == "It's back."
    clock("2026-12-05 10:00")
    assert "at the top of My Storybook" in change("start-over").get_json()["message"]
    tell("2026-12-01", "It was a cold winter.", "new")
    assert "already told it again" in change("put-back").get_json()["message"]
    assert days.story_of(days.get_day("gramma", "2026-12-01")) == "It was a cold winter."
    assert change("eat").status_code == 404
    assert client.post(f"{ADMIN}/gramma/stories/2020-01-01/start-over").status_code == 404


# ── photos ──────────────────────────────────────────────────────────────────
def test_a_photo_is_on_every_page_of_theirs_until_you_remove_it(client, tell):
    tell("2026-12-01", "It was winter.")
    pages = ["/", "/gramma", "/gramma/stories", "/gramma/stories/2026-12-01", "/grandpa"]
    assert not any("collage" in read(client, page) for page in pages)
    photo = add(client, "beach")
    assert client.get(photo["src"]).data == JPEG % b"beach" and "immutable" in client.get(photo["src"]).headers["Cache-Control"]
    assert all('class="collage"' in read(client, page) and photo["src"] in read(client, page) for page in pages)
    assert "flex: 1.5 0 calc(1.5 * var(--row))" in read(client, "/gramma")
    client.post(f"{ADMIN}/photos/{photo['id']}/remove")
    assert client.get(photo["src"]).status_code == 404 and "collage" not in read(client, "/gramma")


def test_a_photo_that_is_already_there_is_not_added_twice(client):
    first, again = add(client, "beach"), add(client, "beach")
    assert (first.pop("new"), again.pop("new")) == (True, False) and first == again
    assert add(client, "lake")["new"] and len(photos.everything()) == 2


def test_many_photos_at_once_all_arrive(client):
    with ThreadPoolExecutor(8) as phones:
        ids = {photo["id"] for photo in phones.map(lambda n: add(app.test_client(), f"photo {n % 50}"), range(100))}
    assert ids == {photo["id"] for photo in photos.everything()} and len(photos.everything()) == len(ids) == 50


@pytest.mark.parametrize("sent", [b"", b"<html>", (JPEG % b"beach")[:-1]])
def test_half_a_photo_is_refused(client, sent):
    assert client.post(f"{ADMIN}/photos?shape=1.5", data=sent).status_code == 400 and not photos.everything()


def test_an_upload_that_is_cut_off_is_refused(client):
    whole = JPEG % b"beach"
    response = client.post(f"{ADMIN}/photos?shape=1.5", data=whole,
                           environ_overrides={"CONTENT_LENGTH": str(len(whole) + 1)})
    assert response.status_code == 400 and not photos.everything()


def _album(**many) -> list:
    return [{"id": f"{added} {n}", "shape": 1.5, "added": added.replace("_", "-").strip("-")}
            for added, count in many.items() for n in range(count)]


def test_what_was_added_last_week_comes_first_and_the_order_changes_every_day(monkeypatch):
    monkeypatch.setattr(photos, "everything", lambda: _album(_2026_12_01=5, _2026_11_20=20))
    top_rows = [[photo["id"] for photo in photos.for_day(f"2026-12-{day:02}")[0]] for day in range(1, 8)]
    assert all({photo[:11] for photo in row[:5]} == {"_2026_12_01"} and len(set(row)) == 25 for row in top_rows)
    assert len({row[0] for row in top_rows}) > 1 and len({row[5] for row in top_rows}) > 1
    assert top_rows[0] == [photo["id"] for photo in photos.for_day("2026-12-01")[0]]
    assert {photo["added"] for photo in photos.for_day("2026-12-20")[0][:5]} == {"2026-12-01", "2026-11-20"}


@pytest.mark.parametrize("many", [5, 7, 15, 16, 30, 100])
def test_every_row_goes_round_without_the_same_photo_twice_in_a_row(monkeypatch, many):
    monkeypatch.setattr(photos, "everything", lambda: _album(_2026_12_01=many))
    rows = photos.for_day("2026-12-01")
    assert len(rows) == photos.ROWS and all(photos.IN_A_ROW <= len(row) <= photos.IN_A_DAY for row in rows)
    assert all(row[n] != row[n - 1] for row in rows for n in range(len(row)))
    assert len({row[0]["id"] for row in rows}) == photos.ROWS
    assert len({photo["id"] for photo in rows[0]}) == min(many, photos.IN_A_DAY)


def test_a_few_photos_are_not_repeated(client):
    for n in range(3):
        add(client, f"photo {n}")
    assert [len(row) for row in photos.for_day("2026-12-01")] == [3]


def test_a_panorama_is_cut_to_fit_on_a_phone(client):
    add(client, "the coast", shape=4)
    assert "flex: 1.9 0 calc(1.9 * var(--row))" in read(client, "/gramma")


# ── the timeline ────────────────────────────────────────────────────────────
def test_the_timeline_shows_what_is_told_and_what_is_missing(client, tell):
    storytellers.save({**storytellers.get("gramma"), "born": 1938})
    tell("2026-12-01", "It was winter.")
    knowledge.update_day("gramma", "2026-12-01", memory={"read": "x", **notes(moments=[
        {"what": "Left the farm", "kind": "event", "when": "the fall I was nineteen", "year": 1957},
        {"what": "Never trusted a bank again", "kind": "lesson", "when": "", "year": 1961}])})
    page = re.sub(r"\s+", " ", read(client, f"{ADMIN}/gramma/timeline"))
    assert 'href="/gramma/stories/2026-12-01">Left the farm</a> <small>the fall I was nineteen</small>' in page
    assert "Never trusted a bank again</a> <small>1961</small> <b>Lesson</b>" in page
    assert re.search(r"1940s, age 2 to 11</h2> <p class=\"gap\">Nothing yet</p>", page)
    assert "Add the year they were born" not in page
    assert "Add the year they were born" in read(client, f"{ADMIN}/grandpa/timeline")
