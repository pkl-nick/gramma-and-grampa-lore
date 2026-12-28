"""
A second look at the words the microphone wrote down, once a story is over.

The live transcription hears one sentence at a time. Afterwards a model reads the whole story
next to what is known about them, and names the words that were misheard. It never rewrites:
it can only swap a few words for the ones that were said, so the story stays theirs. What was
heard first is kept, and words they fixed by hand are left alone.
"""

import re

from ..copilot.prompts import build_misheard_message, build_misheard_prompt, build_misheard_schema
from ..shared_utils.azure_clients import get_gpt_client
from ..shared_utils.reasoning_model_wrapper import misheard_call
from . import days, knowledge

# A correction is a word or a name. More than this is rewriting.
LONGEST = 8


def look_again(storyteller: dict, day: str) -> None:
    """Correct every recording of a day that has not been looked at."""
    record = days.get_day(storyteller["id"], day)
    others = [d for d in knowledge.load(storyteller["id"]) if d["day"] != day]
    for recording in days.to_check(record):
        found = misheard_call(
            get_gpt_client(), build_misheard_prompt(),
            build_misheard_message(storyteller, knowledge.known_people(others), knowledge.known_places(others),
                                   [d["memory"]["summary"] for d in knowledge.remembered(others)],
                                   record["card"]["question"], days.story_of(record), recording["text"]),
            build_misheard_schema()) if recording["text"] else []
        text, made = correct(recording["text"], found)
        days.checked(storyteller["id"], day, recording, text, made)
        if made:
            print(f"[misheard] corrected {len(made)} in the story of {storyteller['id']} on {day}")


def correct(text: str, found: list) -> tuple:
    """The text with these corrections in it, and the ones that could be made."""
    made = []
    for one in found:
        heard, meant = (" ".join(str(one.get(name) or "").split()) for name in ("heard", "meant"))
        if not heard or not meant or heard == meant or max(len(heard.split()), len(meant.split())) > LONGEST:
            continue
        changed = re.sub(rf"(?<!\w){re.escape(heard)}(?!\w)", lambda _match: meant, text)
        if changed != text:
            text = changed
            made.append({"heard": heard, "meant": meant})
    return text, made
