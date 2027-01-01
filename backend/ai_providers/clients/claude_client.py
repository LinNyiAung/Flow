"""Claude through the official anthropic SDK (async, `client.beta.messages`).

SDK errors are deliberately not caught here: the runner classifies them.
Never send temperature, top_p or top_k (they return a 400; Prompt.temperature is ignored here), and do not send `thinking` (adaptive is the default
and Sonnet and Opus 5.5 / 5.6 reject "disabled"). Never send a forced tool_choice ("any" / "tool") either: also a 400.
"""
import asyncio
import base64
import logging
import os
from contextlib import aclosing
from functools import partial
from typing import AsyncIterator

import anthropic

from ..errors import redact
from ..types import Completion, LookupCall, LookupRound, Lookups, Prompt, RequestInProgress
from .base import DEFAULT_TIMEOUT

# Models whose safety classifiers can decline a request: ask the API to re-run a declined request on its default
# fallback model instead of returning the refusal.
FALLBACK_MODELS = frozenset({"claude-sonnet-5-6", "claude-opus-5-6", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-1"})
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# Above this, a plain request can hit HTTP timeouts, so the SDK asks for a stream.
STREAM_ABOVE_TOKENS = 16000

# The SDK defaults are 600 s and 2 retries: a hung provider now costs about 60 s per attempt, with one retry.
# See base.py for what the timeout bounds.
TIMEOUT = DEFAULT_TIMEOUT  # seconds
MAX_RETRIES = 1

# With look-ups, a request's text is held back until it is longer than this: what is written just before a look-up
# ("Let me check...") is then dropped instead of shown.
HOLD_BACK_CHARS = 240

# The provider gave up on a look-up's input that didn't fit its schema: there is no answer, as with a refusal.
SCHEMA_FAILED = "schema_enforcement_failed"
_FINISH = {"end_turn": "stop", "stop_sequence": "stop", "tool_use": "stop", "max_tokens": "length", "refusal": "refusal",
           SCHEMA_FAILED: "refusal", None: "stop"}
_logged_reasons: set[str] = set()   # the stop reasons not in _FINISH that were logged

logger = logging.getLogger(__name__)


def map_finish(raw) -> str:
    """A stop reason as one of Completion.finish. One not known here is a normal end, and is logged once."""
    if raw in _FINISH:
        return _FINISH[raw]
    if raw not in _logged_reasons:
        _logged_reasons.add(raw)
        logger.warning(f"Unknown stop reason from Claude, taken as a normal end: {redact(str(raw))}")
    return "stop"


def text_of(message) -> str:
    """The concatenated `text` blocks; thinking and fallback blocks are ignored; empty content gives ''."""
    return "".join(b.text for b in (getattr(message, "content", None) or []) if getattr(b, "type", None) == "text")


def strict_schema(schema):
    """A deep copy of `schema` with `additionalProperties: false` on every object node that does not set it
    (Claude structured outputs reject open objects). The caller's dict is not modified."""
    if isinstance(schema, list):
        return [strict_schema(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out = {}
    for key, value in schema.items():
        if key in ("properties", "$defs", "definitions"):  # maps of name -> schema
            out[key] = {n: strict_schema(s) for n, s in value.items()} if isinstance(value, dict) else value
        elif key in ("items", "prefixItems", "anyOf", "oneOf", "allOf", "additionalProperties", "not"):
            out[key] = strict_schema(value)
        else:
            out[key] = value  # enum / const / default / required ...: data, not schemas
    kind = schema.get("type")
    if (kind == "object" or (isinstance(kind, list) and "object" in kind)) and "additionalProperties" not in out:
        out["additionalProperties"] = False
    return out


def _completion(message, prompt: Prompt | None = None) -> Completion:
    """BetaMessage -> Completion. Claude reports cache reads and cache writes apart from input_tokens; input_tokens
    here is their sum (every input token billed), with the cached and written parts carried separately. The served
    model is message.model (a server-side fallback can answer with another model than the one requested). Without
    `usage`, the tokens are len // 4 of the prompt and the answer, marked estimated (like the OpenAI client)."""
    usage = getattr(message, "usage", None)
    text = text_of(message)
    served = getattr(message, "model", None)
    served = served if isinstance(served, str) else None
    finish = map_finish(getattr(message, "stop_reason", None))
    if usage is None:
        chars = (len(prompt.system) + len(prompt.user)) if prompt is not None else 0
        return Completion(text, chars // 4, len(text) // 4, finish, served_model=served, estimated=True)

    def count(name):
        v = getattr(usage, name, None)
        return v if isinstance(v, int) else 0
    read, write = count("cache_read_input_tokens"), count("cache_creation_input_tokens")
    return Completion(text, count("input_tokens") + read + write, count("output_tokens"), finish,
                      served_model=served, cached_input_tokens=read, cache_write_tokens=write)


def _used_so_far(stream, prompt: Prompt) -> Completion:
    """What a request has used, from the part of its answer that has come. The provider reports the input tokens with its
    first event and the output tokens with its last; until then they are at least the characters received // 4."""
    message = stream.current_message_snapshot
    c = _completion(message, prompt)
    c.text = ""
    if message.stop_reason is None:
        chars = sum(len(getattr(b, "text", None) or getattr(b, "thinking", None) or "") for b in message.content)
        c.output_tokens = max(c.output_tokens, chars // 4)
        c.estimated = True
    return c


def _turn(message) -> tuple[list, list]:
    """(blocks to send back, look-ups asked for) of an answer. The blocks go back unchanged, thinking included. When
    another model took over half-way (a `fallback` block), the thinking and the look-ups before the last such block
    belong to the model that declined: they are neither sent back nor counted. A look-up whose input is no object goes
    back with an empty one (the provider refuses anything else); it is still run as it came, to get its error."""
    blocks = list(message.content)
    start = max((i for i, b in enumerate(blocks) if b.type == "fallback"), default=0)
    echo = [{"type": "tool_use", "id": b.id, "name": b.name, "input": {}}
            if b.type == "tool_use" and not isinstance(b.input, dict) else b
            for i, b in enumerate(blocks)
            if i >= start or b.type not in ("thinking", "redacted_thinking", "tool_use")]
    return echo, [b for b in blocks[start:] if b.type == "tool_use"]


async def _look_up(lookups: Lookups, use) -> tuple[str, bool]:
    """(answer, is_error) of one look-up; one that breaks is an error the model sees, never the end of the answer."""
    try:
        return await lookups.run(use.name, use.input)
    except Exception as e:
        logger.warning(f"Look-up {use.name} failed: {type(e).__name__}: {redact(str(e))}")
        return "The look-up failed.", True


async def _tool_results(lookups: Lookups, uses: list) -> list[dict]:
    """One tool_result per look-up asked for, in order; the first max_calls run at the same time."""
    answers = await asyncio.gather(*(_look_up(lookups, use) for use in uses[:lookups.max_calls]))
    answers += [("Too many look-ups at once; ask for fewer.", True)] * (len(uses) - len(answers))
    return [{"type": "tool_result", "tool_use_id": use.id, "content": text, **({"is_error": True} if error else {})}
            for use, (text, error) in zip(uses, answers)]


class ClaudeClient:
    name = "claude"
    supports_lookups = True

    def __init__(self):
        self._sdk = None  # (api key, AsyncAnthropic); created lazily, rebuilt if the key changes

    def configured(self) -> bool:
        return bool(os.getenv("ANTHROPIC_API_KEY"))

    def _messages(self):
        key = os.getenv("ANTHROPIC_API_KEY")
        if self._sdk is None or self._sdk[0] != key:
            self._sdk = (key, anthropic.AsyncAnthropic(api_key=key, timeout=TIMEOUT, max_retries=MAX_RETRIES))
        return self._sdk[1].beta.messages

    @staticmethod
    def _request(model: str, prompt: Prompt, effort: str | None) -> dict:
        content: list[dict] = []
        if prompt.image:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": prompt.image_mime or "image/jpeg",
                "data": base64.b64encode(prompt.image).decode("ascii")}})
        content.append({"type": "text", "text": prompt.user})
        kwargs: dict = {"model": model, "max_tokens": prompt.max_tokens,
                        "messages": [{"role": "user", "content": content}]}
        if prompt.system:
            kwargs["system"] = [{"type": "text", "text": prompt.system, "cache_control": {"type": "ephemeral"}}] \
                if prompt.cache_system else prompt.system
        output_config: dict = {}
        if prompt.json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": strict_schema(prompt.json_schema)}
        if effort:
            output_config["effort"] = effort
        if output_config:
            kwargs["output_config"] = output_config
        if model in FALLBACK_MODELS:
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return kwargs

    async def complete(self, model: str, prompt: Prompt, *, effort: str | None = None,
                       timeout: int | None = None) -> Completion:
        kwargs = self._request(model, prompt, effort)
        if timeout is not None:
            kwargs["timeout"] = timeout  # seconds, this request only (create() and stream() both take it)
        if prompt.max_tokens > STREAM_ABOVE_TOKENS:
            async with self._messages().stream(**kwargs) as s:
                return _completion(await s.get_final_message(), prompt)
        return _completion(await self._messages().create(**kwargs), prompt)

    async def stream(self, model: str, prompt: Prompt, *, effort: str | None = None,
                     in_progress: RequestInProgress | None = None) -> AsyncIterator[str | LookupRound | Completion]:
        if prompt.lookups is not None:
            async with aclosing(self._stream_with_lookups(model, prompt, prompt.lookups, effort,
                                                          in_progress or RequestInProgress())) as items:
                async for item in items:
                    yield item
            return
        async with self._messages().stream(**self._request(model, prompt, effort)) as s:
            async for text in s.text_stream:
                if text:
                    yield text
            final = await s.get_final_message()
        done = _completion(final, prompt)
        done.text = ""
        yield done

    async def _stream_with_lookups(self, model: str, prompt: Prompt, lookups: Lookups, effort: str | None,
                                   in_progress: RequestInProgress) -> AsyncIterator[str | LookupRound | Completion]:
        """One request per round of look-ups, then the one that answers. Each request's text is held back until it is
        longer than HOLD_BACK_CHARS or the request ends without asking for a look-up. What is still held when it does
        ask is dropped, also when the look-up is cut off and never runs: "Let me check..." is not an answer. Nor is the
        start of a refused one, unless text of this stream went out before. Text already sent is followed by a blank
        line before the look-ups run.

        The tools are not `strict`: the look-ups check their input themselves and say what is wrong with it, and strict
        tools bring failures of their own (a schema the provider finds too complex, SCHEMA_FAILED)."""
        kwargs = self._request(model, prompt, effort)
        kwargs["tools"] = [{"name": s.name, "description": s.description, "input_schema": strict_schema(s.schema)}
                           for s in lookups.specs]
        rounds, any_sent = 0, False
        while True:
            if rounds >= lookups.max_rounds:
                kwargs["tool_choice"] = {"type": "none"}
            held, sent = "", False
            async with self._messages().stream(**kwargs) as s:
                async for event in s:
                    if event.type == "message_start":
                        in_progress.used = partial(_used_so_far, s, prompt)
                    if event.type != "text" or not event.text:
                        continue
                    if sent:
                        yield event.text
                        continue
                    held += event.text
                    if len(held) > HOLD_BACK_CHARS:
                        sent = any_sent = True
                        yield held
                final = await s.get_final_message()
            done = _completion(final, prompt)
            done.text = ""
            echo, uses = _turn(final)
            # Any other stop reason means no look-up to run: max_tokens can cut one off half-way through its input.
            if not uses or final.stop_reason != "tool_use" or rounds >= lookups.max_rounds:
                if held and not sent and not uses and (any_sent or done.finish != "refusal"):
                    yield held
                if any_sent and final.stop_reason == SCHEMA_FAILED:
                    done.finish = "length"  # what went out stays, as an answer that was cut off
                yield done
                return
            if sent:
                yield "\n\n"
            yield LookupRound(tuple(LookupCall(u.name, u.input) for u in uses[:lookups.max_calls]), done)
            kwargs["messages"] = [*kwargs["messages"], {"role": "assistant", "content": echo},
                                  {"role": "user", "content": await _tool_results(lookups, uses)}]
            rounds += 1

    async def transcribe(self, model: str, audio: bytes, filename: str, language: str | None) -> Completion:
        raise NotImplementedError("Claude cannot transcribe audio")

    async def ping(self, model: str) -> None:
        await self._messages().create(**self._request(model, Prompt("", "ping", max_tokens=16), None))
