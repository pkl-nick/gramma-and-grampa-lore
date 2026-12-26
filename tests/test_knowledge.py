"""What is remembered about a grandparent, and what the app makes of it."""

import pytest

from app.services import knowledge
from app.services.knowledge import (
    chapters_told, known_people, listening_hints, load, open_threads, remember, timeline, timeline_text,
)

from .support.notes import notes


def test_notes_are_filed_under_their_day(gpt, gramma, tell):
    tell("2026-12-01", "My brother hid a radio.")
    gpt.answers["record_story"] = notes(people=[{"name": "Pete", "who": "older brother"}], threads=[
        {"thread": "Why Pete stopped coming on Sundays", "their_words": "before Pete stopped coming around"}])
    remember(gramma, "2026-12-01", "The question", "My brother hid a radio.")
    memory = load("gramma")[0]["memory"]
    assert memory["title"] == "The radio" and memory["read"] == load("gramma")[0]["told"]
    assert open_threads(load("gramma"))[0]["id"] == "2026-12-01-1"
    assert known_people(load("gramma")) == [{"name": "Pete", "who": "older brother"}]


def test_the_reader_knows_the_people_and_open_threads_from_before(gpt, gramma, tell):
    gpt.answers["record_story"] = notes(people=[{"name": "Pete", "who": "older brother"}],
                                        threads=[{"thread": "What was in the trunk", "their_words": "the trunk"}])
    tell("2026-12-01", "One.")
    remember(gramma, "2026-12-01", "Q", "One.")
    tell("2026-12-02", "Two.")
    remember(gramma, "2026-12-02", "Q", "Two.")
    asked = gpt.asked_for("record_story")[1]
    assert "- Pete: older brother" in asked and "- [2026-12-01-1] What was in the trunk" in asked


def test_a_thread_closes_when_it_is_told_or_when_its_card_is_answered():
    def day(number, threads=(), answered=(), followed="", told="x"):
        return {"day": f"2026-12-0{number}", "told": told, "card": {"thread": followed}, "memory": notes(
            threads=[{"id": f"2026-12-0{number}-{n}", "thread": t, "their_words": ""}
                     for n, t in enumerate(threads, 1)], answered_threads=list(answered))}
    first = day(1, threads=["the trunk", "the train", "the ring"])
    assert [t["thread"] for t in open_threads([first])] == ["the trunk", "the train", "the ring"]
    second = day(2, answered=["2026-12-01-1"], followed="2026-12-01-2")
    assert [t["thread"] for t in open_threads([first, second])] == ["the ring"]
    skipped = {**day(2, followed="2026-12-01-2", told=""), "memory": None}
    assert len(open_threads([first, skipped])) == 3


def test_the_chapters_show_what_is_still_untold(gpt, gramma, tell):
    gpt.answers["record_story"] = notes(chapters=["Childhood", "Hard Times"])
    tell("2026-12-01", "One.")
    remember(gramma, "2026-12-01", "Q", "One.")
    lines = chapters_told(load("gramma"))
    assert "- Childhood (1 told, about 5 min: go closer into what they said)" in lines and "- Love (untold: keep it broad)" in lines


def moment(what, year=0, kind="event", when=""):
    return {"what": what, "kind": kind, "when": when, "year": year}


def day_with(*moments, day="2026-12-01"):
    return {"day": day, "told": "x", "memory": notes(moments=list(moments))}


def test_the_timeline_runs_in_the_order_it_was_lived_and_shows_the_gaps(gramma, clock):
    told = [day_with(moment("Left the farm", 1957, when="the fall I was nineteen"), moment("The ring was lost")),
            day_with(moment("Hid a radio", 1947), moment("Knew he was afraid", 1951, "thought"),
                     moment("Came over with one trunk", 1911), day="2026-12-02")]
    assert timeline_text({**gramma, "born": 1938}, told) == """1910s, before they were born:
- [event] Came over with one trunk (about 1911)
1930s, age 0 to 1: nothing yet
1940s, age 2 to 11:
- [event] Hid a radio (about 1947)
1950s, age 12 to 21:
- [thought] Knew he was afraid (about 1951)
- [event] Left the farm (about 1957, "the fall I was nineteen")
1960s, age 22 to 31: nothing yet
1970s, age 32 to 41: nothing yet
1980s, age 42 to 51: nothing yet
1990s, age 52 to 61: nothing yet
2000s, age 62 to 71: nothing yet
2010s, age 72 to 81: nothing yet
2020s, age 82 to 91: nothing yet
Year not known:
- [event] The ring was lost"""


def test_without_a_year_of_birth_no_gaps_are_guessed(gramma, clock):
    told = [day_with(moment("Left the farm", 1957), moment("Came over", 1911))]
    assert [part["years"] for part in timeline(gramma, told)] == ["1910s", "1950s"]
    assert timeline_text(gramma, []) == "Nothing yet."


def test_each_story_adds_to_the_timeline_the_next_one_is_read_with(gpt, gramma, tell):
    gpt.answers["record_story"] = notes(moments=[moment("Hid a radio", 1947), moment("Trusted nobody", 2, "belief"),
                                                 moment(" "), "a radio"])
    tell("2026-12-01", "One.")
    remember(gramma, "2026-12-01", "Q", "One.")
    assert load("gramma")[0]["memory"]["moments"] == [moment("Hid a radio", 1947), moment("Trusted nobody")]
    tell("2026-12-02", "Two.")
    remember(gramma, "2026-12-02", "Q", "Two.")
    first, second = gpt.asked_for("record_story")
    assert "<timeline>\nNothing yet." in first and "- [event] Hid a radio (about 1947)" in second


def test_reading_a_story_again_does_not_count_its_own_moments_as_known(gpt, gramma, tell):
    gpt.answers["record_story"] = notes(moments=[moment("Hid a radio", 1947)])
    tell("2026-12-01", "One.")
    for _ in range(2):
        remember(gramma, "2026-12-01", "Q", "One.")
    assert "Hid a radio" not in gpt.asked_for("record_story")[1]


def test_values_outside_the_lists_are_dropped(gpt, gramma, tell):
    tell("2026-12-01", "One.")
    gpt.answers["record_story"] = notes(chapters=["Childhood", "Adventures"], weight="medium",
                                        people=[{"name": ""}, "Pete"], threads=[{"thread": " "}], leave_alone=None)
    remember(gramma, "2026-12-01", "Q", "One.")
    memory = load("gramma")[0]["memory"]
    assert memory["chapters"] == ["Childhood"] and memory["weight"] == "tender"
    assert memory["people"] == memory["threads"] == memory["leave_alone"] == []


def test_notes_without_a_summary_are_not_kept(gpt, gramma, tell):
    tell("2026-12-01", "One.")
    gpt.answers["record_story"] = notes(summary=" ")
    with pytest.raises(ValueError):
        remember(gramma, "2026-12-01", "Q", "One.")
    assert load("gramma")[0]["memory"] is None


def test_the_transcription_listens_for_names_from_earlier_stories(gpt, gramma, tell):
    for number, name in enumerate(["Pete", "Ruthie", "Pete"], 1):
        gpt.answers["record_story"] = notes(people=[{"name": name, "who": ""}], places=["Saskatoon"])
        tell(f"2026-12-0{number}", name)
        remember(gramma, f"2026-12-0{number}", "Q", name)
    hints = listening_hints(gramma, "Who was in the room?")
    assert hints["spellings"][:3] == ["Pete", "Saskatoon", "Ruthie"] and hints["languages"] == ["en"]
    assert "Who was in the room?" in hints["prompt"]


def test_the_transcription_listens_for_names_in_the_family_notes(gramma):
    about = "Her brother Pete had the farm. They moved to Moose Jaw in 1951. She loved Aunt Ruthie's pie."
    assert listening_hints({**gramma, "about": about}, "Q")["spellings"] == ["Pete", "Moose Jaw", "Aunt Ruthie's"]


def test_an_empty_story_has_no_fingerprint():
    assert knowledge.fingerprint("") == "" and knowledge.fingerprint("a") != knowledge.fingerprint("b")
