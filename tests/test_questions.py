"""Which question comes next."""

import pytest

from app.copilot.prompts import EVERGREEN_CARD, STARTER_CARDS
from app.services import days, knowledge, questions, storytellers

from .support.notes import card, cards, notes


def told(count, weight="light", **last):
    """A history of answered days."""
    history = [{"day": f"2026-11-{n:02}", "told": "x", "seconds": 60, "unfinished": False,
                "card": card(f"Question number {n * 7919}?", chapter="Work", door="place"),
                "memory": {**notes(), "read": "x"}} for n in range(1, count + 1)]
    if history:
        history[-1]["memory"]["weight"] = weight
        history[-1]["card"].update(last)
    return history


@pytest.mark.parametrize("starter", STARTER_CARDS + [EVERGREEN_CARD], ids=lambda c: c["question"][:30])
def test_every_hand_written_card_passes_the_same_checks_as_the_model(starter):
    assert questions._usable(starter, [])


def test_the_question_stays_the_same_all_day_and_changes_the_next(gramma, clock):
    first = days.today_for(gramma)
    clock("2026-12-01 21:00")
    assert days.today_for(gramma) == first
    clock("2026-12-02 07:00")
    second = days.today_for(gramma)
    assert second["card"]["question"] != first["card"]["question"]
    assert second["card"]["door"] != first["card"]["door"]


def test_there_is_always_a_question_even_when_every_card_is_used_up(gramma, clock):
    asked = []
    for day in range(1, 21):
        clock(f"2026-12-{day:02} 10:00")
        asked.append(days.today_for(gramma)["card"]["question"])
    # Nothing was told, so only the lightest starter cards are allowed, each once.
    light = [c["question"] for c in STARTER_CARDS if c["depth"] == "warm"]
    assert sorted(asked[:len(light)]) == sorted(light)
    assert set(asked[len(light):]) == {EVERGREEN_CARD["question"]}


def test_questions_go_deeper_only_as_trust_grows():
    assert [questions.depth_limit(told(n)) for n in (0, 3, 4, 11, 12)] == ["warm", "warm", "open", "open", "deep"]


def test_the_day_after_a_heavy_story_is_a_light_one():
    assert questions.depth_limit(told(20, weight="heavy")) == "warm"


def test_a_card_written_for_them_comes_before_the_starters_and_is_used_once(gramma, clock, deck):
    deck(card("What did the radio sound like at night?"), card("Who fixed the radio when it broke?", door="lesson"))
    assert days.today_for(gramma)["card"]["question"] == "What did the radio sound like at night?"
    assert questions.coming_up(gramma) == ["Who fixed the radio when it broke?"]


@pytest.mark.parametrize("change", [{"leave_alone": ["The accident"]}, {"about": "Grew up in Regina."}, {"born": 1938}])
def test_cards_written_before_the_family_changed_its_notes_are_not_asked(gramma, clock, deck, change):
    deck(card("What happened after the accident?"))
    changed = {**gramma, **change}
    assert questions.coming_up(changed) == [] and not questions.deck_is_current(changed, [])
    assert days.today_for(changed)["card"] in STARTER_CARDS


def test_the_family_can_pass_on_a_question_and_it_never_comes_back(gramma, clock, deck):
    deck(card("What did the radio sound like at night?"), card("Who taught you to drive?"),
         card("What did that radio sound like, at night?"))
    days.today_for(gramma)
    assert days.change_question(gramma)["card"]["question"] == "Who taught you to drive?"
    assert days.today_for(gramma)["card"]["question"] == "Who taught you to drive?"
    clock("2026-12-02 10:00")
    assert days.today_for(gramma)["card"] in STARTER_CARDS


def test_a_question_they_have_answered_stays(gramma, tell):
    question = tell("2026-12-01", "It was winter.")["card"]
    assert days.change_question(gramma)["card"] == question


def test_a_question_that_was_already_sent_stays(gramma, clock):
    question = days.today_for(gramma)["card"]
    days.mark("gramma", "2026-12-01", sent={"email": "2026-12-01T09:00:00-08:00"})
    assert days.change_question(gramma)["card"] == question


def test_no_third_day_in_a_row_on_the_same_chapter_or_kind():
    history = told(6, chapter="Childhood")
    history[-2]["card"]["chapter"] = "Childhood"
    more_of_the_same = card("What was under the floorboards?", door="sense")
    something_else = card("Who taught you to drive?", door="lesson", mode="new_leaf", chapter="Growing Up")
    assert questions.choose_card([more_of_the_same, something_else], history) == something_else
    assert questions.choose_card([more_of_the_same], history) == more_of_the_same   # better than nothing


def test_the_same_question_in_nearly_the_same_words_is_not_asked_again():
    history = told(1, question="What did the radio sound like at night?")
    assert questions.choose_card([card("What did that radio sound like, at night?")], history) == EVERGREEN_CARD


def test_cards_that_break_the_rules_are_dropped(gpt, gramma, tell, deck):
    tell("2026-12-01", "We had a radio.")
    gpt.answers["write_cards"] = cards(
        "Tell me " + "very " * 40 + "much.",
        "Who was there? And what did they say?",
        card("What was the war like?", chapter="The War"),
        card(""),
        card("What happened the night the radio broke?", mode="deeper"),      # there are no notes on a story yet
        card("Take me back to the night the radio broke.", mode="new_leaf"))
    questions.draft_deck(gramma, knowledge.load("gramma"), lambda day: "")
    assert [c["question"] for c in deck()] == ["Take me back to the night the radio broke."]


def test_a_deck_with_nothing_usable_does_not_replace_the_one_we_have(gpt, gramma, clock, deck):
    deck(card("Keep me."))
    gpt.answers["write_cards"] = cards("")
    with pytest.raises(ValueError):
        questions.draft_deck(gramma, [], lambda day: "")
    assert questions.coming_up(gramma) == ["Keep me."]


def test_the_writer_gets_recent_stories_in_full_and_chosen_older_ones(gpt, gramma):
    history = told(12)
    gpt.answers["select_stories"] = {"days": ["2026-11-02", "2026-11-04", "2026-11-01", "2026-11-03", "2026-11-07"]}
    gpt.answers["write_cards"] = cards("Take me back to the night the radio broke.")
    questions.draft_deck(gramma, history, lambda day: f"FULL STORY OF {day}")
    assert "2026-11-10" not in gpt.asked_for("select_stories")[0].split("<open_threads>")[0]
    brief = gpt.asked_for("write_cards")[0]
    in_full = [n for n in range(1, 13) if f"FULL STORY OF 2026-11-{n:02}" in brief]
    assert in_full == [1, 2, 3, 4, 7, 10, 11, 12]


def test_the_writer_sees_the_timeline_and_its_gaps(gpt, gramma):
    storytellers.save({**gramma, "born": 1938})
    history = told(1)
    history[0]["memory"]["moments"] = [{"what": "Left the farm", "kind": "event", "when": "", "year": 1957}]
    history[0]["passed"] = ["Who was your favorite?"]
    gpt.answers["write_cards"] = cards("Take me back to the night the radio broke.")
    questions.draft_deck(storytellers.get("gramma"), history, lambda day: "")
    brief = gpt.asked_for("write_cards")[0]
    assert "Born: 1938" in brief and "- [event] Left the farm (about 1957)\n1960s, age 22 to 31: nothing yet" in brief
    assert "Who was your favorite? (the family passed on this one)" in brief


def test_the_writer_is_told_what_to_leave_alone_and_how_deep_to_go(gpt, gramma):
    history = told(5)
    history[2]["memory"]["leave_alone"] = ["The fire"]
    gpt.answers["write_cards"] = cards("Take me back to the night the radio broke.")
    questions.draft_deck({**gramma, "leave_alone": ["Uncle Ray"]}, history, lambda day: "")
    brief = gpt.asked_for("write_cards")[0]
    assert "- Uncle Ray\n- The fire" in brief and "Deepest a card may go: open" in brief
    assert "Grew up in Saskatoon." in brief
    # Everything personal stays out of the system prompt, or it could not be cached.
    assert "Saskatoon" not in gpt.calls[0][1]["input"][0]["content"]


def test_broad_first_and_closer_once_they_have_told_something(gpt, gramma, deck):
    gpt.answers["write_cards"] = cards(card("Tell me about the farm.", mode="new_leaf"), card("Who left the gate open?", mode="deeper"))

    def modes_offered():
        return gpt.calls[-1][1]["tools"][0]["parameters"]["properties"]["cards"]["items"]["properties"]["mode"]["enum"]
    questions.draft_deck(gramma, [], lambda day: "")
    assert modes_offered() == ["new_leaf"] and questions.coming_up(gramma) == ["Tell me about the farm."]
    questions.draft_deck(gramma, told(1), lambda day: "We had a farm.")
    assert "deeper" in modes_offered() and len(questions.coming_up(gramma)) == 2
