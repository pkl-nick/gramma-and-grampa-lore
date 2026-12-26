"""
The question engine: one deck of cards per grandparent, rewritten after every story.

HOW TOMORROW'S QUESTION IS MADE
===============================
1. Select. gpt-6-luna reads the list of stories and picks which to reread in full. The
   most recent ones are always included, because that is where the thread is warmest.
2. Draft. gpt-6.2-sol reads those stories, the open threads and the timeline of their life
   so far, and writes a handful of cards that go after what is missing from it.
   Broad first: a chapter nobody has heard about gets an open question, and only what
   they told themselves is asked about more closely.
3. Draw. On the day, `choose_card` takes the first card that keeps the rhythm.

The model judges which questions are good; the code keeps the pace. Left alone, a model
follows the most interesting thread for a week, and a grandparent gets tired of it.

The cards that are not drawn stay in the deck. That is what lets a new day always have
a question at once, even after days with no story or with Azure OpenAI out of reach.
"""

import re
from difflib import SequenceMatcher

from ..copilot.config import deck_path
from ..copilot.prompts import (
    CHAPTERS, DEPTHS, DOORS, EVERGREEN_CARD, MAX_QUESTION_WORDS, MODES, STARTER_CARDS,
    build_card_schema, build_question_system_prompt, build_question_user_message,
    build_story_selection_prompt, build_story_selection_schema,
)
from ..shared_utils.azure_clients import get_gpt_client
from ..shared_utils.blob_factory import read_json, write_json
from ..shared_utils.reasoning_model_wrapper import question_drafting_call, story_selection_call
from . import knowledge
from .storytellers import lock_for

CARDS_PER_DECK = 6
RECENT_STORIES = 3      # always reread in full
SELECTED_STORIES = 5    # chosen from the rest

# Stories told before cards may go this deep.
OPEN_AFTER = 4
DEEP_AFTER = 12


# ── the rhythm ──────────────────────────────────────────────────────────────
def depth_limit(days: list) -> str:
    """How deep the next card may go. Trust comes first, and the day after a story that
    was hard to tell is for catching their breath."""
    told = [d for d in days if d["told"]]
    if len(told) < OPEN_AFTER or (told[-1].get("memory") or {}).get("weight") == "heavy":
        return "warm"
    return "open" if len(told) < DEEP_AFTER else "deep"


def _allowed_depths(days: list) -> list:
    depths = list(DEPTHS)
    return depths[:depths.index(depth_limit(days)) + 1]


def _allowed_modes(days: list) -> list:
    """Broad first: a card can only go closer into what they have told themselves."""
    return list(MODES) if knowledge.remembered(days) else ["new_leaf"]


def _already_asked(question: str, days: list) -> bool:
    def plain(text):
        return re.sub(r"[^a-z0-9 ]", "", text.lower())
    asked = [q for d in days for q in (d["card"]["question"], *d.get("passed", []))]
    return any(SequenceMatcher(None, plain(question), plain(q)).ratio() > 0.85 for q in asked)


def choose_card(cards: list, days: list) -> dict:
    """The first card that keeps the rhythm: no door twice in a row, and no chapter or
    kind of card three days running. When every card breaks it, the one that breaks it
    least."""
    last = [d["card"] for d in days[-2:]]

    def repeats(card):
        return (bool(last) and last[-1]["door"] == card["door"]) + sum(
            len(last) == 2 and all(c[part] == card[part] for c in last) for part in ("mode", "chapter"))

    return min(_can_ask(cards, days), key=repeats, default=EVERGREEN_CARD)


def _can_ask(cards: list, days: list) -> list:
    allowed = _allowed_depths(days)
    return [c for c in cards if c["depth"] in allowed and not _already_asked(c["question"], days)]


def draw_card(storyteller: dict) -> dict:
    """Take a card for a new day: one written for them if the deck has one that fits,
    otherwise one of the starter cards."""
    with lock_for(storyteller["id"]):
        days = knowledge.load(storyteller["id"])
        deck = _deck(storyteller)
        card = choose_card(_can_ask(deck["cards"], days) or STARTER_CARDS, days)
        if card in deck["cards"]:
            deck["cards"].remove(card)
            write_json(deck_path(storyteller["id"]), deck)
        return card


def coming_up(storyteller: dict) -> list:
    """The questions waiting in the deck, best first."""
    return [card["question"] for card in _deck(storyteller)["cards"]]


def _deck(storyteller: dict) -> dict:
    """Their deck, or an empty one when the family has changed its notes since: an old
    card may touch on something that is now to be left alone."""
    deck = read_json(deck_path(storyteller["id"]))
    return deck if deck and deck["notes"] == notes_mark(storyteller) else {"cards": []}


def notes_mark(storyteller: dict) -> str:
    return knowledge.fingerprint("\n".join(
        [str(storyteller["born"]), storyteller["about"], *storyteller["leave_alone"]]))


# ── writing the deck ────────────────────────────────────────────────────────
def _story_line(entry: dict) -> str:
    memory = entry["memory"]
    return (f"- {entry['day']} [{', '.join(memory['chapters'])}; {memory['weight']}] "
            f"{memory['title']}: {memory['summary']}")


def _stories_to_reread(days: list) -> list:
    """The days whose stories the question writer sees in full."""
    told = knowledge.remembered(days)
    recent, older = told[-RECENT_STORIES:], told[:-RECENT_STORIES]
    if len(older) > SELECTED_STORIES:
        threads = "\n".join(f"- {t['id'][:10]}: {t['thread']}" for t in knowledge.open_threads(days))
        older_days = [d["day"] for d in older]
        chosen, _cost = story_selection_call(
            get_gpt_client(), build_story_selection_prompt(SELECTED_STORIES),
            "<stories>\n" + "\n".join(map(_story_line, older)) + "\n</stories>\n\n"
            f"<open_threads>\n{threads or 'None.'}\n</open_threads>",
            build_story_selection_schema(older_days, SELECTED_STORIES))
        older = [d for d in older if d["day"] in chosen]
    return [d["day"] for d in older + recent]


def draft_deck(storyteller: dict, days: list, story_of) -> None:
    """Write a fresh deck from everything known so far. ``story_of(day)`` returns a
    day's full story."""
    full_stories = "\n\n".join(f"<story day=\"{day}\">\n{story_of(day)}\n</story>"
                               for day in _stories_to_reread(days))
    asked = "\n".join(line for d in days for line in (
        *(f"- {d['day']}: {question} (the family passed on this one)" for question in d.get("passed", [])),
        f"- {d['day']}: {d['card']['question']}" + ("" if d["told"] else " (not answered)")))
    recent = "; ".join(f"{c['mode']}, {c['chapter']}, {c['door']}" for c in (d["card"] for d in days[-3:]))
    cards, _cost = question_drafting_call(
        get_gpt_client(), build_question_system_prompt(),
        build_question_user_message(
            storyteller, knowledge.timeline_text(storyteller, days), knowledge.chapters_told(days),
            knowledge.open_threads(days), "\n".join(map(_story_line, knowledge.remembered(days))), full_stories, asked,
            knowledge.leave_alone(storyteller, days), depth_limit(days), recent, CARDS_PER_DECK),
        build_card_schema(_allowed_modes(days), _allowed_depths(days), CARDS_PER_DECK))
    cards = [card for card in cards if _usable(card, days)]
    if not cards:
        raise ValueError("None of the drafted cards can be used")
    with lock_for(storyteller["id"]):
        write_json(deck_path(storyteller["id"]), {"cards": cards, "written_after": last_story_mark(days),
                                                  "notes": notes_mark(storyteller)})


def _usable(card: dict, days: list) -> bool:
    """The tests a card can be held to in code. The rest are the prompt's job."""
    question = str(card.get("question") or "").strip()
    problem = next((why for why, wrong in {
        "no question": not question,
        "too long": len(question.split()) > MAX_QUESTION_WORDS,
        "more than one question": question.count("?") > 1,
        "outside the lists": (card.get("mode") not in MODES or card.get("chapter") not in CHAPTERS
                              or card.get("door") not in DOORS or card.get("depth") not in DEPTHS),
        "too close too soon": card.get("mode") not in _allowed_modes(days),
        "asked before": question and _already_asked(question, days),
    }.items() if wrong), None)
    if problem:
        print(f"[questions] dropped a card ({problem}): {question!r}")
    return not problem


def last_story_mark(days: list) -> str:
    """Identifies the latest version of the latest story, so a deck knows whether it was
    written with everything that has been told."""
    told = knowledge.remembered(days)
    return f"{told[-1]['day']}:{told[-1]['memory']['read']}" if told else ""


def deck_is_current(storyteller: dict, days: list) -> bool:
    deck = _deck(storyteller)
    return bool(deck["cards"]) and deck["written_after"] == last_story_mark(days)
