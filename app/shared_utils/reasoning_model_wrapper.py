"""
Unified Model Wrapper

Single entry point for every Azure OpenAI text call, ported from the Startups Data
Agent and cut down to the one output mode this app uses: a forced function call per
source, made against the Responses API (`client.responses.create`):
  - `max_output_tokens` for the output budget, floored at REASONING_OUTPUT_FLOOR
  - `reasoning={"effort": ...}` per source
  - no `temperature` (unsupported by reasoning models)

Live speech-to-text is a realtime session, not a call: see services/transcription.py.

Usage:
    from .reasoning_model_wrapper import model_call, ModelSource
    result, cost = model_call(client, ModelSource.MEMORY_EXTRACTION, messages,
                              function_schema=schema, function_name=schema["name"])
"""

import json
import random
import time
from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Optional, Tuple


# ============================================================
# SOURCES
# ============================================================

class ModelSource(Enum):
    """Source / purpose of a model call."""
    # After a story: write down who, where, when, and which doors it left open.
    MEMORY_EXTRACTION = "memory_extraction"
    # And before that: find the words the microphone misheard.
    MISHEARD_WORDS = "misheard_words"
    # Before writing questions: choose which earlier stories to reread in full.
    STORY_SELECTION = "story_selection"
    # Write the cards for the coming days.
    QUESTION_DRAFTING = "question_drafting"
    # When the family asks something: find the stories it is about, once there are too
    # many to read them all, and answer from them.
    CHAT_STORY_SELECTION = "chat_story_selection"
    FAMILY_CHAT = "family_chat"


# ============================================================
# MODELS AND COSTS
# ============================================================

# Azure deployment names, the same ones the Startups Data Agent uses.
GPT_6_LUNA_MODEL = "gpt-6-luna"
GPT_61_TERRA_MODEL = "gpt-6.1-terra"
GPT_62_SOL_MODEL = "gpt-6.2-sol"

# Cost per 1K tokens [input, cached input, output] in USD: GlobalStandard, short context.
COST_DICT = {
    GPT_6_LUNA_MODEL: [0.0001, 0.00001, 0.0005],
    GPT_61_TERRA_MODEL: [0.001, 0.00005, 0.005],
    GPT_62_SOL_MODEL: [0.002, 0.0001, 0.01],
}

# Reasoning models spend hidden reasoning tokens out of the output budget; too small a
# budget truncates the answer to empty (status="incomplete").
REASONING_OUTPUT_FLOOR = 8000


@dataclass
class ModelConfig:
    """Per-source model configuration."""
    model_name: str
    max_output_tokens: int          # incl. reasoning headroom
    reasoning_effort: str           # "low" | "medium" | "high"

    def cost(self, input_tokens: int, output_tokens: int, cached_tokens: int = 0) -> float:
        """USD for one call. Azure reports cached tokens as a SUBSET of input tokens."""
        full, cached_rate, out = COST_DICT[self.model_name]
        cached = min(cached_tokens, input_tokens)
        return ((input_tokens - cached) * full + cached * cached_rate + output_tokens * out) / 1000


SOURCE_CONFIGS: Dict[ModelSource, ModelConfig] = {
    # Careful reading of one story. Everything later is built on these notes, so it is
    # not the place for the cheapest model, but the job is bounded.
    ModelSource.MEMORY_EXTRACTION: ModelConfig(GPT_61_TERRA_MODEL, 16000, "medium"),
    # Working out what a word was meant to be takes the same care.
    ModelSource.MISHEARD_WORDS: ModelConfig(GPT_61_TERRA_MODEL, 16000, "medium"),
    # Picking from a list, like few-shot selection.
    ModelSource.STORY_SELECTION: ModelConfig(GPT_6_LUNA_MODEL, 8000, "low"),
    # The question is the product. It runs about once a story per person, in the
    # background, so neither the price nor the wait of high effort matters.
    ModelSource.QUESTION_DRAFTING: ModelConfig(GPT_62_SOL_MODEL, 32000, "high"),
    # Somebody is waiting for these two. Missing the right story means a wrong answer, so
    # the picking is not left to the cheapest model either.
    ModelSource.CHAT_STORY_SELECTION: ModelConfig(GPT_61_TERRA_MODEL, 8000, "low"),
    ModelSource.FAMILY_CHAT: ModelConfig(GPT_61_TERRA_MODEL, 16000, "medium"),
}


# ============================================================
# UNIFIED CALL
# ============================================================

def _as_responses_tool(schema: Dict) -> Dict:
    """The flat Responses tool shape. `strict` is deliberately NOT set (it would need
    `additionalProperties: false` on every object), so enums are a strong hint and not a
    guarantee: callers validate what comes back."""
    return {"type": "function", **{k: schema[k] for k in ("name", "description", "parameters")}}


def _responses_items(response, item_type: str) -> list:
    """All output items of a given type. Never index output[0]: a `reasoning` item
    routinely precedes the `function_call`."""
    return [o for o in (getattr(response, "output", None) or []) if getattr(o, "type", None) == item_type]


def model_call(client, source: ModelSource, messages: List[Dict], function_schema: Dict,
               function_name: str, max_retries: int = 5) -> Tuple[Dict, float]:
    """Make one forced function call. Returns (arguments, cost) or raises the last error."""
    config = SOURCE_CONFIGS[source]
    api_params = {
        "model": config.model_name,
        "input": messages,
        "max_output_tokens": max(config.max_output_tokens, REASONING_OUTPUT_FLOOR),
        "reasoning": {"effort": config.reasoning_effort},
        "tools": [_as_responses_tool(function_schema)],
        "tool_choice": {"type": "function", "name": function_name},
        # Keep the family's stories out of the service's 30-day response store.
        "store": False,
    }
    for attempt in range(1, max_retries + 1):
        try:
            start_time = time.time()
            response = client.responses.create(**api_params)
            usage = response.usage
            cached = getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", None) or 0
            cost = config.cost(usage.input_tokens, usage.output_tokens, cached)
            print(f"[aoai] {source.value} model={config.model_name} {time.time() - start_time:.2f}s "
                  f"in={usage.input_tokens} cached={cached} out={usage.output_tokens} ${cost:.4f}")

            # A truncated response is HTTP 200 with status="incomplete".
            if getattr(response, "status", None) not in (None, "completed"):
                reason = getattr(getattr(response, "incomplete_details", None), "reason", None)
                raise ValueError(f"Response did not complete (status={response.status}, reason={reason})")
            calls = _responses_items(response, "function_call")
            if not calls:
                raise ValueError("Model returned no function_call item")
            return json.loads(calls[0].arguments), cost
        except Exception as e:
            # A 400 (bad request, or the content filter) gives the same answer every time.
            if getattr(e, "status_code", None) == 400 or attempt == max_retries:
                raise
            print(f"[aoai] {source.value} attempt {attempt}/{max_retries} failed: {type(e).__name__}: {e}")
            time.sleep(_retry_delay(e, attempt))


# Longest single wait honoured for a 429's Retry-After.
RATE_LIMIT_MAX_WAIT_S = 30


def _retry_delay(error: Exception, attempt: int) -> float:
    """Seconds before the next attempt. A 429 honours the service's Retry-After hint,
    falling back to exponential backoff; anything else gets a short pause."""
    if getattr(error, "status_code", None) != 429:
        return random.randint(1, 5)
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    hinted: Optional[float] = None
    try:
        if headers.get("retry-after-ms"):
            hinted = float(headers["retry-after-ms"]) / 1000.0
        elif headers.get("retry-after"):
            hinted = float(headers["retry-after"])
    except (TypeError, ValueError):
        pass  # HTTP-date form or garbage: use backoff
    base = hinted if hinted is not None and hinted >= 0 else 2 ** attempt
    return min(base, RATE_LIMIT_MAX_WAIT_S) + random.uniform(0, 2)


# ============================================================
# CONVENIENCE WRAPPERS
# ============================================================

def _system_and_user(system_prompt: str, user_message: str) -> List[Dict]:
    return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_message}]


def memory_extraction_call(client, system_prompt: str, user_message: str,
                           function_schema: Dict) -> Tuple[Dict, float]:
    """Read one story into notes. Returns (record_story arguments, cost)."""
    return model_call(client, ModelSource.MEMORY_EXTRACTION, _system_and_user(system_prompt, user_message),
                      function_schema=function_schema, function_name=function_schema["name"])


def misheard_call(client, system_prompt: str, user_message: str, function_schema: Dict) -> List[Dict]:
    """Find the misheard words of a story. Returns [{heard, meant}]."""
    result, _cost = model_call(client, ModelSource.MISHEARD_WORDS, _system_and_user(system_prompt, user_message),
                               function_schema=function_schema, function_name=function_schema["name"])
    return [one for one in result.get("corrections") or [] if isinstance(one, dict)]


def story_selection_call(client, system_prompt: str, user_message: str,
                         function_schema: Dict) -> Tuple[List[str], float]:
    """Choose which earlier stories to reread. Returns (days, cost)."""
    result, cost = model_call(client, ModelSource.STORY_SELECTION, _system_and_user(system_prompt, user_message),
                              function_schema=function_schema, function_name=function_schema["name"])
    return [day for day in result.get("days") or [] if isinstance(day, str)], cost


def question_drafting_call(client, system_prompt: str, user_message: str,
                           function_schema: Dict) -> Tuple[List[Dict], float]:
    """Write question cards. Returns (cards, cost), best first."""
    result, cost = model_call(client, ModelSource.QUESTION_DRAFTING, _system_and_user(system_prompt, user_message),
                              function_schema=function_schema, function_name=function_schema["name"])
    return [card for card in result.get("cards") or [] if isinstance(card, dict)], cost


# Tries for a call somebody is waiting for.
CHAT_TRIES = 2


def chat_selection_call(client, system_prompt: str, user_message: str, function_schema: Dict) -> List[str]:
    """Choose the stories a question from the family is about. Returns their ids."""
    result, _cost = model_call(client, ModelSource.CHAT_STORY_SELECTION, _system_and_user(system_prompt, user_message),
                               function_schema=function_schema, function_name=function_schema["name"],
                               max_retries=CHAT_TRIES)
    return [story for story in result.get("stories") or [] if isinstance(story, str)]


def family_chat_call(client, system_prompt: str, material: str, conversation: List[Dict],
                     function_schema: Dict) -> Tuple[str, List[Dict]]:
    """Answer the last message of the conversation. Returns (answer, [{story, quote}] it rests on).
    The stories come before the conversation, so the next turn finds them in the cache."""
    result, _cost = model_call(client, ModelSource.FAMILY_CHAT,
                               _system_and_user(system_prompt, material) + conversation,
                               function_schema=function_schema, function_name=function_schema["name"],
                               max_retries=CHAT_TRIES)
    answer = str(result.get("answer") or "").strip()
    if not answer:
        raise ValueError("The answer is empty")
    return answer, [{name: str(passage.get(name) or "") for name in ("story", "quote")}
                    for passage in result.get("passages") or [] if isinstance(passage, dict)]
