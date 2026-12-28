"""
The family's chat: ask anything, and one grandparent's stories answer. The page asks the
other one as well in a conversation with both (app/static/js/chat.js).

While all the stories fit, the model reads every one of them, so nothing has to be found
first. Once there are too many, one call picks the stories that matter to the question and
a second one answers from those. A list of all stories, with their summaries, is always
part of what it reads. As with the questions (see knowledge.py), picking is judgment over
a few hundred lines, which needs no vector database.

Nothing said in the chat is kept: the conversation lives in the browser.
"""

from concurrent.futures import ThreadPoolExecutor

from ..copilot.prompts import (
    OTHER_TAKE, build_chat_material, build_chat_schema, build_chat_selection_prompt, build_chat_selection_schema,
    build_chat_system_prompt,
)
from ..shared_utils.azure_clients import get_gpt_client
from ..shared_utils.reasoning_model_wrapper import chat_selection_call, family_chat_call
from . import clips, days, knowledge, storytellers

# Up to this many characters of stories are all read in full: about a month of long ones.
READ_ALL = 240_000
SELECTED_STORIES = 15

# How much of the conversation is sent along.
LAST_MESSAGES = 12
LONGEST_MESSAGE = 4000

_texts = {}         # (storyteller, day) -> (fingerprint, story), so a story is loaded once
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="chat")


def conversation(storyteller: dict, messages) -> list:
    """What the browser sent, [{role, text, who}], made ready to pass on. `who` is whose
    stories an answer came from. Raises ValueError when there is no question in it."""
    if not isinstance(messages, list):
        raise ValueError("No conversation")
    names = {person["id"]: person["name"] for person in storytellers.everyone()}
    said = []
    for message in messages[-LAST_MESSAGES:]:
        if not isinstance(message, dict) or message.get("role") not in ("user", "assistant"):
            continue
        text, who = message.get("text"), message.get("who")
        if not isinstance(text, str) or not text.strip():
            continue
        text = text.strip()[:LONGEST_MESSAGE]
        if message["role"] == "assistant" and isinstance(who, str) and who in names and who != storyteller["id"]:
            text = f"{OTHER_TAKE.format(names[who])} {text}"
        said.append({"role": message["role"], "content": text})
    if not said or said[-1]["role"] != "user":
        raise ValueError("No question")
    return said


def answer(storyteller: dict, said: list) -> dict:
    """Answer the last message: {answer, passages: [{day, title, quote}]}, where a
    passage that was said out loud also has the `start` and `end` of it (services/clips.py)."""
    so_far = knowledge.load(storyteller["id"])
    told = {d["day"]: d for d in so_far if d["told"]}
    if not told:
        return {"answer": f"{storyteller['name']} hasn't told any stories yet. As soon as there is one, "
                          "you can ask about it here.", "passages": []}
    client = get_gpt_client()
    texts = dict(zip(told, _pool.map(lambda entry: _text(storyteller["id"], entry), told.values())))
    all_stories, read = "\n".join(map(_line, told.values())), list(told)
    if sum(map(len, texts.values())) > READ_ALL:
        chosen = chat_selection_call(
            client, build_chat_selection_prompt(SELECTED_STORIES),
            f"<stories>\n{all_stories}\n</stories>\n\n"
            "<conversation>\n" + "\n".join(f"{m['role']}: {m['content']}" for m in said) + "\n</conversation>",
            build_chat_selection_schema(read, SELECTED_STORIES))[:SELECTED_STORIES]
        read = [day for day in read if day in chosen]
    material = build_chat_material(
        storyteller, knowledge.timeline_text(storyteller, so_far), knowledge.known_people(so_far), all_stories,
        [{"day": day, "question": told[day]["card"]["question"], "text": texts[day]} for day in read])
    text, used = family_chat_call(client, build_chat_system_prompt(), material, said, build_chat_schema())
    records, passages = {}, {}
    for passage in used:
        day = passage["story"]
        if day not in told:
            continue
        if day not in records:
            records[day] = days.get_day(storyteller["id"], day)
        found = clips.find(records[day], passage["quote"])
        if found:           # what is not in the story is nothing to show the family
            passages[day, found["quote"]] = {"day": day, "title": _title(told[day]), **found}
    return {"answer": text, "passages": list(passages.values())}


def _title(entry: dict) -> str:
    return entry["memory"]["title"] if entry["memory"] else entry["card"]["question"]


def _line(entry: dict) -> str:
    return f"- [{entry['day']}] {_title(entry)}" + (f": {entry['memory']['summary']}" if entry["memory"] else "")


def _text(storyteller_id: str, entry: dict) -> str:
    known = _texts.get((storyteller_id, entry["day"]))
    if known and known[0] == entry["told"]:
        return known[1]
    text = days.story_of(days.get_day(storyteller_id, entry["day"]))
    _texts[storyteller_id, entry["day"]] = knowledge.fingerprint(text), text
    return text
