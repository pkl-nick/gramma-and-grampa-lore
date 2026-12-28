"""The family's chat: whose stories it reads, how much of them, and what comes back."""

import re

import pytest

from app import app
from app.copilot.config import COPILOT_CONFIG
from app.services import chat, days, knowledge

from .support.notes import notes


@pytest.fixture
def client(no_catch_up, monkeypatch):
    monkeypatch.setattr(chat, "_texts", {})
    return app.test_client()


def ask(client, question="Who had the radio?", who="gramma", earlier=()):
    return client.post(f"/chat/{who}", json={"messages": [*earlier, {"role": "user", "text": question}]})


def says(answer="Her brother Pete.", *passages):
    return {"answer_family": {"answer": answer, "passages": [{"story": day, "quote": quote} for day, quote in passages]}}


def test_the_answer_comes_from_the_stories_and_leads_to_them(client, gpt, tell):
    gpt.answers = says("Her brother Pete.", *[("2026-12-01", "my brother Pete had a radio")] * 2, ("2020-01-01", "x"), ("2026-12-01", "Never said by her at all."))
    tell("2026-12-01", "My brother Pete had a radio.")
    knowledge.update_day("gramma", "2026-12-01", memory={**notes("The radio"), "read": "x"})
    assert ask(client).get_json() == {"answer": "Her brother Pete.", "passages": [
        {"title": "The radio", "day": "Tuesday, December 1", "quote": "My brother Pete had a radio.",
         "address": "/gramma/stories/2026-12-01#:~:text=My%20brother%20Pete%20had%20a%20radio."}]}
    [material] = gpt.asked_for("answer_family")
    assert "My brother Pete had a radio." in material and "Grew up in Saskatoon." in material
    assert gpt.calls[0][1]["model"] == "gpt-6.1-terra"


def test_each_answers_from_their_own_stories(client, gpt, tell, clock):
    gpt.answers = says("We were poor.")
    tell("2026-12-01", "It was Gramma who laughed.")
    assert "Grandpa hasn't told any stories yet" in ask(client, who="grandpa").get_json()["answer"] and not gpt.calls
    earlier = [{"role": "user", "text": "Were they poor?"}, {"role": "assistant", "text": "Very.", "who": "grandpa"},
               {"role": "assistant", "text": "Not so much.", "who": "gramma"}]
    ask(client, "And later?", earlier=earlier)
    assert [m["content"] for m in gpt.calls[0][1]["input"][2:]] == [
        "Were they poor?", "From Grandpa's stories: Very.", "Not so much.", "And later?"]


def test_too_many_stories_to_read_are_picked_first(client, gpt, tell, monkeypatch):
    for day in range(1, 6):
        tell(f"2026-12-0{day}", f"Story number {day}.")
    monkeypatch.setattr(chat, "READ_ALL", 20)
    gpt.answers = {**says("The third one."), "select_for_answer": {"stories": ["2026-12-03", "made-up"]}}
    assert ask(client).status_code == 200
    [material] = gpt.asked_for("answer_family")
    assert "Story number 3." in material and "Story number 1." not in material and "[2026-12-01]" in material
    assert {request["model"] for _name, request in gpt.calls} == {"gpt-6.1-terra"}


def test_a_story_is_loaded_once_until_it_changes(client, gpt, tell, monkeypatch):
    gpt.answers, loaded, get_day = says(), [], days.get_day
    tell("2026-12-01", "One.")
    monkeypatch.setattr(days, "get_day", lambda *which: loaded.append(which) or get_day(*which))
    ask(client), ask(client)
    assert len(loaded) == 1
    tell("2026-12-01", "Two.", "later")
    ask(client)
    assert "One.\n\nTwo." in gpt.asked_for("answer_family")[-1]


def test_the_page_opens_on_the_one_whose_address_it_is(client, clock, monkeypatch):
    monkeypatch.setitem(COPILOT_CONFIG, "addresses", {"gramma": "gramma.test", "grandpa": "grandpa.test"})
    for host, name, other in (("gramma.test", "Gramma", "Grandpa"), ("grandpa.test", "Grandpa", "Gramma")):
        page = client.get("/chat", base_url=f"https://{host}").get_data(as_text=True)
        assert f"checked>{name}'s take<" in page and f">{other}'s take<" in page and ">Both<" in page
        assert re.search(r'id="people"[^>]*>\[\{"address": "/chat/(\w+)"', page)[1] == name.lower()
    assert client.get("/chat/nobody").status_code == 404


class Refused(Exception):
    status_code = 400


@pytest.mark.parametrize("trouble, status", [(Refused(), 422), (OSError("away"), 503)])
def test_trouble_is_explained(client, gpt, tell, monkeypatch, trouble, status):
    monkeypatch.setattr("app.shared_utils.reasoning_model_wrapper.time.sleep", lambda seconds: None)
    gpt.answers = {"answer_family": trouble}
    tell("2026-12-01", "It was the war.")
    response = ask(client)
    assert response.status_code == status and response.get_json()["error"]


def test_without_azure_it_says_so(client, clock):
    assert ask(client).status_code == 503


@pytest.mark.parametrize("sent", [{}, [], {"messages": []}, {"messages": "x"}, {"messages": [{"role": "user", "text": " "}]},
                                  {"messages": [{"role": "assistant", "text": "x"}]}, {"messages": [{"role": "system", "text": "x"}]}])
def test_what_is_not_a_question_is_refused(client, clock, sent):
    assert client.post("/chat/gramma", json=sent).status_code == 400
