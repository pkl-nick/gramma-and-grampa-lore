"""Words the microphone got wrong, put right after the story."""

from app.services import catch_up, days, knowledge, misheard

from .support.notes import cards, notes

DAY = "2026-12-01"


def fixes(*pairs):
    return {"correct_words": {"corrections": [{"heard": heard, "meant": meant} for heard, meant in pairs]},
            "record_story": notes(), "write_cards": cards("What was on the radio that night?")}


def test_a_name_is_put_right_before_the_story_is_read(gpt, gramma, tell):
    gpt.answers = fixes(("Sass Catoon", "Saskatoon"))
    tell(DAY, "We ain't never left Sass Catoon.", "a")
    catch_up.catch_up(gramma)
    [recording] = days.get_day("gramma", DAY)["recordings"]
    assert recording["text"] == "We ain't never left Saskatoon." and recording["heard"] == "We ain't never left Sass Catoon."
    assert "Grew up in Saskatoon." in gpt.asked_for("correct_words")[0]
    assert "left Saskatoon." in gpt.asked_for("record_story")[0]
    catch_up.catch_up(gramma)
    assert [name for name, _ in gpt.calls] == ["correct_words", "record_story", "write_cards"]


def test_only_what_is_new_is_looked_at_and_never_what_they_fixed(gpt, gramma, tell):
    gpt.answers = fixes(("winter", "summer"))
    tell(DAY, "It was winter.", "a")
    days.edit_story("gramma", DAY, "It was winter!", ["a"])
    assert not knowledge.load("gramma")[0]["unchecked"]
    tell(DAY, "A cold winter.", "b")
    catch_up.catch_up(gramma)
    assert days.story_of(days.get_day("gramma", DAY)) == "It was winter!\n\nA cold summer."
    assert len(gpt.asked_for("correct_words")) == 1


def test_it_can_swap_words_and_not_rewrite():
    text = "Pete, he Pete said. Peter left.\n\nThen Pete came."
    assert misheard.correct(text, [{"heard": "Pete", "meant": "Pat"}, {"heard": "not there", "meant": "x"}, {"heard": "left", "meant": ""},
                                   {"heard": "Then", "meant": "one two three four five six seven eight nine"}]) == (
        "Pat, he Pat said. Peter left.\n\nThen Pat came.", [{"heard": "Pete", "meant": "Pat"}])


def test_trouble_with_it_does_not_hold_up_the_notes(gpt, gramma, tell):
    class ContentFilter(Exception):
        status_code = 400
    gpt.answers = {**fixes(), "correct_words": ContentFilter()}
    tell(DAY, "It was the war.")
    catch_up.catch_up(gramma)
    [entry] = knowledge.load("gramma")
    assert entry["memory"] and entry["unchecked"]
