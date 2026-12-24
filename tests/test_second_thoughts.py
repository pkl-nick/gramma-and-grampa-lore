"""Undo, and fixing the words by hand. Whatever they do, nothing they said is thrown away."""

import pytest

from app import app
from app.services import catch_up, days, knowledge

from .support.notes import cards, notes

DAY = "2026-12-01"


@pytest.fixture
def client(no_catch_up):
    return app.test_client()


def send(client, what, **change):
    response = client.post(f"/gramma/{DAY}/{what}", json=change)
    assert response.status_code == 200
    return response.get_json()


def fix(client, text, *parts):
    return send(client, "words", text=text, parts=list(parts))


def test_undo_takes_out_only_the_last_part_and_it_can_be_put_back(client, tell, no_catch_up):
    tell(DAY, "It was winter.", "one")
    tell(DAY, "No, that is wrong.", "two", wav=b"sound")
    assert send(client, "undo") == {"story": "It was winter.", "parts": ["one"], "undo": "recording", "unfinished": False}
    assert no_catch_up == ["gramma"]
    [[_kind, taken_out]] = days.get_day("gramma", DAY)["undone"]
    assert taken_out["text"] == "No, that is wrong." and days.read_audio(taken_out) == b"sound"
    assert send(client, "put-back")["story"] == "It was winter.\n\nNo, that is wrong."


def test_undoing_everything_leaves_an_unanswered_question(client, tell, gramma):
    tell(DAY, "Never mind.", "one")
    knowledge.update_day("gramma", DAY, memory={**notes(), "read": "x"})
    assert send(client, "undo") == {"story": "", "parts": [], "undo": "", "unfinished": False}
    assert send(client, "undo")["story"] == ""      # once too often does no harm
    assert days.told_stories("gramma") == [] and knowledge.remembered(knowledge.load("gramma")) == []
    assert days.can_change_question(days.today_for(gramma))
    assert 'data-state="ready"' in client.get("/gramma").get_data(as_text=True)


def test_a_name_can_be_put_right(client, tell):
    tell(DAY, "My brother Peat had a radio.", "one")
    assert fix(client, "My brother Pete had a radio.", "one")["undo"] == "edit"
    page = client.get(f"/gramma/stories/{DAY}").get_data(as_text=True)
    assert "Pete" in page and "Peat" not in page
    assert days.get_day("gramma", DAY)["recordings"][0]["text"] == "My brother Peat had a radio."
    assert send(client, "undo")["story"] == "My brother Peat had a radio."
    assert send(client, "put-back")["story"] == "My brother Pete had a radio."


def test_talking_goes_on_after_a_change_and_undo_goes_back_step_by_step(client, tell):
    tell(DAY, "One.", "one")
    fix(client, "ONE.", "one")
    tell(DAY, "Two.", "two")
    assert send(client, "undo")["story"] == "ONE."
    assert send(client, "undo")["story"] == "One."
    assert send(client, "undo")["story"] == ""
    assert [send(client, "put-back")["story"] for _ in range(3)] == ["One.", "ONE.", "ONE.\n\nTwo."]


def test_what_was_said_while_they_were_fixing_is_kept(client, tell):
    tell(DAY, "One.", "one")
    tell(DAY, "Said on the other tablet.", "two")
    assert fix(client, "ONE.", "one")["story"] == "ONE.\n\nSaid on the other tablet."
    assert fix(client, "ONE and two.", "one", "two")["story"] == "ONE and two."


def test_a_story_can_be_typed(client, gramma, clock):
    assert 'data-state="ready"' in client.get("/gramma").get_data(as_text=True)
    assert fix(client, "  It was winter. \r\n\r\n\r\n\r\nThe snow was high.\n")["story"] == "It was winter.\n\nThe snow was high."
    assert 'data-state="saved"' in client.get("/gramma").get_data(as_text=True)
    assert len(days.told_stories("gramma")) == 1 and not days.can_change_question(days.today_for(gramma))


def test_saving_without_a_change_changes_nothing(client, tell):
    tell(DAY, "It was winter.", "one")
    assert fix(client, "It was winter.", "one")["undo"] == "recording"


def test_the_notes_are_taken_again_from_the_words_they_fixed(client, gpt, gramma, tell):
    gpt.answers = {"record_story": notes(), "write_cards": cards("What was on the radio that night?")}
    tell(DAY, "My brother Peat had a radio.", "one")
    catch_up.catch_up(gramma)
    fix(client, "My brother Pete had a radio.", "one")
    catch_up.catch_up(gramma)
    assert "brother Pete" in gpt.asked_for("record_story")[1]


def test_words_completed_later_do_not_bring_back_what_they_took_out(client, tell):
    tell(DAY, "One and", "one", complete=False)
    send(client, "undo")
    days.save_recording("gramma", DAY, {"id": "one", "started": "", "seconds": 1.0, "text": "One and two.", "complete": True})
    assert days.story_of(days.get_day("gramma", DAY)) == ""


@pytest.mark.parametrize("address, sent, status", [
    (f"/gramma/{DAY}/words", {"text": 1, "parts": []}, 400), (f"/gramma/{DAY}/words", {"text": "x"}, 400),
    (f"/gramma/{DAY}/words", ["x"], 400), ("/gramma/2026-01-01/undo", {}, 404), ("/gramma/soon/words", {"text": "x", "parts": []}, 404),
    (f"/nobody/{DAY}/undo", {}, 404)])
def test_what_makes_no_sense_is_refused(client, tell, address, sent, status):
    tell(DAY, "It was winter.")
    assert client.post(address, json=sent).status_code == status


# ── deleting a story to tell it again ───────────────────────────────────────
def test_a_story_from_any_day_can_be_told_again(client, tell, clock):
    tell(DAY, "One.", "one")
    fix(client, "ONE.", "one")
    tell(DAY, "Two.", "two")
    knowledge.update_day("gramma", DAY, memory={**notes("The old title"), "read": "x"})
    clock("2026-12-09 10:00")
    story_page = client.get(f"/gramma/stories/{DAY}").get_data(as_text=True)
    assert "Delete and tell it again" in story_page and f'data-question="/gramma/{DAY}"' in story_page
    assert send(client, "start-over")["story"] == "" and days.told_stories("gramma") == []
    question = days.get_day("gramma", DAY)["card"]["question"].replace("'", "&#39;")
    storybook = client.get("/gramma/stories").get_data(as_text=True)
    assert "Ready for you to tell it again" in storybook and question in storybook and f'href="/gramma/{DAY}"' in storybook
    page = client.get(f"/gramma/{DAY}").get_data(as_text=True)
    assert f'data-day="{DAY}"' in page and 'data-state="ready"' in page and '"put_back": true' in page
    days.save_recording("gramma", DAY, {"id": "new", "started": "2026-12-09", "seconds": 1.0, "text": "Better.", "complete": True}, wav=b"")
    assert [d["day"] for d in days.told_stories("gramma")] == [DAY] and days.to_tell_again("gramma") == []
    assert "The old title" not in client.get("/gramma/stories").get_data(as_text=True)


def test_a_deleted_story_comes_back_whole(client, tell):
    tell(DAY, "One.", "one", wav=b"sound")
    fix(client, "ONE.", "one")
    tell(DAY, "Two.", "two")
    send(client, "start-over")
    send(client, "start-over")      # a second tap does no harm
    days.save_recording("gramma", DAY, {"id": "one", "started": "", "seconds": 1.0, "text": "late", "complete": True})
    assert send(client, "put-back")["story"] == "ONE.\n\nTwo."
    assert send(client, "undo")["story"] == "ONE."
