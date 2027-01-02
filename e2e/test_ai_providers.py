"""AI provider switching: fake provider SDKs, failure control, and (in later tasks) the runner and admin API.

Print-only suite: every check prints [PASS] or [BUG]; the exit code is non-zero if any check failed.
"""
import asyncio
import base64
import copy
import json
import logging
import os
import sys
import time
from types import SimpleNamespace as NS

# The in-process fakes only answer in fake mode (the stubbed server runs with the same flag).
os.environ.setdefault("E2E_FAKE_AI", "1")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stubenv  # noqa: E402
from app_clock import app_now  # noqa: E402
from plan_fixture import set_plan_sql, in_days  # noqa: E402

os.chdir(stubenv.BACKEND)

import anthropic  # noqa: E402
import openai  # noqa: E402
from google import genai  # noqa: E402
from sqlalchemy import text as sql_text  # noqa: E402

results = []
# Usage rows in the order they were saved. Two saved within a millisecond have the same created_at on Windows, whose
# clock moves in steps; each is saved in a transaction of its own, so the transaction number decides between them.
USAGE_ORDER = (sql_text("ai_usage.created_at"), sql_text("CAST(CAST(ai_usage.xmin AS text) AS bigint)"))


def check(ok, name, detail=""):
    results.append(bool(ok))
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {detail}" if detail and not ok else ""), flush=True)


class LogCapture:
    """with LogCapture("budget_service") as cap: ... -> cap.records (every level, that logger and its children)."""

    def __init__(self, name=None):
        import logging

        records = self.records = []

        class _Handler(logging.Handler):
            def emit(self, record):
                records.append(record)

        self._logger = logging.getLogger(name)
        self._handler = _Handler()
        self._old_level = None

    def __enter__(self):
        import logging
        self._old_level = self._logger.level
        self._logger.setLevel(logging.DEBUG)
        self._logger.addHandler(self._handler)
        return self

    def __exit__(self, *exc):
        self._logger.removeHandler(self._handler)
        self._logger.setLevel(self._old_level)
        return False

    def at(self, level):
        return [r for r in self.records if r.levelno == level]


def outbox_lines():
    if not os.path.exists(stubenv.OUTBOX):
        return []
    with open(stubenv.OUTBOX, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


async def claude_hi():
    return await anthropic.AsyncAnthropic().beta.messages.create(
        model="claude-sonnet-5-6", max_tokens=100, messages=[{"role": "user", "content": "hi"}])


async def fake_checks():
    # --- the fakes answer when no failure is configured
    stubenv.clear_fake_ai()
    try:
        r = await claude_hi()
        text = "".join(b.text for b in r.content if b.type == "text")
        check(r.stop_reason == "end_turn" and text.strip() and r.usage.input_tokens == 10,
              "fake_claude_succeeds", f"{r.stop_reason!r} {text!r} {r.usage}")
    except Exception as e:  # noqa: BLE001
        check(False, "fake_claude_succeeds", repr(e))

    try:
        r = await genai.Client().aio.models.generate_content(model="gemini-2.5-flash", contents="hi")
        check(bool(r.text and r.text.strip()), "fake_gemini_succeeds", repr(r.text))
    except Exception as e:  # noqa: BLE001
        check(False, "fake_gemini_succeeds", repr(e))

    # --- a failure configured through the control file is raised, then cleared
    stubenv.set_fake_ai(claude="billing")
    try:
        await claude_hi()
        check(False, "fake_control_billing", "call succeeded")
    except stubenv.FakeAPIError as e:
        check(e.status_code == 400 and "credit balance is too low" in e.message,
              "fake_control_billing", f"{e.status_code} {e.message}")
    except Exception as e:  # noqa: BLE001
        check(False, "fake_control_billing", repr(e))
    stubenv.clear_fake_ai()
    try:
        r = await claude_hi()
        check(r.stop_reason == "end_turn", "fake_control_cleared_restores_success", r.stop_reason)
    except Exception as e:  # noqa: BLE001
        check(False, "fake_control_cleared_restores_success", repr(e))

    # --- every fake call leaves an ai_call line in the outbox
    before = len(outbox_lines())
    await claude_hi()
    new = [x for x in outbox_lines()[before:] if x.get("kind") == "ai_call"]
    check(new and new[-1].get("provider") == "claude" and new[-1].get("model") == "claude-sonnet-5-6",
          "fake_records_calls", repr(new))


async def call(provider, stream=False, json_mode=False):
    """One call through the fake SDK of `provider`; returns (text, extra) where extra is the raw response."""
    if provider == "openai":
        kw = {"response_format": {"type": "json_object"}} if json_mode else {}
        c = openai.AsyncOpenAI()
        r = await c.chat.completions.create(model="gpt-4o-mini", messages=[{"role": "user", "content": "hi"}],
                                            max_completion_tokens=100, stream=stream, **kw)
        if not stream:
            return r.choices[0].message.content, r
        return "".join([ch.choices[0].delta.content async for ch in r if ch.choices]), r
    if provider == "gemini":
        cfg = {"response_mime_type": "application/json"} if json_mode else {}
        m = genai.Client().aio.models
        if not stream:
            r = await m.generate_content(model="gemini-2.5-flash", contents="hi", config=cfg)
            return r.text, r
        r = await m.generate_content_stream(model="gemini-2.5-flash", contents="hi", config=cfg)
        return "".join([ch.text async for ch in r]), r
    kw = {"output_config": {"format": {"type": "json_schema", "schema": {}}}} if json_mode else {}
    c = anthropic.AsyncAnthropic().beta.messages
    if not stream:
        r = await c.create(model="claude-sonnet-5-6", max_tokens=100, messages=[{"role": "user", "content": "hi"}], **kw)
        return "".join(b.text for b in r.content if b.type == "text"), r
    async with c.stream(model="claude-sonnet-5-6", max_tokens=100, messages=[{"role": "user", "content": "hi"}], **kw) as s:
        text = "".join([t async for t in s.text_stream])
        return text, await s.get_final_message()


async def outcome(*args, **kw):
    """('ok', text) for an answer, ('err', (status, code, message)) for a FakeAPIError, ('timeout', None)."""
    try:
        text, _ = await call(*args, **kw)
        return "ok", text
    except stubenv.FakeAPIError as e:
        return "err", (e.status_code, e.code, e.message)
    except TimeoutError:
        return "timeout", None


async def length_once_checks():
    """Task 9: control kind length_once maps through each fake SDK and each client to finish "length", once."""
    from ai_providers.clients.base import get_client
    from ai_providers.types import Prompt

    raw = {"openai": lambda r: r.choices[0].finish_reason, "gemini": lambda r: r.candidates[0].finish_reason,
           "claude": lambda r: r.stop_reason}
    want = {"openai": "length", "gemini": "MAX_TOKENS", "claude": "max_tokens"}
    models = {"openai": "gpt-4o-mini", "gemini": "gemini-2.5-flash", "claude": "claude-sonnet-5-6"}
    for p in ("openai", "gemini", "claude"):
        stubenv.set_fake_ai(**{p: "length_once"})
        text, r = await call(p)
        check(raw[p](r) == want[p] and text and text != stubenv.FAKE_REPLY and stubenv.FAKE_REPLY.startswith(text),
              f"length_once: {p} answers a cut-off reply with {want[p]}", (raw[p](r), text))
        text2, r2 = await call(p)
        check(raw[p](r2) != want[p] and text2 == stubenv.FAKE_REPLY,
              f"length_once: {p} second call is a normal reply (first matching call only)", (raw[p](r2), text2))
        stubenv.set_fake_ai(**{p: "length_once"})
        c = await get_client(p).complete(models[p], Prompt("sys", "hi", max_tokens=100))
        check(c.finish == "length" and c.text, f"length_once: the {p} client maps it to finish 'length'", c)
        stubenv.set_fake_ai(**{p: "length_once"})
        finals = [x async for x in get_client(p).stream(models[p], Prompt("sys", "hi", max_tokens=100))
                  if not isinstance(x, str)]
        check(finals and finals[-1].finish == "length", f"length_once: the {p} client stream ends with finish 'length'",
              finals)
    # the {"kind": ...} form is also consumed by its first call; "times" still counts when given
    stubenv.set_fake_ai(claude={"kind": "length_once"})
    got = [(await call("claude"))[1].stop_reason for _ in range(2)]
    check(got == ["max_tokens", "end_turn"], "length_once: {'kind': 'length_once'} applies once", got)
    stubenv.set_fake_ai(claude={"kind": "length_once", "times": 2})
    got = [(await call("claude"))[1].stop_reason for _ in range(3)]
    check(got == ["max_tokens", "max_tokens", "end_turn"], "length_once: times=2 applies twice", got)
    stubenv.clear_fake_ai()


async def kind_checks():
    stubenv.clear_fake_ai()
    for p in ("openai", "gemini", "claude"):
        kind, text = await outcome(p)
        check(kind == "ok" and text == stubenv.FAKE_REPLY, f"{p}: default reply", f"{kind} {text!r}")
        kind, text = await outcome(p, stream=True)
        check(kind == "ok" and text == stubenv.FAKE_REPLY, f"{p}: default stream joins to the reply", f"{kind} {text!r}")
        kind, text = await outcome(p, json_mode=True)
        check(kind == "ok" and json.loads(text).get("amount") == 2.5, f"{p}: json mode gives a transaction", f"{kind} {text!r}")

    # failure kinds -> status per provider (claude differs for billing and server)
    table = {
        "billing": {"openai": 402, "gemini": 402, "claude": 400},
        "auth": {"openai": 401, "gemini": 401, "claude": 401},
        "rate_limit": {"openai": 429, "gemini": 429, "claude": 429},
        "server": {"openai": 503, "gemini": 503, "claude": 529},
        "model_not_found": {"openai": 404, "gemini": 404, "claude": 404},
        "bad_request": {"openai": 400, "gemini": 400, "claude": 400},
        "echo_key": {"openai": 401, "gemini": 401, "claude": 401},
        "invalid_model": {"openai": 400, "gemini": 400, "claude": 400},
        "unsupported_param": {"openai": 400, "gemini": 400, "claude": 400},
        "unsupported_value": {"openai": 400, "gemini": 400, "claude": 400},
    }
    for kind_name, per in table.items():
        for p, status in per.items():
            stubenv.set_fake_ai(**{p: kind_name})
            for stream in (False, True):
                kind, info = await outcome(p, stream=stream)
                check(kind == "err" and info[0] == status, f"{p} {kind_name}{' (stream)' if stream else ''} -> {status}",
                      f"{kind} {info}")
    stubenv.set_fake_ai(openai="billing", claude="billing")
    kind, info = await outcome("openai")
    check(info == (402, "insufficient_quota", "You exceeded your current quota"), "openai billing is 402 insufficient_quota", info)
    kind, info = await outcome("claude")
    check(info == (400, None, "Your credit balance is too low to access the Anthropic API"), "claude billing message", info)
    stubenv.set_fake_ai(openai="bad_request")
    kind, info = await outcome("openai")
    check(info and info[2] == "invalid image", "bad_request message is 'invalid image'", info)
    # F1: the fake OpenAI chat endpoint refuses max_tokens like OpenAI's reasoning models do
    stubenv.clear_fake_ai()
    try:
        await openai.AsyncOpenAI().chat.completions.create(model="gpt-4o-mini", messages=[], max_tokens=5)
        check(False, "fake openai: max_tokens is refused (unsupported_parameter)", "no error")
    except stubenv.FakeAPIError as e:
        check(e.status_code == 400 and e.code == "unsupported_parameter" and e.param == "max_tokens",
              "fake openai: max_tokens is refused (unsupported_parameter)", (e.status_code, e.code, e.param))
    stubenv.set_fake_ai(openai="invalid_model")
    kind, info = await outcome("openai")
    check(kind == "err" and info[0] == 400 and info[1] is None and "Invalid model" in info[2],
          "invalid_model is a 400 with no code", info)
    stubenv.set_fake_ai(gemini="echo_key")
    kind, info = await outcome("gemini")
    check(info and info[2] == "Incorrect API key provided: sk-e2eSECRETabcdef123", "echo_key message carries the fake key", info)
    stubenv.set_fake_ai(gemini="timeout", openai="timeout", claude="timeout")
    for p in ("openai", "gemini", "claude"):
        kind, _ = await outcome(p)
        check(kind == "timeout", f"{p} timeout raises TimeoutError", kind)

    # one provider failing leaves the others alone
    stubenv.set_fake_ai(claude="server")
    kind, _ = await outcome("openai")
    check(kind == "ok", "a failing claude does not affect openai")

    # odd successful answers
    stubenv.set_fake_ai(claude="refusal")
    _, r = await call("claude")
    check(r.stop_reason == "refusal", "claude refusal has stop_reason 'refusal'", r.stop_reason)
    for p in ("openai", "gemini", "claude"):
        stubenv.set_fake_ai(**{p: "empty"})
        kind, text = await outcome(p)
        check(kind == "ok" and text == "", f"{p} empty answer", f"{kind} {text!r}")
        stubenv.set_fake_ai(**{p: "bad_json"})
        kind, text = await outcome(p, json_mode=True)
        check(kind == "ok" and text == "not json", f"{p} bad_json answer", f"{kind} {text!r}")

    # fail_mid_stream: one chunk, then a 503; a non-streaming call is unaffected
    for p in ("openai", "gemini", "claude"):
        stubenv.set_fake_ai(**{p: "fail_mid_stream"})
        got = []
        try:
            if p == "openai":
                r = await openai.AsyncOpenAI().chat.completions.create(model="m", messages=[], stream=True)
                async for ch in r:
                    got.append(ch.choices[0].delta.content)
            elif p == "gemini":
                r = await genai.Client().aio.models.generate_content_stream(model="m", contents="hi")
                async for ch in r:
                    got.append(ch.text)
            else:
                async with anthropic.AsyncAnthropic().beta.messages.stream(model="m", max_tokens=5, messages=[]) as s:
                    async for t in s.text_stream:
                        got.append(t)
            check(False, f"{p} fail_mid_stream raises after the first chunk", f"no error, chunks={got}")
        except stubenv.FakeAPIError as e:
            check(len(got) == 1 and e.status_code == 503, f"{p} fail_mid_stream: one chunk then 503", f"{got} {e.status_code}")
        kind, text = await outcome(p)
        check(kind == "ok" and text == stubenv.FAKE_REPLY, f"{p} fail_mid_stream leaves non-streaming calls alone")

    # length_once: a cut-off reply with each SDK's own length signal, on the first matching call only
    await length_once_checks()

    # usage and finish metadata
    stubenv.clear_fake_ai()
    _, r = await call("openai")
    check((r.usage.prompt_tokens, r.usage.completion_tokens, r.usage.total_tokens) == (10, 5, 15), "openai usage 10/5/15")
    _, r = await call("gemini")
    check((r.usage_metadata.prompt_token_count, r.usage_metadata.candidates_token_count) == (10, 5)
          and r.candidates[0].finish_reason == "STOP", "gemini usage 10/5 and finish_reason STOP")
    _, r = await call("claude", stream=True)
    check((r.usage.input_tokens, r.usage.output_tokens, r.stop_reason) == (10, 5, "end_turn"),
          "claude stream final message usage and stop_reason")

    # openai audio transcription
    r = await openai.AsyncOpenAI().audio.transcriptions.create(model="whisper-1", file=("a.m4a", b"x"))
    check(bool(r.text), "openai audio transcription answers")
    stubenv.set_fake_ai(openai="rate_limit")
    try:
        await openai.AsyncOpenAI().audio.transcriptions.create(model="whisper-1", file=("a.m4a", b"x"))
        check(False, "openai audio honours failure kinds", "no error")
    except stubenv.FakeAPIError as e:
        check(e.status_code == 429, "openai audio honours failure kinds", e.status_code)
    stubenv.clear_fake_ai()


def resolution_checks():
    """Task 2: feature catalogue and setting resolution (environment and built-in). Pure Python.

    Restores the settings module's env snapshot, parsed-unit cache and panel cache afterwards.
    """
    from ai_providers import settings

    saved = (settings._env, dict(settings._env_units), settings._panel)
    try:
        _resolution_checks()
    finally:
        settings._env, settings._panel = saved[0], saved[2]
        settings._env_units.clear()
        settings._env_units.update(saved[1])


def _resolution_checks():
    import logging

    from ai_providers import features, settings
    from ai_providers.types import FeatureSetting, Target
    from ai_usage_models import AIFeatureType

    settings.set_panel_cache({})
    T = Target

    # catalogue
    check(features.PROVIDERS == ("openai", "gemini", "claude"), "catalogue: provider ids")
    check(set(features.FEATURES) == {
        "chat", "chat_advanced", "insight_weekly", "insight_monthly", "insight_translation", "insight_custom",
        "budget_suggestion", "budget_auto_create", "transaction_text", "transaction_image", "transaction_audio"},
        "catalogue: feature keys", sorted(features.FEATURES))
    cust = features.FEATURES["insight_custom"]
    check(cust.label == "Custom insight" and cust.allowed == features.PROVIDERS
          and cust.default == T("claude", "claude-sonnet-5-6"),
          "catalogue: insight_custom is 'Custom insight', all providers, built-in claude-sonnet-5-6", cust)
    adv = features.FEATURES["chat_advanced"]
    check(adv.label == "Advanced chat" and adv.allowed == features.PROVIDERS
          and adv.default == T("claude", "claude-sonnet-5-6"),
          "catalogue: chat_advanced is 'Advanced chat', all providers, built-in claude-sonnet-5-6", adv)
    check(features.KNOWN_MODELS == {
        "openai": ["gpt-4o-mini", "gpt-4o"],
        "gemini": ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.5-pro"],
        "claude": ["claude-sonnet-5-6", "claude-haiku-5-5", "claude-opus-5-6", "claude-sonnet-5-5",
                   "claude-opus-5-5"]}, "catalogue: known models",
        features.KNOWN_MODELS)
    # the built-in defaults name the models Google serves for 2.5 flash / 2.5 pro from 2026-12-01 (owner, 2026-11-24)
    check(features._MODEL_FALLBACK["gemini"] == "gemini-3.5-flash-lite"
          and features.FEATURES["chat"].default == T("gemini", "gemini-3.5-flash-lite")
          and features.FEATURES["insight_translation"].default == T("gemini", "gemini-3.8-flash"),
          "catalogue: built-in gemini defaults are 3.5 flash-lite / 3.8 flash")
    # F1: known models per feature: voice input on OpenAI offers only the speech-to-text models, nothing else does
    km = {k: features.known_models(k) for k in features.FEATURES}
    audio_models = ["gpt-transcribe", "whisper-1", "gpt-4o-mini-transcribe", "gpt-4o-transcribe"]
    check(km["transaction_audio"] == {"openai": audio_models,
                                      "gemini": ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash",
                                                 "gemini-2.5-pro"]},
          "known_models_per_feature: audio offers the speech-to-text models on openai, the gemini models on gemini",
          km["transaction_audio"])
    check(all(m == {p: features.KNOWN_MODELS[p] for p in features.FEATURES[k].allowed}
              for k, m in km.items() if k != "transaction_audio")
          and not any(a in ms for k, m in km.items() if k != "transaction_audio" for ms in m.values() for a in audio_models),
          "known_models_per_feature: other features offer their allowed providers' models, never speech-to-text", km)
    km["chat"]["openai"].append("x")
    check("x" not in features.known_models("chat")["openai"], "known_models_per_feature: returns a copy")
    check(all("claude" in s.allowed for k, s in features.FEATURES.items() if k != "transaction_audio")
          and "claude" not in features.FEATURES["transaction_audio"].allowed
          and all(s.key == k for k, s in features.FEATURES.items()), "catalogue: claude allowed except audio")
    usage = {k: s.usage_type for k, s in features.FEATURES.items()}
    check(usage == {
        "chat": AIFeatureType.CHAT, "chat_advanced": AIFeatureType.CHAT, "insight_weekly": AIFeatureType.WEEKLY_INSIGHT,
        "insight_monthly": AIFeatureType.MONTHLY_INSIGHT, "insight_translation": AIFeatureType.TRANSLATION,
        "insight_custom": AIFeatureType.CUSTOM_INSIGHT,
        "budget_suggestion": AIFeatureType.BUDGET_SUGGESTION, "budget_auto_create": AIFeatureType.BUDGET_AUTO_CREATE,
        "transaction_text": AIFeatureType.TRANSACTION_TEXT_EXTRACTION,
        "transaction_image": AIFeatureType.TRANSACTION_IMAGE_EXTRACTION,
        "transaction_audio": AIFeatureType.TRANSACTION_AUDIO_TRANSCRIPTION}, "catalogue: usage types", usage)
    check(features.CLAUDE_EFFORT == {
        "chat": "low", "chat_advanced": "low", "transaction_text": "low", "transaction_image": "low", "budget_suggestion": "low",
        "budget_auto_create": "low", "insight_weekly": "medium", "insight_monthly": "medium",
        "insight_translation": "medium", "insight_custom": "medium"}, "catalogue: claude effort", features.CLAUDE_EFFORT)
    dm = lambda f, p, env=None: features.default_model(f, p, {} if env is None else env)  # noqa: E731
    check(dm("transaction_image", "openai") == "gpt-4o"
          and dm("transaction_audio", "openai") == "whisper-1"
          and dm("transaction_audio", "gemini") == "gemini-3.5-flash-lite"
          and dm("chat", "openai") == "gpt-4o-mini"
          and dm("chat", "gemini") == "gemini-3.5-flash-lite"
          and dm("chat", "claude") == "claude-sonnet-5-6",
          "catalogue: default_model per provider and exceptions")
    env = {"OPENAI_MODEL": "gpt-4o", "GEMINI_MODEL": "gemini-2.5-pro", "CLAUDE_MODEL": "claude-haiku-5-5"}
    check(dm("chat", "openai", env) == "gpt-4o" and dm("chat", "gemini", env) == "gemini-2.5-pro"
          and dm("chat", "claude", env) == "claude-haiku-5-5"
          and dm("transaction_audio", "gemini", env) == "gemini-2.5-pro"
          and dm("transaction_audio", "openai", env) == "whisper-1"
          and dm("transaction_image", "openai", {"OPENAI_MODEL": "x"}) == "gpt-4o",
          "catalogue: default_model honours OPENAI/GEMINI/CLAUDE_MODEL except the fixed exceptions")

    # env parsing
    s = settings.parse_env("chat", {"AI_CHAT_PROVIDER": "claude"})
    check(s == FeatureSetting(T("claude", "claude-sonnet-5-6"), None, "server"), "env_unit", s)
    check(settings.parse_env("chat", {"AI_CHAT_MODEL": "claude-haiku-5-5"}) is None,
          "env_model_without_provider_ignored")
    s = settings.parse_env("chat", {"AI_CHAT_PROVIDER": "claude", "AI_CHAT_MODEL": "claude-haiku-5-5"})
    check(s is not None and s.main == T("claude", "claude-haiku-5-5"), "env: model override", s)
    s = settings.parse_env("chat", {"AI_CHAT_PROVIDER": "openai", "AI_CHAT_BACKUPS": "none"})
    check(s is not None and s.backups == (), "env_backups_none", s)
    s = settings.parse_env("chat", {"AI_CHAT_PROVIDER": "openai", "AI_CHAT_BACKUPS": "gemini:gemini-2.5-pro,claude"})
    check(s is not None and s.backups == (T("gemini", "gemini-2.5-pro"), T("claude", "claude-sonnet-5-6")),
          "env_backups_list", s)

    class Capture(logging.Handler):
        def __init__(self):
            super().__init__()
            self.records = []

        def emit(self, record):
            self.records.append(record)

    cap = Capture()
    logging.getLogger().addHandler(cap)
    try:
        s = settings.parse_env("transaction_audio", {"AI_TRANSACTION_AUDIO_PROVIDER": "claude"})
        warned = [r for r in cap.records if r.levelno == logging.WARNING]
        check(s is None and warned, "env_claude_audio_rejected", f"{s} {len(warned)} warnings")
    finally:
        logging.getLogger().removeHandler(cap)
    # F6: a backups list that parses to nothing is invalid (logged, the unit ignored), not "no backups"
    for raw in (",", " , ,", ",,"):
        cap = Capture()
        logging.getLogger().addHandler(cap)
        try:
            s = settings.parse_env("chat", {"AI_CHAT_PROVIDER": "openai", "AI_CHAT_BACKUPS": raw})
            warned = [r for r in cap.records if r.levelno == logging.WARNING and "AI_CHAT_" in r.getMessage()]
        finally:
            logging.getLogger().removeHandler(cap)
        check(s is None and warned, f"env_backups_empty_list_ignored: AI_CHAT_BACKUPS={raw!r} is invalid and logged",
              f"{s} {[r.getMessage() for r in warned]}")
    s = settings.parse_env("chat", {"AI_CHAT_PROVIDER": "openai", "AI_CHAT_BACKUPS": "gemini,"})
    check(s is not None and s.backups == (T("gemini", "gemini-3.5-flash-lite"),),
          "env_backups: a trailing comma after a real entry is still fine", s)
    check(settings.parse_env("chat", {"AI_CHAT_PROVIDER": "bogus"}) is None, "env: unknown provider skipped")
    check(settings.parse_env("chat", {}) is None, "env: nothing set gives None")

    # built-in defaults through resolve (empty environment snapshot, no panel rows)
    settings.reload_env({})
    expected = {
        "chat": ("gemini", "gemini-3.5-flash-lite"), "chat_advanced": ("claude", "claude-sonnet-5-6"),
        "insight_weekly": ("gemini", "gemini-3.5-flash-lite"),
        "insight_monthly": ("gemini", "gemini-3.5-flash-lite"), "insight_translation": ("gemini", "gemini-3.8-flash"),
        "budget_suggestion": ("openai", "gpt-4o-mini"), "budget_auto_create": ("openai", "gpt-4o-mini"),
        "transaction_text": ("openai", "gpt-4o-mini"), "transaction_image": ("openai", "gpt-4o"),
        "transaction_audio": ("openai", "whisper-1")}
    got = {k: settings.resolve(k) for k in features.FEATURES}
    check(all(got[k] == FeatureSetting(T(*v), None, "default") for k, v in expected.items()),
          "builtin_defaults", got)
    # resolution order: env beats built-in, panel beats env
    settings.reload_env({"AI_CHAT_PROVIDER": "claude"})
    r = settings.resolve("chat")
    check(r.main == T("claude", "claude-sonnet-5-6") and r.source == "server", "resolve: env beats built-in", r)
    panel = FeatureSetting(T("openai", "gpt-4o"), (), "panel")
    settings.set_panel_cache({"chat": panel})
    check(settings.resolve("chat") == panel and settings.resolve("insight_weekly").source == "default",
          "resolve: panel beats env, other features untouched")
    settings.set_panel_cache({})
    settings.reload_env({})

    # R5: chat and the insights follow GEMINI_MODEL / OPENAI_MODEL; the other built-ins are literal
    settings.reload_env({"GEMINI_MODEL": "gemini-2.5-pro", "OPENAI_MODEL": "gpt-4o"})
    check(all(settings.resolve(k).main == T("gemini", "gemini-2.5-pro") and settings.resolve(k).source == "default"
              for k in ("chat", "insight_weekly", "insight_monthly")),
          "builtin: chat and insights honour GEMINI_MODEL", settings.resolve("chat"))
    check(settings.resolve("budget_suggestion").main == T("openai", "gpt-4o-mini")
          and settings.resolve("budget_auto_create").main == T("openai", "gpt-4o-mini")
          and settings.resolve("transaction_text").main == T("openai", "gpt-4o-mini")
          and settings.resolve("transaction_image").main == T("openai", "gpt-4o")
          and settings.resolve("transaction_audio").main == T("openai", "whisper-1")
          and settings.resolve("insight_translation").main == T("gemini", "gemini-3.8-flash"),
          "builtin: other features keep literal models even with OPENAI_MODEL set")
    settings.reload_env({"CLAUDE_MODEL": "claude-haiku-5-5"})
    check(settings.resolve("chat_advanced").main == T("claude", "claude-sonnet-5-6")
          and settings.chain("chat_advanced", lambda p: True) == [
              T("claude", "claude-sonnet-5-6"), T("openai", "gpt-4o-mini"), T("gemini", "gemini-3.5-flash-lite")],
          "builtin: chat_advanced stays claude-sonnet-5-6 with CLAUDE_MODEL set; default backups are the other providers",
          settings.chain("chat_advanced", lambda p: True))
    settings.reload_env({"OPENAI_MODEL": "gpt-4o"})
    check(settings.resolve("budget_suggestion").main.model == "gpt-4o-mini"
          and settings.resolve("chat").main == T("gemini", "gemini-3.5-flash-lite"),
          "builtin: OPENAI_MODEL does not change budget_suggestion; chat stays on the gemini default")
    c = settings.chain("chat", lambda p: p == "openai")
    check(c == [T("gemini", "gemini-3.5-flash-lite"), T("openai", "gpt-4o")], "chain: default backup picks up OPENAI_MODEL", c)

    # the environment is read lazily, after import: no snapshot yet, then AI_CHAT_PROVIDER appears in os.environ
    old = {k: os.environ.get(k) for k in ("AI_CHAT_PROVIDER", "OPENAI_API_KEY")}
    settings._env = None
    settings._env_units.clear()
    os.environ["AI_CHAT_PROVIDER"] = "claude"
    os.environ["OPENAI_API_KEY"] = "sk-e2eLAZYsnapshot123456"
    try:
        r = settings.resolve("chat")
        check(r.main.provider == "claude" and r.source == "server", "env snapshot is taken lazily on first use", r)
        check(settings._env is not None and not any("KEY" in k for k in settings._env)
              and all(k.startswith("AI_") or k.endswith("_MODEL") for k in settings._env),
              "env snapshot keeps only AI_* and *_MODEL keys (no API keys)", sorted(settings._env or {}))
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    settings.reload_env({})

    # an invalid env unit warns once per snapshot, not on every resolve
    class Count(logging.Handler):
        def __init__(self):
            super().__init__()
            self.n = 0

        def emit(self, record):
            if record.levelno == logging.WARNING:
                self.n += 1

    cnt = Count()
    logging.getLogger().addHandler(cnt)
    try:
        settings.reload_env({"AI_CHAT_PROVIDER": "bogus"})
        for _ in range(3):
            r = settings.resolve("chat")
        check(cnt.n == 1 and r.source == "default", "invalid env unit warns once per snapshot", f"{cnt.n} {r}")
        settings.reload_env({"AI_CHAT_PROVIDER": "bogus"})
        settings.resolve("chat")
        check(cnt.n == 2, "reload_env re-parses (and warns again)", cnt.n)
    finally:
        logging.getLogger().removeHandler(cnt)
    settings.set_panel_cache({})
    settings.reload_env({})

    # chains
    d = settings.resolve("chat")
    c = settings.chain("chat", lambda p: p != "claude")
    check(c == [T("gemini", "gemini-3.5-flash-lite"), T("openai", "gpt-4o-mini")], "chain_default_backups", c)
    c = settings.chain("chat", lambda p: True)
    check(c == [T("gemini", "gemini-3.5-flash-lite"), T("openai", "gpt-4o-mini"), T("claude", "claude-sonnet-5-6")],
          "chain: every provider configured appends claude", c)
    c = settings.chain("transaction_audio", lambda p: True)
    check(c == [T("openai", "whisper-1"), T("gemini", "gemini-3.5-flash-lite")], "chain: audio never gets claude", c)
    settings.set_panel_cache({"chat": FeatureSetting(d.main, (), "panel")})
    c = settings.chain("chat", lambda p: True)
    check(c == [T("gemini", "gemini-3.5-flash-lite")], "chain_no_backups", c)
    settings.set_panel_cache({"chat": FeatureSetting(d.main, (T("claude", "claude-haiku-5-5"),), "panel")})
    c = settings.chain("chat", lambda p: False)
    check(c == [d.main, T("claude", "claude-haiku-5-5")], "chain: explicit backups kept even if unconfigured", c)
    settings.set_panel_cache({})

    # validation
    ok = FeatureSetting(T("openai", "gpt-4o-mini"), (T("gemini", "gemini-2.5-flash"),), "panel")
    check(settings.validate("chat", ok) == [], "validate: a good setting has no errors", settings.validate("chat", ok))
    dup_main = FeatureSetting(T("openai", "gpt-4o-mini"), (T("openai", "gpt-4o-mini"),), "panel")
    e = settings.validate("chat", dup_main)
    check(len(e) == 1, "validate_duplicates: backup equal to main", e)
    dup_backup = FeatureSetting(T("openai", "gpt-4o-mini"),
                                (T("gemini", "gemini-2.5-flash"), T("gemini", "gemini-2.5-flash")), "panel")
    e = settings.validate("chat", dup_backup)
    check(len(e) == 1, "validate_duplicates: repeated backup", e)
    e = settings.validate("chat", FeatureSetting(T("nope", "x"), None, "panel"))
    check(len(e) == 1, "validate: unknown provider", e)
    e = settings.validate("transaction_audio", FeatureSetting(T("claude", "claude-sonnet-5-6"), None, "panel"))
    check(len(e) == 1, "validate: provider not allowed for the feature", e)
    e = settings.validate("chat", FeatureSetting(T("openai", ""), None, "panel"))
    check(len(e) == 1, "validate: empty model", e)
    e = settings.validate("transaction_audio", FeatureSetting(T("openai", "whisper-1"), (T("claude", "claude-haiku-5-5"),), "panel"))
    check(len(e) == 1, "validate: backup provider not allowed", e)

    # F1: OpenAI speech-to-text models only for voice input, and voice input on OpenAI only with one of them
    V = lambda f, main, *backups: settings.validate(f, FeatureSetting(T(*main), tuple(T(*b) for b in backups), "panel"))  # noqa: E731
    for model in ("gpt-transcribe", "whisper-1", "Whisper-2", "gpt-4o-mini-transcribe", "gpt-4o-transcribe"):
        e = V("chat", ("openai", model))
        check(len(e) == 1 and "voice input" in e[0], f"validate_audio_model_elsewhere: chat main openai {model} rejected", e)
    e = V("budget_suggestion", ("gemini", "gemini-2.5-flash"), ("openai", "whisper-1"))
    check(len(e) == 1 and e[0].startswith("backup 1"), "validate_audio_model_elsewhere: a whisper backup is rejected too", e)
    for model in ("gpt-4o-mini", "gpt-4o", "o4-mini"):
        e = V("transaction_audio", ("openai", model))
        check(len(e) == 1 and "speech-to-text" in e[0], f"validate_audio_needs_stt: audio main openai {model} rejected", e)
    e = V("transaction_audio", ("gemini", "gemini-2.5-flash"), ("openai", "gpt-4o"))
    check(len(e) == 1 and e[0].startswith("backup 1"), "validate_audio_needs_stt: an openai chat model as audio backup is rejected", e)
    for main in (("openai", "whisper-1"), ("openai", "gpt-4o-transcribe"), ("openai", "gpt-4o-mini-transcribe"),
                 ("gemini", "gemini-2.5-flash"), ("gemini", "gemini-live-whatever")):
        e = V("transaction_audio", main)
        check(e == [], f"validate_audio_ok: audio main {main[0]} {main[1]} is accepted", e)
    check(V("chat", ("openai", "gpt-5-mini")) == [] and V("chat", ("gemini", "gemini-2.5-pro")) == [],
          "validate: ordinary chat models (typed under Other) are still accepted")

    # F7: a model name that looks like an API key is rejected, and the message does not repeat it
    for secret in ("sk-proj-abcdef1234567890", "sk-ant-api03-abcdefgh", "AIzaSyAbcdefghijk123"):
        e = V("chat", ("openai", secret))
        check(len(e) == 1 and "API key" in e[0] and secret not in " ".join(e),
              f"validate_key_like_model: {secret[:6]}... rejected without echoing it", e)
        e = V("chat", ("gemini", "gemini-2.5-flash"), ("openai", secret), ("openai", secret))
        check(e and all(secret not in m for m in e) and any("API key" in m for m in e),
              f"validate_key_like_model: {secret[:6]}... as a repeated backup never appears in a message", e)
    s = settings.parse_env("chat", {"AI_CHAT_PROVIDER": "openai", "AI_CHAT_MODEL": "sk-proj-abcdef1234567890"})
    check(s is None, "validate_key_like_model: an env model that looks like a key is ignored", s)


def migration_checks():
    """Task 3: the Alembic revision created the tables/columns and relaxed the insights CHECK."""
    import psycopg

    dsn = os.environ["DATABASE_URL"]
    try:
        with psycopg.connect(dsn) as conn:  # not autocommit: everything below is rolled back
            have = {r[0] for r in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}
            cols = {r[0] for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'ai_usage'")}
            ok = {"ai_feature_settings", "ai_provider_status"} <= have and "fallback_from" in cols
            check(ok, "migration_applied: new tables and ai_usage.fallback_from exist", f"{sorted(have)} {sorted(cols)}")
            try:
                conn.execute("INSERT INTO users (id, name, email, password) VALUES ('t3-user','t','t3@x.test','x')")
                conn.execute("INSERT INTO books (id, kind, person_id) VALUES ('t3-book','personal','t3-user')")
                conn.execute("INSERT INTO insights (id, book_id, insight_type, ai_provider, content) "
                             "VALUES ('t3-ins','t3-book','weekly','claude','hello')")
                check(True, "migration_applied: insights accept ai_provider='claude'")
            except Exception as e:  # noqa: BLE001
                check(False, "migration_applied: insights accept ai_provider='claude'", repr(e))
            conn.rollback()
            for provider, expect_ok in (("claude", True), ("bogus", False)):
                try:
                    conn.execute("INSERT INTO users (id, name, email, password) VALUES ('t3-user','t','t3@x.test','x')")
                    conn.execute("INSERT INTO ai_usage (id, user_id, feature_type, provider, model_name, fallback_from) "
                                 "VALUES ('t3-use','t3-user','chat','openai','m', %s)", (provider,))
                    got = True
                except Exception:  # noqa: BLE001
                    got = False
                check(got == expect_ok, f"migration_applied: ai_usage.fallback_from {provider!r} {'accepted' if expect_ok else 'rejected'}")
                conn.rollback()
            # AI cost fix (migration e5b7c3a9d2f6): the cost detail columns, with defaults for older rows
            detail = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
                "SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns "
                "WHERE table_name = 'ai_usage' AND column_name = ANY(%s)",
                (["served_model", "cached_input_tokens", "cache_write_tokens", "audio_input_tokens", "audio_seconds",
                  "cost_estimated", "outcome"],))}
            check(detail.get("served_model", ("",))[0] == "text" and detail.get("outcome", ("",))[0] == "text"
                  and detail.get("audio_seconds", ("",))[0] == "double precision"
                  and all(detail.get(c_, ("", "", ""))[:2] == ("integer", "NO")
                          for c_ in ("cached_input_tokens", "cache_write_tokens", "audio_input_tokens"))
                  and detail.get("cost_estimated", ("", ""))[:2] == ("boolean", "NO"),
                  "migration_applied: ai_usage cost detail columns (served_model, cached/cache-write/audio tokens, "
                  "audio_seconds, cost_estimated, outcome)", detail)
            conn.execute("INSERT INTO users (id, name, email, password) VALUES ('t3-user','t','t3@x.test','x')")
            conn.execute("INSERT INTO ai_usage (id, user_id, feature_type, provider, model_name) "
                         "VALUES ('t3-old','t3-user','chat','openai','m')")
            row = conn.execute("SELECT cached_input_tokens, cache_write_tokens, audio_input_tokens, cost_estimated, "
                               "outcome, served_model, audio_seconds FROM ai_usage WHERE id = 't3-old'").fetchone()
            check(tuple(row) == (0, 0, 0, False, None, None, None),
                  "migration_applied: a row written without the detail columns (older code) gets the defaults", row)
            for outcome, expect_ok in (("rejected", True), ("cancelled", True), ("used", True), ("lost", False)):
                try:
                    with conn.transaction():
                        conn.execute("INSERT INTO ai_usage (id, user_id, feature_type, provider, model_name, outcome) "
                                     "VALUES ('t3-o','t3-user','chat','openai','m', %s)", (outcome,))
                        raise RuntimeError("roll back")
                except RuntimeError:
                    got = True
                except Exception:  # noqa: BLE001
                    got = False
                check(got == expect_ok,
                      f"migration_applied: ai_usage.outcome {outcome!r} {'accepted' if expect_ok else 'rejected'}")
            conn.rollback()
    except Exception as e:  # noqa: BLE001
        check(False, "migration_applied", repr(e))


async def panel_checks():
    """Task 3: the admin-panel layer (database rows -> cache -> resolve). Restores the panel cache and rows."""
    from ai_providers import settings
    from ai_providers.types import FeatureSetting, Target
    from sql import ai_settings

    T = Target
    saved_env = (settings._env, dict(settings._env_units), settings._panel)
    try:
        settings.set_panel_cache({})
        settings.reload_env({"AI_CHAT_PROVIDER": "claude"})
        await settings.clear_panel("chat")
        await settings.save_panel("chat", FeatureSetting(T("openai", "gpt-4o"), (), "panel"), "t@x")
        r = settings.resolve("chat")
        check(r.main == T("openai", "gpt-4o") and r.backups == () and r.source == "panel",
              "panel_wins_over_env", r)
        rows = await ai_settings.list_feature_settings()
        row = next((x for x in rows if x["feature"] == "chat"), None)
        check(row is not None and row["main_provider"] == "openai" and row["updated_by"] == "t@x"
              and row["backups"] == [], "panel: save_panel upserts the row", row)

        await settings.clear_panel("chat")
        r = settings.resolve("chat")
        check(r.source == "server" and r.main.provider == "claude", "clear_panel_falls_back_to_env", r)
        check(not any(x["feature"] == "chat" for x in await ai_settings.list_feature_settings()),
              "panel: clear_panel deletes the row")

        # None (default backups) and () (no backups) and a list stay distinct through save and reload
        for backups in (None, (), (T("gemini", "gemini-2.5-pro"),)):
            await settings.save_panel("chat", FeatureSetting(T("openai", "gpt-4o"), backups, "panel"), "t@x")
            settings.set_panel_cache({})
            await settings.load_panel()
            got = settings.resolve("chat")
            check(got.source == "panel" and got.backups == backups, f"backups_null_vs_empty_roundtrip: {backups!r}", got)

        # save_panel validates and leaves the previous setting alone
        try:
            await settings.save_panel("chat", FeatureSetting(T("openai", "gpt-4o"), (T("openai", "gpt-4o"),), "panel"), "t@x")
            check(False, "panel: invalid setting raises ValueError", "no error")
        except ValueError as e:
            check(isinstance(e.args[0], list) and len(e.args[0]) == 1, "panel: invalid setting raises ValueError(list)", e.args)
        check(settings.resolve("chat").backups == (T("gemini", "gemini-2.5-pro"),),
              "panel: a rejected save keeps the previous setting")

        # load_panel skips (and logs) invalid rows
        await ai_settings.upsert_feature_setting("transaction_audio", "claude", "claude-sonnet-5-6", None, "t@x")
        await ai_settings.upsert_feature_setting("chat", "openai", "gpt-4o", [{"provider": "bogus", "model": "x"}], "t@x")
        settings.set_panel_cache({})
        await settings.load_panel()
        check("transaction_audio" not in settings._panel and settings.resolve("transaction_audio").source != "panel",
              "panel: load_panel skips a row that fails validation")
        check(settings.resolve("chat").source != "panel", "panel: load_panel skips a row with a bad backup")
        await settings.clear_panel("transaction_audio")
        await settings.clear_panel("chat")

        # warnings
        s = FeatureSetting(T("claude", "claude-sonnet-5-6"), None, "panel")
        w = settings.setting_warnings(s, lambda p: p != "claude")
        check(len(w) == 1 and "claude" in w[0].lower(), "setting_warnings: unconfigured main warns", w)
        check(settings.setting_warnings(s, lambda p: True) == [], "setting_warnings: configured main is clean")

        # provider status rows
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        from sql.db import execute as _execute
        from sql.tables import ai_provider_status as _status_table
        await _execute(_status_table.delete())  # a clean slate: the stub server's own runs leave status rows behind
        await ai_settings.record_provider_error("claude", "boom", now)
        await ai_settings.record_provider_success("claude", now)
        await ai_settings.record_provider_success("gemini", now)
        st = await ai_settings.get_provider_status()
        check(st["claude"]["last_error"] == "boom" and st["claude"]["last_success_at"] is not None
              and st["gemini"]["last_error"] is None and st["gemini"]["last_success_at"] is not None,
              "status: error and success are stored independently per provider", st)
        await ai_settings.record_provider_success("openai", now)
        check(await ai_settings.delete_feature_setting("nope") is False, "delete_feature_setting: false when absent")

        # the refresh loop is an asyncio task that picks up changes made behind the cache's back
        settings.set_panel_cache({})
        await ai_settings.upsert_feature_setting("chat", "openai", "gpt-4o", None, "t@x")
        task = settings.start_refresh_loop(interval=0.2)
        try:
            await asyncio.sleep(0.8)
            check(settings.resolve("chat").source == "panel", "panel: refresh loop reloads the cache")
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    finally:
        async def cleanup():
            for f in ("chat", "transaction_audio"):
                await ai_settings.delete_feature_setting(f)
            from sql.db import execute
            from sql.tables import ai_provider_status
            await execute(ai_provider_status.delete())
        try:
            await cleanup()
        finally:
            settings._env, settings._panel = saved_env[0], saved_env[2]
            settings._env_units.clear()
            settings._env_units.update(saved_env[1])


def error_checks():
    """Task 4: error classification, redaction and the insights wrappers. Pure Python."""
    import httpx

    from ai_providers import errors
    from ai_providers.errors import AllProvidersFailed, ProviderFailure, classify, redact

    # each fake failure kind maps to its failure kind (claude differs for billing and server statuses)
    stubenv.clear_fake_ai()
    expected = {"billing": "billing", "auth": "auth", "rate_limit": "rate_limit", "server": "server",
                "model_not_found": "model_not_found", "echo_key": "auth", "bad_request": None}
    for kind_name, want in expected.items():
        for p in ("openai", "gemini", "claude"):
            try:
                stubenv._raise_for(p, kind_name)
                got = "no error raised"
            except stubenv.FakeAPIError as e:
                f = classify(e, p, "m")
                got = None if f is None else f.kind
                if f is not None and (f.provider, f.model) != (p, "m"):
                    got = f"wrong target {f.provider}/{f.model}"
            check(got == want, f"classify_table: {p} {kind_name} -> {want}", got)
    check(classify(TimeoutError(), "openai", "m").kind == "timeout", "classify_table: TimeoutError -> timeout")
    check(classify(asyncio.TimeoutError(), "openai", "m").kind == "timeout", "classify_table: asyncio.TimeoutError -> timeout")
    check(classify(ValueError("x"), "openai", "m") is None, "classify_table: ValueError -> None")
    check(classify(Exception("boom"), "openai", "m") is None, "classify_table: plain Exception -> None")
    check(classify(stubenv.FakeAPIError(422, None, "unprocessable"), "openai", "m") is None, "classify_table: 422 -> None")

    # SDK timeout / connection errors (all three SDKs) and httpx network errors are timeouts
    req = httpx.Request("POST", "http://x.test")
    sdk = [openai.APITimeoutError(request=req), openai.APIConnectionError(request=req),
           anthropic.APITimeoutError(request=req), anthropic.APIConnectionError(request=req),
           httpx.ReadTimeout("t"), httpx.ConnectError("c")]
    got = [getattr(classify(e, "x", "m"), "kind", None) for e in sdk]
    check(got == ["timeout"] * len(sdk), "classify_sdk_timeouts: openai/anthropic/httpx network errors -> timeout", got)

    # real SDK status errors
    resp = httpx.Response(429, request=req)
    check(classify(openai.RateLimitError("slow down", response=resp, body=None), "openai", "m").kind == "rate_limit",
          "classify_sdk_status: openai.RateLimitError -> rate_limit")
    resp = httpx.Response(401, request=req)
    check(classify(anthropic.AuthenticationError("bad key", response=resp, body=None), "claude", "m").kind == "auth",
          "classify_sdk_status: anthropic.AuthenticationError -> auth")
    resp = httpx.Response(529, request=req)
    check(classify(anthropic.APIStatusError("overloaded", response=resp, body=None), "claude", "m").kind == "server",
          "classify_sdk_status: anthropic 529 -> server")
    from google.genai import errors as genai_errors
    e = genai_errors.ClientError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    check(classify(e, "gemini", "m").kind == "rate_limit", "classify_sdk_status: genai 429 RESOURCE_EXHAUSTED -> rate_limit")
    e = genai_errors.ServerError(503, {"error": {"code": 503, "message": "down", "status": "UNAVAILABLE"}})
    check(classify(e, "gemini", "m").kind == "server", "classify_sdk_status: genai 503 -> server")

    # billing is recognised before the generic 400 rule and before rate_limit
    f = classify(stubenv.FakeAPIError(400, None, "Your credit balance is too low to access the Anthropic API."), "claude", "m")
    check(f is not None and f.kind == "billing", "classify_claude_billing_400", f)
    f = classify(stubenv.FakeAPIError(429, "insufficient_quota", "You exceeded your current quota"), "openai", "m")
    check(f is not None and f.kind == "billing", "classify: openai 429 insufficient_quota is billing, not rate_limit", f)
    f = classify(stubenv.FakeAPIError(429, "credit_balance_exhausted", "You have no credits remaining. Add credits to "
                                      "continue using the API."), "openai", "m")
    check(f is not None and f.kind == "billing", "classify: openai 429 credit_balance_exhausted is billing, not rate_limit", f)
    f = classify(stubenv.FakeAPIError(402, "RESOURCE_EXHAUSTED", "prepayment credits are depleted"), "gemini", "m")
    check(f is not None and f.kind == "billing", "classify: gemini 402 RESOURCE_EXHAUSTED is billing", f)
    f = classify(stubenv.FakeAPIError(400, None, "The model `gpt-5x` does not exist"), "openai", "gpt-5x")
    check(f is not None and f.kind == "model_not_found", "classify: 400 'model ... does not exist' -> model_not_found", f)

    # R7: billing needs an explicit signal; a plain 429 is a rate limit even when it mentions quota and billing
    gemini_429 = ("You exceeded your current quota, please check your plan and billing details. "
                  "For more information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits.")
    e = genai_errors.ClientError(429, {"error": {"code": 429, "message": gemini_429, "status": "RESOURCE_EXHAUSTED"}})
    f = classify(e, "gemini", "gemini-2.5-flash")
    check(f is not None and f.kind == "rate_limit", "classify_gemini_429_quota_text_is_rate_limit", f)
    f = classify(stubenv.FakeAPIError(429, None, gemini_429), "gemini", "m")
    check(f is not None and f.kind == "rate_limit", "classify: 429 mentioning quota and billing without a code is rate_limit", f)
    f = classify(stubenv.FakeAPIError(429, "insufficient_quota", gemini_429), "openai", "m")
    check(f is not None and f.kind == "billing", "classify_openai_429_insufficient_quota_is_billing", f)
    f = classify(stubenv.FakeAPIError(402, None, "payment required"), "gemini", "m")
    check(f is not None and f.kind == "billing", "classify: 402 alone is billing", f)
    f = classify(genai_errors.ClientError(429, {"error": {"code": 429, "message": "Resource has been exhausted (e.g. check quota).",
                                                          "status": "RESOURCE_EXHAUSTED"}}), "gemini", "m")
    check(f is not None and f.kind == "rate_limit", "classify: 429 without an explicit billing signal is rate_limit", f)

    # F4: Gemini reports depleted prepaid credits as a 429; that is billing (someone must top up), not a rate limit
    for msg in ("Your prepayment credits are depleted. Please go to AI Studio to manage your project and billing.",
                "prepayment credits depleted", "Your project's credits have been depleted",
                "This project needs prepay credits to continue"):
        e = genai_errors.ClientError(429, {"error": {"code": 429, "message": msg, "status": "RESOURCE_EXHAUSTED"}})
        f = classify(e, "gemini", "gemini-2.5-flash")
        check(f is not None and f.kind == "billing", f"classify_gemini_depleted_credits_429_is_billing: {msg[:30]}", f)
        f = classify(stubenv.FakeAPIError(429, None, msg), "gemini", "m")
        check(f is not None and f.kind == "billing", f"classify: a plain 429 with depleted credits is billing: {msg[:30]}", f)
    import inspect
    check("402 RESOURCE_EXHAUSTED" not in inspect.getsource(errors), "errors.py: no stale '402' Gemini comment")

    # F1: a 400 that is about the model (OpenAI's structured error: param "model", or code
    # unsupported_parameter / model_not_found) is specific to the provider+model pair: model_not_found
    def oai_400(body):
        return openai.BadRequestError(f"Error code: 400 - {body}", response=httpx.Response(400, request=req), body=body)

    cases = {
        "openai Invalid model (param model)": ({"message": "Invalid model gpt-4o-mini. The model argument should be left "
                                                           "blank.", "type": "invalid_request_error", "param": "model",
                                                "code": None}, "model_not_found"),
        "openai unsupported_parameter max_tokens": ({"message": "Unsupported parameter: 'max_tokens' is not supported with "
                                                                "this model. Use 'max_completion_tokens' instead.",
                                                     "type": "invalid_request_error", "param": "max_tokens",
                                                     "code": "unsupported_parameter"}, "model_not_found"),
        "openai 400 code model_not_found": ({"message": "That model is not available here", "type": "invalid_request_error",
                                             "param": None, "code": "model_not_found"}, "model_not_found"),
        "openai unsupported_value temperature": ({"message": "Unsupported value: 'temperature' does not support 0.3 "
                                                             "with this model. Only the default (1) value is supported.",
                                                  "type": "invalid_request_error", "param": "temperature",
                                                  "code": "unsupported_value"}, "model_not_found"),
        "openai unsupported_value top_p": ({"message": "Unsupported value: 'top_p'", "type": "invalid_request_error",
                                            "param": "top_p", "code": "unsupported_value"}, "model_not_found"),
        "openai unsupported_value presence_penalty": ({"message": "Unsupported value: 'presence_penalty'",
                                                       "type": "invalid_request_error", "param": "presence_penalty",
                                                       "code": "unsupported_value"}, "model_not_found"),
        "openai unsupported_value on a non-sampling param stays request-level": (
            {"message": "Unsupported value: 'messages[0].role'", "type": "invalid_request_error",
             "param": "messages[0].role", "code": "unsupported_value"}, None),
        "openai 400 bad messages stays request-level": ({"message": "Invalid 'messages[0].content'", "type":
                                                         "invalid_request_error", "param": "messages[0].content",
                                                         "code": "invalid_value"}, None),
        "openai 400 bad image stays request-level": ({"message": "You uploaded an unsupported image.", "type":
                                                      "invalid_request_error", "param": None, "code": "invalid_image_format"},
                                                     None),
    }
    for label, (body, want) in cases.items():
        e = oai_400(body)
        f = classify(e, "openai", "gpt-4o-mini")
        check((f.kind if f else None) == want and (f is None or (f.provider, f.model) == ("openai", "gpt-4o-mini")),
              f"classify_model_level_400: {label} -> {want}", (e.code, e.param, f))
    f = classify(stubenv.FakeAPIError(400, None, "Invalid model.", param="model"), "openai", "whisper-x")
    check(f is not None and f.kind == "model_not_found", "classify_model_level_400: fake invalid_model -> model_not_found", f)
    f = classify(stubenv.FakeAPIError(422, "unsupported_parameter", "x", param="model"), "openai", "m")
    check(f is None, "classify_model_level_400: only a 400 qualifies (422 stays request-level)", f)
    # Anthropic and Gemini report an unknown model as a 404 (not_found_error / NOT_FOUND): already model_not_found
    e = anthropic.NotFoundError("model: claude-typo", response=httpx.Response(404, request=req),
                                body={"type": "error", "error": {"type": "not_found_error", "message": "model: claude-typo"}})
    check(classify(e, "claude", "claude-typo").kind == "model_not_found", "classify: anthropic 404 not_found_error (model) -> model_not_found")
    e = genai_errors.ClientError(404, {"error": {"code": 404, "message": "models/gemini-typo is not found for API version "
                                                                         "v1beta", "status": "NOT_FOUND"}})
    check(classify(e, "gemini", "gemini-typo").kind == "model_not_found", "classify: genai 404 NOT_FOUND (model) -> model_not_found")
    f = classify(stubenv.FakeAPIError(400, None, "Please check your billing details"), "x", "m")
    check(f is not None and f.kind == "billing", "classify: non-429 billing wording is still billing", f)

    # R7: Gemini reports bad/expired keys as 400 INVALID_ARGUMENT
    for msg in ("API key not valid. Please pass a valid API key.", "API key expired. Please renew the API key.",
                "reason: API_KEY_INVALID"):
        e = genai_errors.ClientError(400, {"error": {"code": 400, "message": msg, "status": "INVALID_ARGUMENT"}})
        f = classify(e, "gemini", "m")
        check(f is not None and f.kind == "auth", f"classify_gemini_bad_key_400: {msg[:24]}", f)
    check(classify(stubenv.FakeAPIError(400, None, "invalid image"), "gemini", "m") is None,
          "classify: an ordinary 400 is still None")

    # plain statuses
    for status, want in ((403, "auth"), (401, "auth"), (402, "billing"), (404, "model_not_found"), (408, "timeout"),
                         (500, "server"), (529, "server"), (400, None), (422, None)):
        f = classify(stubenv.FakeAPIError(status, None, "something"), "openai", "m")
        check((f.kind if f else None) == want, f"classify_status: bare {status} -> {want}", f)

    # the cause chain is walked
    try:
        try:
            raise stubenv.FakeAPIError(429, "rate_limit_exceeded", "Rate limit reached")
        except stubenv.FakeAPIError as inner:
            raise RuntimeError("wrapper") from inner
    except RuntimeError as outer:
        f = classify(outer, "openai", "m")
        check(f is not None and f.kind == "rate_limit", "classify: walks __cause__", f)

    # redaction
    for secret in ("sk-e2eSECRETabcdef123", "AIzaSyAbcdefghijk123", "sk-ant-api03-abcdef", "sk-proj-abcd1234"):
        out = redact(f"Incorrect API key provided: {secret}. You can find your key at https://x.test")
        check(secret not in out and "[redacted]" in out and "sk-e2e" not in out and "AIza" not in out
              and "sk-ant" not in out, f"redact_keys: {secret[:6]}...", out)
    check(redact("sk-proj-********************abcd rest").strip() == "[redacted] rest",
          "redact_keys: OpenAI masked key form leaves no tail", redact("sk-proj-********************abcd rest"))
    long = redact("x" * 1000)
    check(len(long) <= 300, "redact: truncated to 300 characters", len(long))
    check(redact("a" * 290 + " sk-e2eSECRETabcdef123").count("sk-") == 0,
          "redact: a key near the truncation point is redacted before truncating")
    check(redact("plain message") == "plain message", "redact: leaves ordinary text alone")
    # F8: words that merely contain "sk-" or "AIza" are left alone; keys after punctuation are still caught
    for text in ("risk-assessment failed for task-1234567890", "the disk-cleanup-service and desk-booking-tool",
                 "MAIzaBCDEFGHIJKLMNOP is not a key"):
        check(redact(text) == text, f"redact_word_boundary: {text[:24]!r} is unchanged", redact(text))
    for text in ("key=sk-proj-abcdef123456 end", "key:sk-ant-api03-abcdefgh end", "(AIzaSyAbcdefghijk123) end",
                 "_sk-proj-abcdef123456 end", "\"sk-proj-********abcd\" end"):
        out = redact(text)
        check("[redacted]" in out and "abcdef1" not in out and "AIzaSy" not in out and "abcdefgh" not in out,
              f"redact_word_boundary: a key after punctuation is still redacted: {text[:12]!r}", out)
    f = classify(stubenv.FakeAPIError(401, "invalid_api_key", "Incorrect API key provided: sk-e2eSECRETabcdef123"), "openai", "m")
    check("sk-e2e" not in f.message and "[redacted]" in f.message, "classify: failure message is redacted", f.message)

    # AllProvidersFailed
    fs = [ProviderFailure("openai", "a", "rate_limit", ""), ProviderFailure("gemini", "b", "rate_limit", "")]
    check(AllProvidersFailed(fs).all_rate_limited and AllProvidersFailed(fs).failures == fs,
          "AllProvidersFailed: all_rate_limited when every failure is rate_limit")
    check(not AllProvidersFailed(fs + [ProviderFailure("claude", "c", "auth", "")]).all_rate_limited
          and not AllProvidersFailed([]).all_rate_limited, "AllProvidersFailed: mixed or empty is not all_rate_limited")
    check(issubclass(errors.UnusableAnswer, Exception) and "unusable" in errors.KINDS and len(errors.KINDS) == 9,
          "errors: KINDS and UnusableAnswer")

    # insights_service keeps its public helpers, now backed by errors.py
    import insights_service as ins
    billing = RuntimeError("Your credit balance is too low")
    check(ins.is_billing_error(billing) and not ins.is_rate_limit_error(billing),
          "insights_wrappers: billing wins over rate limit")
    for no_credit in ("insufficient_quota", "credit_balance_exhausted"):
        e = stubenv.FakeAPIError(429, no_credit, "You have no credits remaining.")
        check(ins.is_billing_error(e) and not ins.is_rate_limit_error(e) and classify(e, "openai", "m").kind == "billing",
              f"insights_wrappers: the code {no_credit} is billing, as classify says, not a rate limit")
    check(ins.is_rate_limit_error(stubenv.FakeAPIError(429, None, "x")), "insights_wrappers: 429 is a rate limit")
    wrapped = RuntimeError("outer")
    wrapped.__cause__ = ins.InsightAIError("inner", rate_limited=True)
    check(ins.is_rate_limit_error(wrapped), "insights_wrappers: InsightAIError(rate_limited) found through __cause__")
    check(not ins.is_rate_limit_error(ins.InsightAIError("inner", rate_limited=False)) and not ins.is_rate_limit_error(None),
          "insights_wrappers: unrelated errors and None are not rate limits")
    check(ins.is_rate_limit_error(Exception("Error 429 too many requests")) and ins.is_rate_limit_error(Exception("RESOURCE_EXHAUSTED")),
          "insights_wrappers: text patterns still match")
    check(ins._RATE_LIMIT_TEXT.search("rate limit") and ins._BILLING_TEXT.search("insufficient_quota"),
          "insights_wrappers: _RATE_LIMIT_TEXT and _BILLING_TEXT still exported")


async def health_checks():
    """Task 4: cool-off state. Resets health after itself so later checks start clean."""
    from ai_providers import health
    from ai_providers.errors import ProviderFailure
    from ai_providers.types import Target

    PF = ProviderFailure
    T = Target
    haiku, sonnet = T("claude", "claude-haiku-5-5"), T("claude", "claude-sonnet-5-6")
    typo = T("claude", "claude-typo")
    t0 = 1_000_000.0
    health.reset()
    try:
        check(health.is_available(typo, t0) and health.is_available(T("openai", "gpt-4o"), t0), "health: starts available")

        # model_not_found cools only that provider+model
        health.mark_failure(PF("claude", "claude-typo", "model_not_found", ""), t0)
        check(not health.is_available(typo, t0), "cooloff_model_scoped: the typo'd pair is unavailable")
        check(health.is_available(sonnet, t0) and health.is_available(T("openai", "gpt-4o"), t0),
              "cooloff_model_scoped: other claude models and providers stay available")
        check(not health.is_available(typo, t0 + 299) and health.is_available(typo, t0 + 301)
              and health.is_available(sonnet, t0 + 301), "cooloff_model_scoped: both available at +301 s")
        snap = health.snapshot(t0 + 10)
        check(snap["claude"]["cooling_until"] is None and list(snap["claude"]["cooling_models"]) == ["claude-typo"]
              and abs(snap["claude"]["cooling_models"]["claude-typo"] - (t0 + 300)) < 1e-6
              and snap["openai"] == {"cooling_until": None, "cooling_models": {}},
              "health_snapshot: lists the cooled model and no provider cooling", snap)
        snap = health.snapshot(t0 + 301)
        check(snap["claude"]["cooling_models"] == {}, "health_snapshot: expired model cooling is not listed", snap)

        # billing/auth/not_configured cool the whole provider for 300 s
        for kind in ("billing", "auth", "not_configured"):
            health.reset()
            health.mark_failure(PF("claude", "claude-sonnet-5-6", kind, ""), t0)
            check(not health.is_available(sonnet, t0) and not health.is_available(haiku, t0)
                  and not health.is_available(typo, t0 + 299)
                  and health.is_available(T("openai", "gpt-4o"), t0),
                  f"cooloff_provider_scoped: {kind} makes every claude model unavailable", kind)
            check(health.is_available(sonnet, t0 + 301) and health.is_available(haiku, t0 + 301),
                  f"cooloff_provider_scoped: {kind} clears after 300 s")
        health.reset()
        health.mark_failure(PF("claude", "claude-sonnet-5-6", "billing", ""), t0)
        snap = health.snapshot(t0 + 5)
        check(abs(snap["claude"]["cooling_until"] - (t0 + 300)) < 1e-6, "health_snapshot: provider cooling_until", snap)

        # R2: a success proves the provider works again
        health.mark_success(T("claude", "claude-sonnet-5-6"))
        check(all(health.is_available(m, t0 + 1) for m in (sonnet, haiku, typo)),
              "mark_success_clears_provider_cooling: every claude model is available again")
        health.mark_failure(PF("claude", "claude-typo", "model_not_found", ""), t0)
        health.mark_failure(PF("claude", "claude-haiku-5-5", "model_not_found", ""), t0)
        health.mark_success(typo)
        check(health.is_available(typo, t0 + 1) and not health.is_available(haiku, t0 + 1),
              "mark_success_clears_pair_cooling: only the succeeding pair is cleared")

        # rate_limit: 60 s on the pair
        health.reset()
        health.mark_failure(PF("openai", "gpt-4o", "rate_limit", ""), t0)
        check(not health.is_available(T("openai", "gpt-4o"), t0 + 59) and health.is_available(T("openai", "gpt-4o"), t0 + 61)
              and health.is_available(T("openai", "gpt-4o-mini"), t0), "rate_limit_60s: unavailable until +60 s, other models fine")

        # a shorter cool-off never shortens a longer one for the same key
        health.reset()
        health.mark_failure(PF("openai", "gpt-4o", "model_not_found", ""), t0)
        health.mark_failure(PF("openai", "gpt-4o", "rate_limit", ""), t0 + 10)
        check(not health.is_available(T("openai", "gpt-4o"), t0 + 200), "cooloff_max: rate_limit does not shorten model_not_found")
        health.reset()
        health.mark_failure(PF("openai", "gpt-4o", "rate_limit", ""), t0)
        health.mark_failure(PF("openai", "gpt-4o", "rate_limit", ""), t0 + 30)
        check(not health.is_available(T("openai", "gpt-4o"), t0 + 80) and health.is_available(T("openai", "gpt-4o"), t0 + 91),
              "cooloff_max: a later rate_limit extends the cool-off")
        health.reset()
        health.mark_failure(PF("openai", "gpt-4o", "billing", ""), t0 + 100)
        health.mark_failure(PF("openai", "gpt-4o", "auth", ""), t0)
        check(not health.is_available(T("openai", "gpt-4o"), t0 + 350), "cooloff_max: an earlier-timestamped provider cool-off does not shorten")

        # nothing for refusal / unusable / a single timeout
        health.reset()
        for kind in ("refusal", "unusable", "timeout"):
            health.mark_failure(PF("gemini", "gemini-2.5-flash", kind, ""), t0)
        check(health.is_available(T("gemini", "gemini-2.5-flash"), t0), "health: refusal, unusable and a single timeout never cool off")

        # server needs two in a row
        health.reset()
        g = T("gemini", "gemini-2.5-flash")
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "server", ""), t0)
        check(health.is_available(g, t0), "server_needs_two: one server failure leaves the target available")
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "server", ""), t0 + 1)
        check(not health.is_available(g, t0 + 2) and not health.is_available(T("gemini", "gemini-2.5-pro"), t0 + 2)
              and health.is_available(g, t0 + 302), "server_needs_two: two consecutive mark the provider unavailable for 300 s")
        health.reset()
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "server", ""), t0)
        health.mark_success(g)
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "server", ""), t0 + 1)
        check(health.is_available(g, t0 + 2), "server_needs_two: a success in between resets the counter")
        health.reset()
        for i in range(2):
            health.mark_failure(PF("gemini", "gemini-2.5-flash", "server", ""), t0)
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "server", ""), t0 + 400)
        check(health.is_available(g, t0 + 401), "server_needs_two: the counter restarts after a provider cool-off")

        # F2: timeouts count in the same streak as server errors: two in a row cool the whole provider for 300 s
        health.reset()
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "timeout", ""), t0)
        check(health.is_available(g, t0 + 1), "timeouts_cool_provider: one timeout leaves the target available")
        health.mark_failure(PF("gemini", "gemini-2.5-pro", "timeout", ""), t0 + 1)
        check(not health.is_available(g, t0 + 2) and not health.is_available(T("gemini", "gemini-2.5-pro"), t0 + 2)
              and health.is_available(T("openai", "gpt-4o"), t0 + 2)
              and not health.is_available(g, t0 + 300) and health.is_available(g, t0 + 302),
              "timeouts_cool_provider: two timeouts in a row cool every gemini model for 300 s")
        snap = health.snapshot(t0 + 2)
        check(snap["gemini"]["cooling_until"] is not None and abs(snap["gemini"]["cooling_until"] - (t0 + 301)) < 1e-6,
              "timeouts_cool_provider: the status snapshot shows the provider cooling", snap["gemini"])
        health.mark_success(g)
        check(health.is_available(g, t0 + 3) and health.is_available(T("gemini", "gemini-2.5-pro"), t0 + 3),
              "timeouts_cool_provider: a success clears the cool-off")
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "timeout", ""), t0 + 4)
        check(health.is_available(g, t0 + 5), "timeouts_cool_provider: after a success the streak starts again from zero")
        health.reset()
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "server", ""), t0)
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "timeout", ""), t0 + 1)
        check(not health.is_available(g, t0 + 2), "timeouts_cool_provider: a server error then a timeout also cool it")
        health.reset()
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "timeout", ""), t0)
        health.mark_success(g)
        health.mark_failure(PF("gemini", "gemini-2.5-flash", "timeout", ""), t0 + 1)
        check(health.is_available(g, t0 + 2), "timeouts_cool_provider: a success in between resets the streak")

        # default clock
        health.reset()
        health.mark_failure(PF("openai", "gpt-4o", "billing", ""))
        check(not health.is_available(T("openai", "gpt-4o")), "health: now defaults to the wall clock")

        # persistence writes to ai_provider_status and swallows database errors
        from sql import ai_settings
        health.reset()
        await health.persist_failure(PF("claude", "claude-sonnet-5-6", "auth", "Invalid key [redacted]"))
        await health.persist_success(T("gemini", "gemini-2.5-flash"))
        st = await ai_settings.get_provider_status()
        check(st["claude"]["last_error"] == "Invalid key [redacted]" and st["claude"]["last_error_at"] is not None
              and st["gemini"]["last_success_at"] is not None, "persist: failure and success reach ai_provider_status", st)
        await health.persist_failure(PF("claude", "m", "auth", "Incorrect API key provided: sk-e2eSECRETabcdef123"))
        st = await ai_settings.get_provider_status()
        check("sk-e2e" not in (st["claude"]["last_error"] or "") and "[redacted]" in (st["claude"]["last_error"] or ""),
              "persist: the message is redacted again before storing", st["claude"]["last_error"])
        orig = (ai_settings.record_provider_error, ai_settings.record_provider_success)

        async def boom(*a, **k):
            raise RuntimeError("db down")

        ai_settings.record_provider_error = ai_settings.record_provider_success = boom
        try:
            await health.persist_failure(PF("claude", "m", "auth", "x"))
            await health.persist_success(T("claude", "m"))
            check(True, "persist: database errors are swallowed")
        except Exception as e:  # noqa: BLE001
            check(False, "persist: database errors are swallowed", repr(e))
        finally:
            ai_settings.record_provider_error, ai_settings.record_provider_success = orig
    finally:
        health.reset()
        from sql.db import execute
        from sql.tables import ai_provider_status
        await execute(ai_provider_status.delete())


async def client_checks():
    """Task 5: the three provider clients behind one interface, in-process against the fakes."""
    from ai_providers.clients import claude_client, gemini_client, openai_client
    from ai_providers.clients.base import get_client
    from ai_providers.types import Completion, Prompt

    models = {"openai": "gpt-4o-mini", "gemini": "gemini-2.5-flash", "claude": "claude-sonnet-5-6"}
    stubenv.clear_fake_ai()

    check(all(get_client(p) is get_client(p) and get_client(p).name == p for p in models),
          "get_client: one instance per provider, named after it")
    try:
        get_client("bogus")
        check(False, "get_client: unknown provider raises", "no error")
    except (KeyError, ValueError):
        check(True, "get_client: unknown provider raises")

    # configured() reads the environment at call time
    keys = {"openai": "OPENAI_API_KEY", "gemini": "GOOGLE_API_KEY", "claude": "ANTHROPIC_API_KEY"}
    saved = {k: os.environ.get(k) for k in keys.values()}
    try:
        for p, k in keys.items():
            os.environ[k] = "x-test"
            on = get_client(p).configured()
            del os.environ[k]
            off = get_client(p).configured()
            check(on is True and off is False, f"configured_{p}: follows {k} at call time", f"{on} {off}")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # complete / json / stream through each provider
    for p, m in models.items():
        c = get_client(p)
        r = await c.complete(m, Prompt("sys", "hi"))
        check(isinstance(r, Completion) and r.text.strip() and r.finish == "stop" and r.input_tokens > 0
              and r.output_tokens > 0, f"client_complete_each: {p}", r)
        r = await c.complete(m, Prompt("sys", "hi", json_schema={"type": "object"}))
        try:
            ok = isinstance(json.loads(r.text), dict)
        except ValueError:
            ok = False
        check(ok, f"client_json_each: {p}", r.text)
        items = [x async for x in c.stream(m, Prompt("sys", "hi"))]
        chunks, last = items[:-1], items[-1] if items else None
        check(len(chunks) >= 2 and all(isinstance(x, str) and x for x in chunks) and "".join(chunks) == stubenv.FAKE_REPLY
              and isinstance(last, Completion) and last.text == "" and last.finish == "stop"
              and last.input_tokens == 10 and last.output_tokens == 5, f"client_stream_each: {p}", items)

    # the SDK call shape: what each fake received
    prompt = Prompt("be brief", "hello", json_schema={"type": "object"}, max_tokens=321)
    await get_client("claude").complete("claude-sonnet-5-6", prompt, effort="low")
    k = stubenv.LAST_KWARGS["claude"]
    check(not ({"temperature", "top_p", "top_k", "thinking"} & set(k)) and k["fallbacks"] == "default"
          and k["betas"] == ["server-side-fallback-2026-07-01"], "claude_no_sampling_params: none sent, fallbacks default", sorted(k))
    check(k["system"] == "be brief" and k["max_tokens"] == 321 and k["model"] == "claude-sonnet-5-6"
          and k["messages"] == [{"role": "user", "content": [{"type": "text", "text": "hello"}]}]
          and k["output_config"] == {"format": {"type": "json_schema", "schema": {"type": "object", "additionalProperties": False}}, "effort": "low"},
          "claude: system, max_tokens, messages and output_config shape", k)
    for model in ("claude-opus-5-6", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-1"):
        await get_client("claude").complete(model, Prompt("s", "hi"))
        k = stubenv.LAST_KWARGS["claude"]
        check(k.get("fallbacks") == "default" and "output_config" not in k and "temperature" not in k,
              f"claude: refusal fallback for {model}, no output_config without schema/effort", sorted(k))
    await get_client("claude").complete("claude-haiku-5-5", Prompt("s", "hi"))
    k = stubenv.LAST_KWARGS["claude"]
    check("fallbacks" not in k and "betas" not in k, "claude: no fallbacks for other models", sorted(k))
    await get_client("claude").complete("claude-sonnet-5-6", Prompt("", "hi"))
    check("system" not in stubenv.LAST_KWARGS["claude"], "claude: empty system is omitted")
    async for _ in get_client("claude").stream("claude-sonnet-5-6", Prompt("s", "hi"), effort="medium"):
        pass
    k = stubenv.LAST_KWARGS["claude"]
    check(k["fallbacks"] == "default" and k["output_config"] == {"effort": "medium"}
          and not ({"temperature", "top_p", "top_k"} & set(k)), "claude stream: same params", sorted(k))

    # a big max_tokens goes through stream() + get_final_message()
    before = len(outbox_lines())
    r = await get_client("claude").complete("claude-sonnet-5-6", Prompt("s", "hi", max_tokens=20000))
    new = [x for x in outbox_lines()[before:] if x.get("kind") == "ai_call"]
    check(r.text and [x["target"] for x in new] == ["beta.messages.stream"],
          "claude: max_tokens > 16000 uses stream()", [x.get("target") for x in new])
    before = len(outbox_lines())
    await get_client("claude").complete("claude-sonnet-5-6", Prompt("s", "hi", max_tokens=16000))
    new = [x for x in outbox_lines()[before:] if x.get("kind") == "ai_call"]
    check([x["target"] for x in new] == ["beta.messages.create"], "claude: max_tokens == 16000 uses create()")

    # images: claude image block before the text, openai data URI, gemini Part
    img = Prompt("s", "what is this", image=b"\x89PNGdata", image_mime="image/png")
    for p, m in models.items():
        r = await get_client(p).complete(m, img)
        check(r.text.strip(), f"client_image: {p} answers")
    b64 = base64.b64encode(b"\x89PNGdata").decode()
    content = stubenv.LAST_KWARGS["claude"]["messages"][0]["content"]
    check(content == [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                      {"type": "text", "text": "what is this"}], "claude: image block precedes the text", content)
    msgs = stubenv.LAST_KWARGS["openai"]["messages"]
    check(msgs[0] == {"role": "system", "content": "s"} and msgs[1]["role"] == "user"
          and msgs[1]["content"] == [{"type": "text", "text": "what is this"},
                                     {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}],
          "openai: image sent as a base64 image_url data URI", msgs)
    gk = stubenv.LAST_KWARGS["gemini"]
    parts = gk["contents"]
    check(isinstance(parts, list) and parts[0].inline_data.data == b"\x89PNGdata"
          and parts[0].inline_data.mime_type == "image/png" and parts[1] == "what is this",
          "gemini: image sent as Part.from_bytes", parts)
    check(stubenv._field(gk["config"], "system_instruction") == "s", "gemini: system goes in system_instruction")

    # openai and gemini request shapes
    await get_client("openai").complete("gpt-4o-mini", Prompt("s", "hi", json_schema={"type": "object"}, max_tokens=77))
    k = stubenv.LAST_KWARGS["openai"]
    check(k["response_format"] == {"type": "json_object"} and k.get("max_completion_tokens") == 77 and k["model"] == "gpt-4o-mini",
          "openai: a schema strict mode can't take (no additionalProperties false) -> response_format json_object", k)
    strict = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"], "additionalProperties": False}
    await get_client("openai").complete("gpt-4o-mini", Prompt("s", "hi", json_schema=strict, max_tokens=77))
    k = stubenv.LAST_KWARGS["openai"]
    check(k["response_format"] == {"type": "json_schema", "json_schema": {"name": "answer", "schema": strict, "strict": True}},
          "openai: a strict-ready schema -> strict structured output (json_schema, strict)", k)
    # F1: chat completions send max_completion_tokens (accepted by gpt-4o and the reasoning models), never max_tokens
    check("max_tokens" not in k, "openai_max_completion_tokens: complete() never sends max_tokens", sorted(k))
    async for _ in get_client("openai").stream("gpt-4o-mini", Prompt("s", "hi", max_tokens=88)):
        pass
    k = stubenv.LAST_KWARGS["openai"]
    check(k.get("max_completion_tokens") == 88 and "max_tokens" not in k,
          "openai_max_completion_tokens: stream() sends max_completion_tokens", sorted(k))
    await get_client("openai").ping("gpt-4o-mini")
    k = stubenv.LAST_KWARGS["openai"]
    check(k.get("max_completion_tokens") == 16 and "max_tokens" not in k,
          "openai_max_completion_tokens: ping sends max_completion_tokens 16", sorted(k))
    import inspect
    check("max_tokens=" not in inspect.getsource(openai_client) and '"max_tokens"' not in inspect.getsource(openai_client),
          "openai_max_completion_tokens: the openai client source has no max_tokens parameter left")

    # F2: SDK clients are built with an explicit timeout and fewer retries
    oai = get_client("openai")._client().init_kwargs
    check(oai.get("timeout") == 60 and oai.get("max_retries") == 1,
          "sdk_timeouts: openai client timeout 60 s, max_retries 1", {k: v for k, v in oai.items() if k != "api_key"})
    get_client("claude")._messages()
    ant = get_client("claude")._sdk[1].init_kwargs
    check(ant.get("timeout") == 60 and ant.get("max_retries") == 1,
          "sdk_timeouts: anthropic client timeout 60 s, max_retries 1", {k: v for k, v in ant.items() if k != "api_key"})
    get_client("gemini")._models()
    gem = get_client("gemini")._sdk[1].init_kwargs
    opts = gem.get("http_options")
    check(opts is None or (stubenv._field(opts, "timeout") is None and stubenv._field(opts, "retry_options") is None),
          "sdk_timeouts: the gemini client has no client-level timeout (each call passes its own) and no retries",
          {k: v for k, v in gem.items() if k != "api_key"})

    # Follow-up 2 (N2): the long timeout is keyed on the feature: only the insight jobs get 300 s
    from ai_providers import runner as _runner
    from ai_providers.clients import base as client_base
    from ai_providers.features import FEATURES
    from ai_providers.types import Target
    got = {f: client_base.request_timeout(f) for f in FEATURES}
    check(got == {f: (300 if f in ("insight_weekly", "insight_monthly", "insight_translation", "insight_custom") else 60) for f in FEATURES}
          and client_base.request_timeout(None) == 60,
          "request_timeout_by_feature: 300 s for the insight jobs, 60 s for every other feature", got)
    check(client_base.request_timeout("insight_custom") == 300, "timeout_custom_insight_long")

    def gemini_timeout():
        cfg = stubenv.LAST_KWARGS["gemini"]["config"]
        opts = stubenv._field(cfg, "http_options") if cfg is not None else None
        return stubenv._field(opts, "timeout") if opts is not None else None

    tmodels = {"openai": "gpt-4o-mini", "claude": "claude-sonnet-5-6", "gemini": "gemini-2.5-flash"}

    async def timeouts_via_default_call(feature, size):
        out = []
        for p, m in tmodels.items():
            await _runner.default_call(Prompt("s", "translate this", max_tokens=size), feature)(get_client(p), Target(p, m))
            out.append(gemini_timeout() if p == "gemini" else stubenv.LAST_KWARGS[p].get("timeout"))
        return tuple(out)

    for feature, size, want in (("insight_translation", 8000, 300), ("insight_translation", 2000, 300),
                                ("insight_weekly", 2500, 300), ("insight_monthly", 12000, 300),
                                ("transaction_text", 8000, 60), ("budget_suggestion", 8000, 60),
                                ("transaction_image", 1000, 60), ("chat", 4000, 60)):
        got = await timeouts_via_default_call(feature, size)
        check(got == (want, want, want * 1000),
              f"timeout_by_feature: {feature} with max_tokens {size} -> {want} s on openai, claude and gemini (ms)", got)
    await _runner.default_call(Prompt("s", "translate this", max_tokens=32000), "insight_translation")(
        get_client("claude"), Target("claude", "claude-sonnet-5-6"))
    check(stubenv.LAST_KWARGS["claude"].get("timeout") == 300,
          "timeout_by_feature: claude's streamed path for a 32000-token translation gets 300 s too",
          stubenv.LAST_KWARGS["claude"].get("timeout"))
    # complete() without a feature, and stream(): the 60 s default (OpenAI/Claude: the client's; Gemini: per request)
    big = Prompt("s", "hi", max_tokens=8000)
    await get_client("openai").complete("gpt-4o-mini", big)
    await get_client("claude").complete("claude-sonnet-5-6", big)
    await get_client("gemini").complete("gemini-2.5-flash", big)
    check("timeout" not in stubenv.LAST_KWARGS["openai"] and "timeout" not in stubenv.LAST_KWARGS["claude"]
          and gemini_timeout() == 60_000, "timeout_by_feature: complete() with no timeout keeps 60 s",
          (stubenv.LAST_KWARGS["openai"].get("timeout"), stubenv.LAST_KWARGS["claude"].get("timeout"), gemini_timeout()))
    async for _ in get_client("openai").stream("gpt-4o-mini", big):
        pass
    async for _ in get_client("claude").stream("claude-sonnet-5-6", big):
        pass
    async for _ in get_client("gemini").stream("gemini-2.5-flash", big):
        pass
    check("timeout" not in stubenv.LAST_KWARGS["openai"] and "timeout" not in stubenv.LAST_KWARGS["claude"]
          and gemini_timeout() == 60_000,
          "timeout_by_feature: stream() keeps 60 s even for a large prompt",
          (stubenv.LAST_KWARGS["openai"].get("timeout"), stubenv.LAST_KWARGS["claude"].get("timeout"), gemini_timeout()))
    await get_client("gemini").ping("gemini-2.5-flash")
    p_ping = gemini_timeout()
    await get_client("gemini").transcribe("gemini-2.5-flash", b"x", "a.mp3", None)
    check(p_ping == 60_000 and gemini_timeout() == 60_000,
          "timeout_by_feature: gemini ping and transcribe pass their own 60 s", (p_ping, gemini_timeout()))

    await _gemini_server_timeout_header_checks()
    await get_client("openai").complete("gpt-4o-mini", Prompt("s", "hi"))
    check("response_format" not in stubenv.LAST_KWARGS["openai"], "openai: no response_format without json_schema")
    async for _ in get_client("openai").stream("gpt-4o-mini", Prompt("s", "hi")):
        pass
    k = stubenv.LAST_KWARGS["openai"]
    check(k["stream"] is True and k["stream_options"] == {"include_usage": True}, "openai: stream asks for usage", k)
    await get_client("gemini").complete("gemini-2.5-flash", Prompt("s", "hi", json_schema={"type": "object"}, max_tokens=55))
    cfg = stubenv.LAST_KWARGS["gemini"]["config"]
    check(stubenv._field(cfg, "response_mime_type") == "application/json" and stubenv._field(cfg, "max_output_tokens") == 55
          and stubenv.LAST_KWARGS["gemini"]["contents"] == "hi", "gemini: json_schema -> response_mime_type", cfg)
    await get_client("gemini").complete("gemini-2.5-flash", Prompt("s", "hi"))
    check(stubenv._field(stubenv.LAST_KWARGS["gemini"]["config"], "response_mime_type") is None,
          "gemini: no mime type without json_schema")

    # temperature (R8): OpenAI and Gemini get it when set; Claude never does
    await get_client("openai").complete("gpt-4o-mini", Prompt("s", "hi", temperature=0.3))
    check(stubenv.LAST_KWARGS["openai"]["temperature"] == 0.3, "temperature: openai receives it", stubenv.LAST_KWARGS["openai"])
    await get_client("openai").complete("gpt-4o-mini", Prompt("s", "hi"))
    check("temperature" not in stubenv.LAST_KWARGS["openai"], "temperature: openai omits it when None")
    await get_client("openai").complete("gpt-4o-mini", Prompt("", "hi"))
    check(stubenv.LAST_KWARGS["openai"]["messages"] == [{"role": "user", "content": "hi"}],
          "openai: empty system is omitted", stubenv.LAST_KWARGS["openai"]["messages"])
    await get_client("gemini").complete("gemini-2.5-flash", Prompt("s", "hi", temperature=0.7))
    check(stubenv._field(stubenv.LAST_KWARGS["gemini"]["config"], "temperature") == 0.7, "temperature: gemini receives it")
    await get_client("gemini").complete("gemini-2.5-flash", Prompt("s", "hi"))
    check(stubenv._field(stubenv.LAST_KWARGS["gemini"]["config"], "temperature") is None, "temperature: gemini omits it when None")
    await get_client("claude").complete("claude-sonnet-5-6", Prompt("s", "hi", temperature=0.5), effort="low")
    async for _ in get_client("claude").stream("claude-sonnet-5-6", Prompt("s", "hi", temperature=0.5)):
        pass
    check("temperature" not in stubenv.LAST_KWARGS["claude"] and "temperature" not in str(stubenv.LAST_KWARGS["claude"]),
          "temperature: claude never sends it even when set (complete and stream)", stubenv.LAST_KWARGS["claude"])
    await get_client("claude").complete("claude-sonnet-5-6", Prompt("s", "hi", temperature=0.5))
    check("temperature" not in stubenv.LAST_KWARGS["claude"], "temperature: claude complete omits it")

    # R9: Claude gets a strict copy of the schema; the caller's dict is untouched
    schema = {"type": "object", "properties": {
        "a": {"type": "array", "items": {"type": "object", "properties": {"n": {"type": "number"}}}},
        "b": {"anyOf": [{"type": "object", "properties": {}}, {"type": "null"}]},
        "c": {"type": "object", "properties": {}, "additionalProperties": True},
        "d": {"$ref": "#/$defs/D"}, "e": {"enum": ["object"]}},
        "required": ["a"], "$defs": {"D": {"type": "object", "properties": {"x": {"type": "string"}}}}}
    original = copy.deepcopy(schema)
    await get_client("claude").complete("claude-sonnet-5-6", Prompt("s", "hi", json_schema=schema))
    sent = stubenv.LAST_KWARGS["claude"]["output_config"]["format"]["schema"]
    check(schema == original, "claude_schema_strict: the caller's schema is not mutated")
    check(sent["additionalProperties"] is False
          and sent["properties"]["a"]["items"]["additionalProperties"] is False
          and sent["properties"]["b"]["anyOf"][0]["additionalProperties"] is False
          and "additionalProperties" not in sent["properties"]["b"]["anyOf"][1]
          and sent["properties"]["c"]["additionalProperties"] is True
          and sent["$defs"]["D"]["additionalProperties"] is False
          and sent["properties"]["e"] == {"enum": ["object"]} and sent["required"] == ["a"],
          "claude_schema_strict: additionalProperties:false on every object node lacking it", sent)

    # transcription
    r = await get_client("gemini").transcribe("gemini-2.5-flash", b"RIFFxxxx", "note.m4a", "my")
    gk = stubenv.LAST_KWARGS["gemini"]
    check(r.text == "fake transcript" and r.finish == "stop", "gemini_transcribe: returns the transcript", r)
    check(gk["contents"][0].inline_data.mime_type == "audio/mp4" and gk["contents"][0].inline_data.data == b"RIFFxxxx"
          and "Transcribe this audio exactly. Reply with only the transcript." in gk["contents"][1]
          and "Burmese" in gk["contents"][1] and "The spoken language is my" not in gk["contents"][1],
          "gemini_transcribe: audio part, mime from extension, instruction and the language name", gk["contents"])
    await get_client("gemini").transcribe("gemini-2.5-flash", b"x", "a.mp3", "xx")
    check("ISO 639-1 code 'xx'" in stubenv.LAST_KWARGS["gemini"]["contents"][1],
          "gemini_transcribe: unknown language code is phrased as an ISO code", stubenv.LAST_KWARGS["gemini"]["contents"][1])
    await get_client("gemini").transcribe("gemini-2.5-flash", b"x", "a.mp3", "en")
    check("English" in stubenv.LAST_KWARGS["gemini"]["contents"][1], "gemini_transcribe: en -> English")
    await get_client("gemini").transcribe("gemini-2.5-flash", b"x", "a.unknownext", None)
    gk = stubenv.LAST_KWARGS["gemini"]
    check(gk["contents"][0].inline_data.mime_type.startswith("audio/") and len(gk["contents"]) == 2
          and "language" not in gk["contents"][1].lower(), "gemini_transcribe: unknown extension, no language hint")
    r = await get_client("openai").transcribe("whisper-1", b"RIFFxxxx", "a.wav", "en")
    k = stubenv.LAST_KWARGS["openai"]
    check(r.text == "fake transcript" and r.input_tokens == r.output_tokens == len("fake transcript") // 4
          and k["language"] == "en" and k["model"] == "whisper-1" and k["file"] == ("a.wav", b"RIFFxxxx"),
          "openai_transcribe: whisper-1 with language, tokens estimated len//4", (r, k))
    # (AI audit, group 3: whisper is asked for verbose_json, whose segments' no_speech_prob tell silence from speech)
    check(r.audio_seconds == stubenv.FAKE_AUDIO_SECONDS and r.estimated is False
          and k.get("response_format") == "verbose_json",
          "openai_transcribe: the audio length comes from usage (type 'duration', seconds); whisper asks for verbose_json",
          (r.audio_seconds, r.estimated, k))
    r = await get_client("openai").transcribe("gpt-4o-mini-transcribe", b"x", "a.wav", None)
    check(r.text == "fake transcript" and r.audio_seconds is None and r.estimated is False
          and (r.input_tokens, r.output_tokens, r.audio_input_tokens) == (60, 4, 60),
          "openai_transcribe: gpt-4o-mini-transcribe reports token usage -> real tokens (audio 60 in, 4 out), "
          "not estimated", r)
    # gpt-transcribe takes `languages`, a list, and never `language` beside it; billed by the length of the recording
    half = openai_client._silent_wav()
    r = await get_client("openai").transcribe("gpt-transcribe", half, "a.wav", "my")
    k = stubenv.LAST_KWARGS["openai"]
    check(k["model"] == "gpt-transcribe" and k.get("languages") == ["my"] and "language" not in k
          and "response_format" not in k and r.text == "fake transcript" and r.audio_seconds == 0.5 and not r.estimated,
          "openai_transcribe: gpt-transcribe gets the language as a list, and the length from the recording", (r, k))
    await get_client("openai").transcribe("gpt-transcribe", half, "a.wav", None)
    k = stubenv.LAST_KWARGS["openai"]
    check("languages" not in k and "language" not in k, "openai_transcribe: gpt-transcribe, no language: none is sent", k)

    # a language it refuses: asked once more without it; any other refusal, and every other model's, goes on
    async def refusing(model, error):
        asked, real = [], stubenv._FakeTranscriptions.create

        async def create(self, *a, **k):
            asked.append(k.get("languages") or k.get("language"))
            if len(asked) == 1:
                raise error
            return await real(self, *a, **k)
        stubenv._FakeTranscriptions.create = create
        try:
            return (await get_client("openai").transcribe(model, half, "a.wav", "my")).text, asked
        except Exception as e:  # noqa: BLE001
            return e, asked
        finally:
            stubenv._FakeTranscriptions.create = real
    bad_language = stubenv.FakeAPIError(400, "invalid_value", "Unsupported language code: 'my'.", param="languages")
    got = await refusing("gpt-transcribe", bad_language)
    check(got == ("fake transcript", [["my"], None]),
          "openai_transcribe: gpt-transcribe refuses the language -> heard without it", got)
    for model, error, why in (("gpt-transcribe", stubenv.FakeAPIError(400, None, "Audio file is too short"), "another refusal"),
                              ("gpt-transcribe", stubenv.FakeAPIError(503, None, "language service down"), "an outage"),
                              ("whisper-1", bad_language, "another model")):
        got = await refusing(model, error)
        check(got[0] is error and len(got[1]) == 1, f"openai_transcribe: {why} is not asked again here", got)

    # OpenAI shuts the older three down on 2027-02-26
    from datetime import date
    from ai_providers import features as feats
    before, after = date(2027, 2, 24), date(2027, 2, 25)
    olds = ("whisper-1", "gpt-4o-mini-transcribe", "gpt-4o-transcribe")
    saved_from, feats.OPENAI_AUDIO_RETIRED_FROM = feats.OPENAI_AUDIO_RETIRED_FROM, stubenv.AUDIO_RETIRED_FROM
    try:
        check(all(feats.current_audio_model(m, before) == m for m in olds)
              and all(feats.current_audio_model(m, after) == "gpt-transcribe" for m in olds)
              and feats.current_audio_model("whisper-2", after) == "whisper-2",
              "openai_transcribe: a retired model is asked until the day before the shutdown, then its replacement")
        feats.OPENAI_AUDIO_RETIRED_FROM = date(2020, 1, 1)
        r = await get_client("openai").transcribe("whisper-1", half, "a.wav", "en")
        k = stubenv.LAST_KWARGS["openai"]
    finally:
        feats.OPENAI_AUDIO_RETIRED_FROM = saved_from
    check(k["model"] == "gpt-transcribe" and k.get("languages") == ["en"] and "response_format" not in k
          and r.served_model == "gpt-transcribe",
          "openai_transcribe: a setting still on whisper-1 then gets gpt-transcribe, and its price", (r, k))
    # the SDK shape (openai.types.audio.Transcription.usage: UsageTokens.input_token_details.audio_tokens/text_tokens)
    try:
        from openai.types.audio import Transcription
        real = Transcription.model_validate({"text": "hi", "usage": {
            "type": "tokens", "input_tokens": 70, "output_tokens": 5, "total_tokens": 75,
            "input_token_details": {"audio_tokens": 64, "text_tokens": 6}}})
        check(openai_client.transcription_tokens_of(real) == (70, 5, 64)
              and openai_client.transcription_tokens_of(NS(usage=NS(type="tokens", input_tokens=9, output_tokens=1)))
              == (9, 1, 9)
              and openai_client.transcription_tokens_of(NS(usage=NS(type="duration", seconds=3.0))) is None,
              "openai_transcribe: transcription_tokens_of reads UsageTokens (no breakdown: all audio), not durations")
    except Exception as e:  # noqa: BLE001
        check(False, "openai_transcribe: transcription_tokens_of reads UsageTokens", repr(e))
    # no usage at all: a WAV recording's length comes from its header (standard library), else the text estimate
    saved_usage = stubenv._transcription_usage
    stubenv._transcription_usage = lambda model: None
    try:
        r_wav = await get_client("openai").transcribe("gpt-4o-transcribe", openai_client._silent_wav(), "a.wav", None)
        r_mp3 = await get_client("openai").transcribe("whisper-1", b"ID3xxxx", "a.mp3", None)
    finally:
        stubenv._transcription_usage = saved_usage
    check(r_wav.audio_seconds == 0.5 and r_wav.estimated is False and r_mp3.audio_seconds is None and r_mp3.estimated,
          "openai_transcribe: no usage -> WAV length from the header (0.5 s, exact); other formats estimated",
          (r_wav, r_mp3))
    check(openai_client.wav_seconds(openai_client._silent_wav()) == 0.5 and openai_client.wav_seconds(b"RIFFjunk") is None
          and openai_client.wav_seconds(b"") is None, "openai_transcribe: wav_seconds reads PCM WAV headers only")
    # the SDK shapes, read from openai.types.audio: Transcription.usage is UsageDuration | UsageTokens;
    # TranscriptionVerbose has `duration`
    check(openai_client.audio_seconds_of(NS(text="x", usage=NS(type="duration", seconds=12.5))) == 12.5
          and openai_client.audio_seconds_of(NS(text="x", usage=NS(type="tokens", input_tokens=5, output_tokens=1))) is None
          and openai_client.audio_seconds_of(NS(text="x", duration=7.0, usage=None)) == 7.0
          and openai_client.audio_seconds_of(NS(text="x")) is None,
          "openai_transcribe: audio_seconds_of reads usage.seconds, else duration, else None")
    try:
        from openai.types.audio import Transcription
        real = Transcription.model_validate({"text": "hi", "usage": {"type": "duration", "seconds": 3.2}})
        check(openai_client.audio_seconds_of(real) == 3.2, "openai_transcribe: reads the real SDK Transcription type",
              real)
    except Exception as e:  # noqa: BLE001
        check(False, "openai_transcribe: reads the real SDK Transcription type", repr(e))
    await get_client("openai").ping("gpt-4o-transcribe")
    check(stubenv.LAST_KWARGS["openai"].get("model") == "gpt-4o-transcribe" and "file" in stubenv.LAST_KWARGS["openai"],
          "ping: an OpenAI *transcribe* model pings through a transcription, not chat", stubenv.LAST_KWARGS["openai"])
    # Gemini transcription: AUDIO tokens of the modality breakdown are the audio part
    r = await get_client("gemini").transcribe("gemini-2.5-flash", b"x", "a.mp3", None)
    check(r.audio_input_tokens == stubenv.FAKE_GEMINI_AUDIO_TOKENS and r.input_tokens == stubenv.FAKE_USAGE[0]
          and r.served_model == "gemini-2.5-flash" and r.estimated is False,
          "gemini_transcribe: audio_input_tokens from prompt_tokens_details (AUDIO), served model from model_version", r)
    await get_client("openai").transcribe("whisper-1", b"x", "a.wav", None)
    check("language" not in stubenv.LAST_KWARGS["openai"], "openai_transcribe: no language -> omitted")
    try:
        await get_client("claude").transcribe("claude-sonnet-5-6", b"x", "a.wav", None)
        check(False, "claude_transcribe_not_supported", "no error")
    except NotImplementedError:
        check(True, "claude_transcribe_not_supported")

    # refusal and the other odd answers
    stubenv.set_fake_ai(claude="refusal")
    r = await get_client("claude").complete("claude-sonnet-5-6", Prompt("s", "hi"))
    check(r.finish == "refusal" and r.text == "", "claude_refusal_finish: empty content tolerated", r)
    items = [x async for x in get_client("claude").stream("claude-sonnet-5-6", Prompt("s", "hi"))]
    check(len(items) == 1 and items[0].finish == "refusal", "claude_refusal_finish: stream yields just the Completion", items)
    for p, m in models.items():
        stubenv.set_fake_ai(**{p: "empty"})
        r = await get_client(p).complete(m, Prompt("s", "hi"))
        check(r.text == "" and r.finish == "stop", f"client: {p} empty answer passes through", r)
        stubenv.set_fake_ai(**{p: "bad_json"})
        r = await get_client(p).complete(m, Prompt("s", "hi", json_schema={"type": "object"}))
        check(r.text == "not json", f"client: {p} bad_json passes through unparsed", r)

    # SDK errors are not caught or translated; mid-stream failures propagate after the first chunk
    for p, m in models.items():
        stubenv.set_fake_ai(**{p: "billing"})
        try:
            await get_client(p).complete(m, Prompt("s", "hi"))
            check(False, f"client_errors_propagate: {p} complete", "no error")
        except stubenv.FakeAPIError as e:
            check(e.status_code in (400, 402), f"client_errors_propagate: {p} complete raises the SDK error")
        try:
            [x async for x in get_client(p).stream(m, Prompt("s", "hi"))]
            check(False, f"client_errors_propagate: {p} stream", "no error")
        except stubenv.FakeAPIError:
            check(True, f"client_errors_propagate: {p} stream raises the SDK error")
        stubenv.set_fake_ai(**{p: "fail_mid_stream"})
        got = []
        try:
            async for x in get_client(p).stream(m, Prompt("s", "hi")):
                got.append(x)
            check(False, f"client_errors_propagate: {p} mid-stream", "no error")
        except stubenv.FakeAPIError as e:
            check(e.status_code == 503 and len(got) == 1 and isinstance(got[0], str),
                  f"client_errors_propagate: {p} mid-stream 503 after one chunk", got)
        stubenv.set_fake_ai(**{p: "timeout"})
        try:
            await get_client(p).complete(m, Prompt("s", "hi"))
            check(False, f"client_errors_propagate: {p} timeout", "no error")
        except TimeoutError:
            check(True, f"client_errors_propagate: {p} timeout raises TimeoutError")

    # ping: a tiny request; whisper pings through a short silent clip
    stubenv.clear_fake_ai()
    for p, m in {**models, "whisper": "whisper-1"}.items():
        c = get_client("openai" if p == "whisper" else p)
        before = len(outbox_lines())
        check(await c.ping(m) is None, f"ping: {p} returns None")
        new = [x for x in outbox_lines()[before:] if x.get("kind") == "ai_call"]
        check(len(new) == 1 and new[0]["model"] == m, f"ping: {p} makes exactly one call", new)
    check(stubenv.LAST_KWARGS["claude"]["max_tokens"] == 16 and "output_config" not in stubenv.LAST_KWARGS["claude"],
          "ping: claude max_tokens 16, no effort")
    stubenv.set_fake_ai(claude="auth", openai="auth")
    for p, m in (("claude", "claude-sonnet-5-6"), ("openai", "whisper-1"), ("openai", "gpt-4o-mini")):
        try:
            await get_client(p).ping(m)
            check(False, f"ping: {p}/{m} propagates SDK errors", "no error")
        except stubenv.FakeAPIError:
            check(True, f"ping: {p}/{m} propagates SDK errors")
    stubenv.clear_fake_ai()

    # finish mapping
    class R:  # stand-in for Gemini's FinishReason enum member
        def __init__(self, name):
            self.name = name

    om = {"length": "length", "content_filter": "filtered", "stop": "stop", "tool_calls": "stop", None: "stop"}
    check(all(openai_client.map_finish(raw) == want for raw, want in om.items()), "finish_map: openai")
    gm = {"MAX_TOKENS": "length", "SAFETY": "filtered", "PROHIBITED_CONTENT": "filtered", "BLOCKLIST": "filtered",
          "STOP": "stop", "OTHER": "stop", None: "stop"}
    check(all(gemini_client.map_finish(R(raw) if raw else None) == want for raw, want in gm.items())
          and gemini_client.map_finish("MAX_TOKENS") == "length", "finish_map: gemini (enum member or plain string)")
    cm = {"max_tokens": "length", "refusal": "refusal", "schema_enforcement_failed": "refusal", "end_turn": "stop",
          "stop_sequence": "stop", "tool_use": "stop", None: "stop"}
    with LogCapture("ai_providers") as cap:
        check(all(claude_client.map_finish(raw) == want for raw, want in cm.items()), "finish_map: claude")
        known = [r.getMessage() for r in cap.records]
        odd = [claude_client.map_finish(raw) for raw in ("pause_turn", "odd_reason_two", "pause_turn")]
    warned = [r.getMessage() for r in cap.at(logging.WARNING)]
    check(odd == ["stop"] * 3 and known == [] and len(warned) == 2
          and "pause_turn" in warned[0] and "odd_reason_two" in warned[1],
          "finish_map: claude, any other stop reason is a normal end, each logged once", (odd, known, warned))

    # gemini usage falls back to len // 4 when usage_metadata is missing; text blocks only for claude
    check(gemini_client.usage_of(None, 40, "x" * 80) == (10, 20) and gemini_client.usage_of(None, 3, "") == (0, 0),
          "gemini: usage falls back to len // 4")
    msg = NS(content=[NS(type="thinking", thinking="hmm"), NS(type="fallback"), NS(type="text", text="a"),
                      NS(type="text", text="b")], stop_reason="end_turn", usage=NS(input_tokens=3, output_tokens=4))
    check(claude_client.text_of(msg) == "ab" and claude_client.text_of(NS(content=[])) == "",
          "claude: text is the concatenation of text blocks only")

    # AI cost (A, B, C): the served model, cached tokens and the audio split, from each SDK's usage shape
    for p, m in models.items():
        stubenv.clear_fake_ai()
        done = await get_client(p).complete(m, Prompt("s", "hi"))
        finals = [x async for x in get_client(p).stream(m, Prompt("s", "hi")) if not isinstance(x, str)]
        check(done.served_model == m and finals and finals[-1].served_model == m and finals[-1].text == ""
              and finals[-1].input_tokens == stubenv.FAKE_USAGE[0] and not finals[-1].estimated,
              f"served_model: {p} complete and the stream's final Completion name the answering model",
              (done, finals))
    c = openai_client._with_usage("hi", "stop", NS(prompt_tokens=1000, completion_tokens=10,
                                                   prompt_tokens_details=NS(cached_tokens=400)),
                                  "gpt-4o-mini-2024-07-18", Prompt("s", "u"))
    check(c.input_tokens == 1000 and c.cached_input_tokens == 400 and c.output_tokens == 10
          and c.served_model == "gpt-4o-mini-2024-07-18" and not c.estimated,
          "openai usage: prompt_tokens_details.cached_tokens is the cached part of prompt_tokens; response.model served", c)
    c = openai_client._with_usage("abcdefgh", "stop", None, None, Prompt("ssss", "uuuu"))
    check(c.input_tokens == 2 and c.output_tokens == 2 and c.estimated,
          "openai usage: no usage -> len // 4 of prompt and answer, marked estimated", c)
    meta = NS(prompt_token_count=1000, candidates_token_count=20, thoughts_token_count=5, cached_content_token_count=300,
              prompt_tokens_details=[NS(modality=NS(value="AUDIO", name="AUDIO"), token_count=700),
                                     NS(modality="TEXT", token_count=300)])
    c = gemini_client.completion_of("x", None, meta, 0, "gemini-3.5-flash-lite", audio=True)
    check(c.input_tokens == 1000 and c.output_tokens == 25 and c.cached_input_tokens == 300 and c.audio_input_tokens == 700
          and c.served_model == "gemini-3.5-flash-lite" and not c.estimated,
          "gemini usage: cached_content_token_count, AUDIO tokens of prompt_tokens_details, model_version", c)
    c = gemini_client.completion_of("x", None, NS(prompt_token_count=1000, candidates_token_count=2), 0, None, audio=True)
    check(c.audio_input_tokens == 1000, "gemini usage: an audio request without a modality breakdown is all audio", c)
    c = gemini_client.completion_of("x", None, meta, 0, None)
    check(c.audio_input_tokens == 0, "gemini usage: a text request has no audio part", c)
    c = gemini_client.completion_of("xxxxxxxx", None, None, 40, None)
    check(c.estimated and c.input_tokens == 10 and c.output_tokens == 2,
          "gemini usage: no usage_metadata -> len // 4, marked estimated", c)
    try:
        from google.genai import types as gtypes
        real = gtypes.GenerateContentResponseUsageMetadata(
            prompt_token_count=50, candidates_token_count=1, prompt_tokens_details=[
                gtypes.ModalityTokenCount(modality=gtypes.MediaModality.AUDIO, token_count=40),
                gtypes.ModalityTokenCount(modality=gtypes.MediaModality.TEXT, token_count=10)])
        check(gemini_client.audio_tokens_of(real) == 40, "gemini usage: reads the real SDK's MediaModality.AUDIO")
    except Exception as e:  # noqa: BLE001
        check(False, "gemini usage: reads the real SDK's MediaModality.AUDIO", repr(e))
    msg = NS(content=[NS(type="text", text="a")], stop_reason="end_turn", model="claude-haiku-5-5",
             usage=NS(input_tokens=100, output_tokens=7, cache_read_input_tokens=1000, cache_creation_input_tokens=50))
    c = claude_client._completion(msg)
    check(c.input_tokens == 1150 and c.cached_input_tokens == 1000 and c.cache_write_tokens == 50 and c.output_tokens == 7
          and c.served_model == "claude-haiku-5-5",
          "claude usage: input_tokens + cache reads + cache writes, the cache parts apart, message.model served", c)
    c = claude_client._completion(NS(content=[NS(type="text", text="x" * 40)], stop_reason="refusal",
                                     model="claude-sonnet-5-6"), Prompt("s" * 100, "u" * 100))
    check(c.input_tokens == 50 and c.output_tokens == 10 and c.estimated and c.finish == "refusal",
          "claude usage: no usage -> len // 4 of the prompt and the answer, marked estimated (review M8)", c)


async def _gemini_server_timeout_header_checks():
    """Follow-up 2 (N1), no network: the real google-genai client builds each request, and the request is captured
    just before it would be sent. A 300 s request must still say X-Server-Timeout: 300 after 60 s calls."""
    from google.genai import client as genai_client_mod
    from google.genai import types as gtypes

    from ai_providers import runner as _runner
    from ai_providers.clients.base import get_client
    from ai_providers.types import Prompt, Target

    class _Stop(Exception):
        pass

    def real_client(**kw):
        """A real genai client (stubenv only swaps the package-level name) whose send step records and stops."""
        rc = genai_client_mod.Client(api_key="e2e-not-a-key", **kw)
        sent = []

        async def capture(http_request, http_options=None, stream=False):
            sent.append((dict(http_request.headers).get("X-Server-Timeout"), http_request.timeout))
            raise _Stop()
        rc._api_client._async_request = capture
        return rc, sent

    async def attempt(coro_or_gen):
        try:
            if hasattr(coro_or_gen, "__aiter__"):
                async for _ in coro_or_gen:
                    pass
            else:
                await coro_or_gen
        except _Stop:
            pass

    # what the fix avoids: with a client-level timeout, a call that does not override it writes X-Server-Timeout
    # into the client's shared headers, and a later 300 s request inherits that 60
    rc, sent = real_client(http_options=gtypes.HttpOptions(timeout=60_000))
    await attempt(rc.aio.models.generate_content(model="gemini-2.5-flash", contents="hi"))
    await attempt(rc.aio.models.generate_content(model="gemini-2.5-flash", contents="hi", config=gtypes.GenerateContentConfig(
        http_options=gtypes.HttpOptions(timeout=300_000))))
    check(sent == [("60", 60.0), ("60", 300.0)],
          "gemini_server_timeout_header: (SDK behaviour) a client-level timeout leaks X-Server-Timeout 60 into later "
          "requests", sent)

    # our client: no client-level timeout, every call passes its own
    gc = get_client("gemini")
    gc._models()  # make sure _sdk is keyed on the current key
    saved = gc._sdk
    rc, sent = real_client()
    gc._sdk = (saved[0], rc)
    try:
        await attempt(gc.stream("gemini-2.5-flash", Prompt("s", "hi")))
        await attempt(gc.ping("gemini-2.5-flash"))
        await attempt(gc.transcribe("gemini-2.5-flash", b"x", "a.mp3", None))
        await attempt(_runner.default_call(Prompt("s", "translate", max_tokens=8000), "insight_translation")(
            gc, Target("gemini", "gemini-2.5-pro")))
        await attempt(_runner.default_call(Prompt("s", "x", max_tokens=8000), "transaction_text")(
            gc, Target("gemini", "gemini-2.5-flash")))
        shared = dict(rc._api_client._http_options.headers or {})
    finally:
        gc._sdk = saved
    check(sent == [("60", 60.0), ("60", 60.0), ("60", 60.0), ("300", 300.0), ("60", 60.0)],
          "gemini_server_timeout_header: stream, ping and transcribe send 60; a later insight request still sends "
          "X-Server-Timeout 300 (and a transaction 60)", sent)
    check("X-Server-Timeout" not in shared,
          "gemini_server_timeout_header: the client's shared header dict is never written", sorted(shared))


def control_format_checks():
    """Task 6: the control file accepts provider@model keys and {"kind", "times"} values, and rejects typos."""
    for bad in ({"claud": "billing"}, {"claude": "billng"}, {"claude@": "billing"}, {"@x": "billing"},
                {"claude": {"kind": "billing", "times": 0}}, {"claude": {"kind": "nope", "times": 1}},
                {"claude": {"times": 1}}, {"claude": {"kind": "billing", "times": "2"}}, {"claude": 3}):
        try:
            stubenv.set_fake_ai(**bad)
            check(False, f"set_fake_ai_validates: {bad!r} rejected", "no error")
        except ValueError:
            check(True, f"set_fake_ai_validates: {bad!r} rejected")
    try:
        stubenv.set_fake_ai(**{"claude@claude-typo": "model_not_found", "openai": {"kind": "rate_limit", "times": 1},
                               "gemini": {"kind": "server"}})
        check(True, "set_fake_ai_validates: model keys and kind/times values accepted")
    except ValueError as e:
        check(False, "set_fake_ai_validates: model keys and kind/times values accepted", repr(e))
    stubenv.clear_fake_ai()

    # provider@model applies to that model only; a model entry wins over the provider entry
    stubenv.set_fake_ai(**{"claude@claude-typo": "model_not_found", "claude": "server"})
    try:
        stubenv._begin("claude", "test", "claude-typo")
        got = "no error"
    except stubenv.FakeAPIError as e:
        got = e.status_code
    check(got == 404, "control_model_key: claude@claude-typo -> 404", got)
    try:
        stubenv._begin("claude", "test", "claude-sonnet-5-6")
        got = "no error"
    except stubenv.FakeAPIError as e:
        got = e.status_code
    check(got == 529, "control_model_key: other claude models use the provider entry", got)

    # {"kind", "times"}: fails `times` calls, then succeeds
    stubenv.set_fake_ai(claude={"kind": "rate_limit", "times": 2})
    got = []
    for _ in range(3):
        try:
            got.append(stubenv._begin("claude", "test", "claude-sonnet-5-6"))
        except stubenv.FakeAPIError as e:
            got.append(e.status_code)
    check(got == [429, 429, None], "control_times: two failures then success", got)
    stubenv.clear_fake_ai()


def _outbox_ai_calls(before):
    return [x for x in outbox_lines()[before:] if x.get("kind") == "ai_call"]


def without_token(body):
    """A transcribe-audio answer without its voice_token: the part that does not change from run to run."""
    return {k: v for k, v in body.items() if k != "voice_token"}


async def runner_checks():
    """Task 6: the runner (fallback, cool-off, usage tracking, status), in-process against the fakes."""
    from sqlalchemy import delete, insert, select

    from ai_providers import health, settings
    from sql import ai_settings
    from sql.db import execute, fetch_all
    from sql.tables import ai_provider_status, ai_usage, users

    saved = (settings._env, dict(settings._env_units), settings._panel)
    uid = "t6-runner-user"
    await execute(delete(users).where(users.c.id == uid))
    await execute(insert(users).values(id=uid, name="t6", email="t6-runner@x.test", password="x"))
    health.reset()
    try:
        settings.set_panel_cache({})
        settings.reload_env({})
        await _runner_checks(uid)
    finally:
        stubenv.clear_fake_ai()
        health.reset()
        try:
            for f in ("chat", "insight_weekly"):
                await ai_settings.delete_feature_setting(f)
            await execute(ai_provider_status.delete())
            # ai_usage.user_id is ON DELETE SET NULL, so deleting the user does not remove its rows: delete them first
            await execute(delete(ai_usage).where(ai_usage.c.user_id == uid))
            await execute(delete(users).where(users.c.id == uid))
        finally:
            settings._env, settings._panel = saved[0], saved[2]
            settings._env_units.clear()
            settings._env_units.update(saved[1])

    rows = await fetch_all(select(ai_usage.c.id).where(ai_usage.c.user_id == uid))
    check(rows == [], "runner: test usage rows cleaned up", rows)


async def _runner_checks(uid):
    from sqlalchemy import select

    from ai_providers import health, runner, settings
    from ai_providers.errors import AllProvidersFailed, UnusableAnswer
    from ai_providers.types import FeatureSetting, Prompt, Target
    from ai_usage_models import AIProviderType
    from ai_usage_service import PRICING
    from sql import ai_settings
    from sql.db import fetch_all
    from sql.tables import ai_usage

    T = Target
    claude_main = FeatureSetting(T("claude", "claude-sonnet-5-6"), None, "panel")

    async def usage_rows():
        return await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid).order_by(*USAGE_ORDER))

    async def go(setting=claude_main, feature="chat", prompt=None, parse=None, background=False, **fakes):
        """Save the panel setting, configure the fakes, run once. Returns (result or exception, providers called)."""
        await settings.save_panel(feature, setting, "t6@x")
        stubenv.set_fake_ai(**fakes) if fakes else stubenv.clear_fake_ai()
        before = len(outbox_lines())
        kw = {"parse": parse} if parse else {}
        try:
            out = await runner.run(feature, user_id=uid, call=runner.default_call(prompt or Prompt("s", "u"), feature),
                                   background=background, **kw)
        except Exception as e:  # noqa: BLE001
            out = e
        return out, [x.get("provider") for x in _outbox_ai_calls(before)]

    def parse_json(c):
        try:
            return json.loads(c.text)
        except ValueError as e:
            raise UnusableAnswer("bad json") from e

    # enum and pricing
    check(AIProviderType("claude") == AIProviderType.CLAUDE and AIProviderType.CLAUDE.value == "claude",
          "usage: AIProviderType.CLAUDE")
    # input/output unchanged; the cache rates and Haiku's long-prompt rate card were added with the AI cost fix
    check({m: (p["input"], p["output"]) for m, p in PRICING.get("claude", {}).items()}
          == {"claude-sonnet-5-6": (2.00, 10.00), "claude-sonnet-5-5": (2.00, 10.00), "claude-haiku-5-5": (0.10, 0.50),
              "claude-opus-5-6": (4.00, 20.00), "claude-opus-5-5": (4.00, 20.00)},
          "usage: PRICING['claude'] input/output", PRICING.get("claude"))

    # the happy path: the main provider answers, effort goes to claude, usage is tracked without fallback
    health.reset()
    n0 = len(await usage_rows())
    r, called = await go()
    ok = isinstance(r, runner.RunResult)
    check(ok and r.target == T("claude", "claude-sonnet-5-6") and r.fallback_from is None and called == ["claude"]
          and r.value.text == stubenv.FAKE_REPLY and r.completion.input_tokens == 10,
          "run: the main provider answers", (r, called))
    check(stubenv.LAST_KWARGS["claude"].get("output_config", {}).get("effort") == "low",
          "default_call: passes CLAUDE_EFFORT to claude", stubenv.LAST_KWARGS["claude"].get("output_config"))
    rows = await usage_rows()
    check(len(rows) == n0 + 1 and rows[-1]["provider"] == "claude" and rows[-1]["fallback_from"] is None
          and rows[-1]["feature_type"] == "chat" and rows[-1]["total_tokens"] == 15
          and float(rows[-1]["estimated_cost_usd"]) > 0, "run: usage row for claude, no fallback", rows[-1:])

    # fallback_on_billing
    health.reset()
    r, called = await go(claude="billing")
    check(isinstance(r, runner.RunResult) and r.target.provider == "openai" and r.fallback_from == "claude"
          and called == ["claude", "openai"], "fallback_on_billing: openai answers, fallback_from claude", (r, called))
    rows = await usage_rows()
    check(rows and rows[-1]["provider"] == "openai" and rows[-1]["fallback_from"] == "claude"
          and rows[-1]["model_name"] == "gpt-4o-mini", "fallback_on_billing: usage row openai, fallback_from claude", rows[-1:])
    check(not health.is_available(T("claude", "claude-haiku-5-5")), "fallback_on_billing: claude cools off provider-wide")

    # fallback_each_kind
    for kind in ("auth", "rate_limit", "server", "timeout", "model_not_found", "refusal", "empty", "bad_json"):
        health.reset()
        extra = {"parse": parse_json, "prompt": Prompt("s", "u", json_schema={"type": "object"})} if kind == "bad_json" else {}
        r, called = await go(claude=kind, **extra)
        check(isinstance(r, runner.RunResult) and r.target.provider == "openai" and r.fallback_from == "claude"
              and called == ["claude", "openai"], f"fallback_each_kind: {kind}", (r, called))
    rows = await usage_rows()
    check(rows[-1]["fallback_from"] == "claude" and rows[-1]["provider"] == "openai", "fallback_each_kind: usage rows")

    # a refusal is recorded as kind "refusal", an empty answer as "unusable"
    health.reset()
    r, _ = await go(setting=FeatureSetting(T("claude", "claude-sonnet-5-6"), (), "panel"), claude="refusal")
    check(isinstance(r, AllProvidersFailed) and [f.kind for f in r.failures] == ["refusal"],
          "run: refusal failure kind", r)
    check(health.is_available(T("claude", "claude-sonnet-5-6")), "health_unchanged: refusal does not cool the target")
    r, _ = await go(setting=FeatureSetting(T("claude", "claude-sonnet-5-6"), (), "panel"), claude="empty")
    check(isinstance(r, AllProvidersFailed) and [f.kind for f in r.failures] == ["unusable"],
          "run: empty answer failure kind unusable", r)
    check(health.is_available(T("claude", "claude-sonnet-5-6")), "health_unchanged: unusable does not cool the target")

    # R11: a provider-wide failure skips the provider's later targets in the same request
    health.reset()
    two_claudes = FeatureSetting(T("claude", "claude-sonnet-5-6"),
                                 (T("claude", "claude-haiku-5-5"), T("openai", "gpt-4o-mini")), "panel")
    r, called = await go(setting=two_claudes, claude="billing")
    check(isinstance(r, runner.RunResult) and r.target == T("openai", "gpt-4o-mini") and r.fallback_from == "claude"
          and called == ["claude", "openai"], "recheck_availability: billing skips claude-haiku in the same request",
          (r, called))
    health.reset()
    r, called = await go(setting=two_claudes, **{"claude@claude-sonnet-5-6": "model_not_found"})
    check(isinstance(r, runner.RunResult) and r.target == T("claude", "claude-haiku-5-5")
          and called == ["claude", "claude"], "recheck_availability: a model-scoped failure still tries the other model",
          (r, called))

    # no_fallback_on_bad_request: the request itself is wrong, so no other provider is tried and nothing cools
    health.reset()
    n0 = len(await usage_rows())
    r, called = await go(claude="bad_request")
    check(isinstance(r, stubenv.FakeAPIError) and r.status_code == 400 and called == ["claude"],
          "no_fallback_on_bad_request: the error propagates, no openai or gemini call", (r, called))
    check(health.is_available(T("claude", "claude-sonnet-5-6")) and len(await usage_rows()) == n0,
          "no_fallback_on_bad_request: no cool-off and no usage row")

    # a parse error that is not UnusableAnswer is a bug in our code: it propagates
    health.reset()

    def parse_crash(c):
        raise KeyError("oops")
    r, called = await go(parse=parse_crash)
    check(isinstance(r, KeyError) and called == ["claude"], "run: a parse crash propagates without fallback", (r, called))

    # no_backups_fails
    health.reset()
    n0 = len(await usage_rows())
    r, called = await go(setting=FeatureSetting(T("claude", "claude-sonnet-5-6"), (), "panel"), claude="billing")
    check(isinstance(r, AllProvidersFailed) and len(r.failures) == 1 and r.failures[0].kind == "billing"
          and r.failures[0].provider == "claude" and called == ["claude"], "no_backups_fails: one billing failure", (r, called))
    check(len(await usage_rows()) == n0, "no_backups_fails: no usage row")

    # every provider failing raises AllProvidersFailed with one failure each, in chain order
    health.reset()
    r, called = await go(claude="rate_limit", openai="rate_limit", gemini="rate_limit")
    check(isinstance(r, AllProvidersFailed) and [f.provider for f in r.failures] == ["claude", "openai", "gemini"]
          and r.all_rate_limited, "run: all providers failing -> AllProvidersFailed in chain order", r)

    # all targets cooling: still tried in order
    r, called = await go()
    check(isinstance(r, runner.RunResult) and r.target.provider == "claude" and called == ["claude"],
          "run: when every target is cooling, the chain is still tried in order", (r, called))

    # not_configured_main_skipped
    health.reset()
    old_key = os.environ.pop("ANTHROPIC_API_KEY", None)
    try:
        r, called = await go()
    finally:
        if old_key is not None:
            os.environ["ANTHROPIC_API_KEY"] = old_key
    check(isinstance(r, runner.RunResult) and r.target.provider == "openai" and r.fallback_from == "claude"
          and called == ["openai"], "not_configured_main_skipped: answers from openai, claude never called", (r, called))
    health.reset()
    old_key = os.environ.pop("ANTHROPIC_API_KEY", None)
    try:
        r, called = await go(setting=FeatureSetting(T("claude", "claude-sonnet-5-6"), (), "panel"))
    finally:
        if old_key is not None:
            os.environ["ANTHROPIC_API_KEY"] = old_key
    check(isinstance(r, AllProvidersFailed) and [f.kind for f in r.failures] == ["not_configured"] and called == [],
          "not_configured: with no backups the feature fails", r)
    check(health.is_available(T("claude", "claude-sonnet-5-6")),
          "health_unchanged: not_configured does not cool the target")

    # F5: an unconfigured main never counts as "available", so a cooling backup is still tried (all unhealthy -> in order)
    health.reset()
    one_backup = FeatureSetting(T("claude", "claude-sonnet-5-6"), (T("openai", "gpt-4o-mini"),), "panel")
    await settings.save_panel("chat", one_backup, "t6@x")
    health.mark_failure(runner.ProviderFailure("openai", "gpt-4o-mini", "rate_limit", "429"))
    old_key = os.environ.pop("ANTHROPIC_API_KEY", None)
    try:
        listed = list(runner._targets("chat"))
        r, called = await go(setting=one_backup)
    finally:
        if old_key is not None:
            os.environ["ANTHROPIC_API_KEY"] = old_key
    check(listed == [T("claude", "claude-sonnet-5-6"), T("openai", "gpt-4o-mini")],
          "unconfigured_main_cooling_backup: _targets falls back to the whole chain in order", listed)
    check(isinstance(r, runner.RunResult) and r.target == T("openai", "gpt-4o-mini") and r.fallback_from == "claude"
          and called == ["openai"], "unconfigured_main_cooling_backup: the cooling backup still answers", (r, called))
    health.reset()
    health.mark_failure(runner.ProviderFailure("openai", "gpt-4o-mini", "rate_limit", "429"))
    listed = list(runner._targets("chat"))
    check(listed == [T("claude", "claude-sonnet-5-6")],
          "unconfigured_main_cooling_backup: with a configured main the cooling backup is still skipped", listed)

    # F1: a model-level 400 (OpenAI "Invalid model" / unsupported max_tokens) falls back, cools only that pair and
    # shows in the provider status
    for kind in ("invalid_model", "unsupported_param", "unsupported_value"):
        health.reset()
        await execute_status_delete()
        oai_main = FeatureSetting(T("openai", "gpt-5-mini"), (T("gemini", "gemini-2.5-flash"),), "panel")
        r, called = await go(setting=oai_main, **{"openai@gpt-5-mini": kind})
        st = await ai_settings.get_provider_status()
        check(isinstance(r, runner.RunResult) and r.target == T("gemini", "gemini-2.5-flash") and r.fallback_from == "openai"
              and called == ["openai", "gemini"], f"model_level_400_falls_back: {kind} -> gemini answers", (r, called))
        check(not health.is_available(T("openai", "gpt-5-mini")) and health.is_available(T("openai", "gpt-4o-mini")),
              f"model_level_400_falls_back: {kind} cools only openai/gpt-5-mini")
        check((st.get("openai") or {}).get("last_error"), f"model_level_400_falls_back: {kind} is persisted to the status",
              st.get("openai"))

    # cooled_target_skipped_next_time (the fakes are cleared: claude would answer if it were called)
    health.reset()
    await go(claude="billing")
    r, called = await go()
    check(isinstance(r, runner.RunResult) and r.target.provider == "openai" and "claude" not in called,
          "cooled_target_skipped_next_time: claude is not called while cooling", (r, called))

    # model_typo_scoped
    health.reset()
    r, called = await go(setting=FeatureSetting(T("claude", "claude-typo"), None, "panel"),
                         **{"claude@claude-typo": "model_not_found"})
    check(isinstance(r, runner.RunResult) and r.target.provider == "openai" and r.fallback_from == "claude"
          and called == ["claude", "openai"], "model_typo_scoped: chat falls back from the typo'd model", (r, called))
    # the control file keeps the typo entry: it must not affect claude-sonnet-5-6
    r, called = await go(setting=FeatureSetting(T("claude", "claude-sonnet-5-6"), None, "panel"), feature="insight_weekly",
                         **{"claude@claude-typo": "model_not_found"})
    check(isinstance(r, runner.RunResult) and r.target == T("claude", "claude-sonnet-5-6") and r.fallback_from is None
          and called == ["claude"], "model_typo_scoped: insight_weekly on claude-sonnet-5-6 still answers from claude",
          (r, called))
    check(not health.is_available(T("claude", "claude-typo")) and health.is_available(T("claude", "claude-sonnet-5-6")),
          "model_typo_scoped: only the typo'd pair cools off")
    await settings.clear_panel("insight_weekly")

    # background_retries_rate_limit (asyncio.sleep is patched to a no-op that records the delays)
    health.reset()
    sleeps = []
    real_sleep = asyncio.sleep

    async def fake_sleep(delay, *a, **k):
        sleeps.append(delay)
        await real_sleep(0)
    asyncio.sleep = fake_sleep
    try:
        r, called = await go(background=True, claude={"kind": "rate_limit", "times": 2})
    finally:
        asyncio.sleep = real_sleep
    check(isinstance(r, runner.RunResult) and r.target.provider == "claude" and r.fallback_from is None
          and called == ["claude", "claude", "claude"] and sleeps == [5, 10],
          "background_retries_rate_limit: claude answers on the third try", (r, called, sleeps))
    check(health.is_available(T("claude", "claude-sonnet-5-6")), "background_retries_rate_limit: no cool-off after success")
    health.reset()
    r, called = await go(claude={"kind": "rate_limit", "times": 1})
    check(isinstance(r, runner.RunResult) and r.target.provider == "openai" and called == ["claude", "openai"],
          "run: without background a rate limit falls back at once", (r, called))
    health.reset()
    asyncio.sleep = fake_sleep
    sleeps.clear()
    try:
        r, called = await go(background=True, claude="rate_limit")
    finally:
        asyncio.sleep = real_sleep
    check(isinstance(r, runner.RunResult) and r.target.provider == "openai" and r.fallback_from == "claude"
          and called == ["claude", "claude", "claude", "openai"] and sleeps == [5, 10],
          "background: three rate limits, then the next target", (r, called, sleeps))

    # streams
    async def go_stream(**fakes):
        await settings.save_panel("chat", claude_main, "t6@x")
        stubenv.set_fake_ai(**fakes) if fakes else stubenv.clear_fake_ai()
        before = len(outbox_lines())
        items, err = [], None
        try:
            async for x in runner.run_stream("chat", user_id=uid, prompt=Prompt("s", "u")):
                items.append(x)
        except Exception as e:  # noqa: BLE001
            err = e
        return items, err, [x.get("provider") for x in _outbox_ai_calls(before)]

    health.reset()
    items, err, called = await go_stream()
    chunks, last = items[:-1], items[-1] if items else None
    check(err is None and len(chunks) >= 2 and all(isinstance(c, str) for c in chunks)
          and isinstance(last, runner.RunResult) and last.value == stubenv.FAKE_REPLY == "".join(chunks)
          and last.target.provider == "claude" and last.fallback_from is None and last.completion.input_tokens == 10,
          "run_stream: chunks then one RunResult", (items, err))

    health.reset()
    n0 = len(await usage_rows())
    items, err, called = await go_stream(claude="server")
    last = items[-1] if items else None
    check(err is None and isinstance(last, runner.RunResult) and last.target.provider == "openai"
          and last.fallback_from == "claude" and "".join(items[:-1]) == stubenv.FAKE_REPLY
          and called == ["claude", "openai"], "stream_fallback_before_first_chunk", (items, err, called))
    rows = await usage_rows()
    check(len(rows) == n0 + 1 and rows[-1]["provider"] == "openai" and rows[-1]["fallback_from"] == "claude",
          "run_stream: tracks usage with fallback_from", rows[-1:])

    for kind in ("refusal", "empty"):
        health.reset()
        items, err, called = await go_stream(claude=kind)
        last = items[-1] if items else None
        check(err is None and isinstance(last, runner.RunResult) and last.target.provider == "openai"
              and last.fallback_from == "claude" and called == ["claude", "openai"],
              f"run_stream: {kind} before any chunk falls back", (items, err, called))

    health.reset()
    n0 = len(await usage_rows())
    items, err, called = await go_stream(claude="fail_mid_stream")
    check(isinstance(err, stubenv.FakeAPIError) and len(items) == 1 and isinstance(items[0], str)
          and called == ["claude"], "stream_no_fallback_after_chunk: one chunk, then the error; no openai call",
          (items, err, called))
    await asyncio.gather(*runner.pending_usage_writes())
    rows = await usage_rows()
    check(len(rows) == n0 + 1 and rows[-1]["provider"] == "claude" and rows[-1]["outcome"] == "cancelled"
          and rows[-1]["cost_estimated"] is True and rows[-1]["input_tokens"] == len("su") // 4
          and rows[-1]["output_tokens"] == len(items[0]) // 4 and rows[-1]["fallback_from"] is None,
          "stream_error_after_chunk_records_usage: one 'cancelled' row with estimated tokens (the provider billed it)",
          rows[n0:])

    # a provider failure after the first chunk still counts: status records it, and two in a row cool claude
    health.reset()
    await execute_status_delete()
    items, err, called = await go_stream(claude="fail_mid_stream")
    st = await ai_settings.get_provider_status()
    check(isinstance(err, stubenv.FakeAPIError) and (st.get("claude") or {}).get("last_error"),
          "stream_mid_failure_recorded: claude last_error is persisted", st.get("claude"))
    check(health.is_available(T("claude", "claude-sonnet-5-6")),
          "stream_mid_failure_recorded: one server failure does not cool yet")
    items, err, called = await go_stream(claude="fail_mid_stream")
    check(isinstance(err, stubenv.FakeAPIError) and called == ["claude"]
          and not health.is_available(T("claude", "claude-sonnet-5-6")),
          "stream_mid_failure_recorded: a second mid-stream 503 cools claude (server streak)", (err, called))
    items, err, called = await go_stream()
    check(isinstance(items[-1] if items else None, runner.RunResult) and items[-1].target.provider == "openai"
          and "claude" not in called, "stream_mid_failure_recorded: the next stream skips the cooled claude", called)

    # an unusable answer after a chunk was yielded propagates instead of switching provider
    health.reset()
    from ai_providers.clients.base import get_client
    claude_client = get_client("claude")

    async def chunk_then_unusable(model, prompt, *, effort=None):
        yield "partial "
        raise UnusableAnswer("late")
    claude_client.stream = chunk_then_unusable
    try:
        items, err, called = await go_stream()
    finally:
        del claude_client.stream
    check(isinstance(err, UnusableAnswer) and items == ["partial "] and called == [],
          "stream_unusable_after_chunk: propagates, no other provider is called", (items, err, called))

    # R11 for streams too
    health.reset()
    await settings.save_panel("chat", two_claudes, "t6@x")
    stubenv.set_fake_ai(claude="billing")
    before = len(outbox_lines())
    items = [x async for x in runner.run_stream("chat", user_id=uid, prompt=Prompt("s", "u"))]
    called = [x.get("provider") for x in _outbox_ai_calls(before)]
    check(isinstance(items[-1], runner.RunResult) and items[-1].target.provider == "openai" and called == ["claude", "openai"],
          "recheck_availability: run_stream skips claude-haiku after a billing failure", called)

    health.reset()
    items, err, called = await go_stream(claude="bad_request")
    check(isinstance(err, stubenv.FakeAPIError) and items == [] and called == ["claude"],
          "run_stream: a request-level error propagates without fallback", (items, err, called))

    # status_persisted_redacted
    health.reset()
    await execute_status_delete()
    r, called = await go(claude="echo_key")
    st = await ai_settings.get_provider_status()
    err_text = (st.get("claude") or {}).get("last_error")
    check(isinstance(r, runner.RunResult) and err_text and "sk-e2e" not in err_text and "[redacted]" in err_text,
          "status_persisted_redacted: claude last_error has no key", err_text)
    check((st.get("openai") or {}).get("last_success_at") is not None, "status: openai last_success_at recorded", st)

    # no user: no usage row
    health.reset()
    stubenv.clear_fake_ai()
    n0 = len(await usage_rows())
    r = await runner.run("chat", user_id=None, call=runner.default_call(Prompt("s", "u"), "chat"))
    check(isinstance(r, runner.RunResult) and len(await usage_rows()) == n0, "run: user_id None tracks nothing")

    await _cost_runner_checks(uid, usage_rows, go, go_stream, parse_json, claude_main)

    # the package exports the runner
    import ai_providers
    check(all(hasattr(ai_providers, n) for n in ("run", "run_stream", "Prompt", "Completion", "Target",
                                                  "AllProvidersFailed", "UnusableAnswer", "RunResult")),
          "ai_providers re-exports the runner API")


async def _cost_runner_checks(uid, usage_rows, go, go_stream, parse_json, claude_main):
    """AI cost fix: streams cut short still record usage once; billed-but-rejected answers record a row."""
    from contextlib import aclosing

    from ai_providers import health, runner, settings
    from ai_providers.clients.base import get_client
    from ai_providers.errors import AllProvidersFailed, UnusableAnswer
    from ai_providers.types import Completion, FeatureSetting, Prompt, Target

    T = Target
    big = Prompt("s" * 400, "u" * 400)  # 800 characters: 200 estimated input tokens

    async def new_rows(n0):
        await asyncio.gather(*runner.pending_usage_writes())
        return (await usage_rows())[n0:]

    async def start(**fakes):
        health.reset()
        await settings.save_panel("chat", claude_main, "t6@x")
        stubenv.set_fake_ai(**fakes) if fakes else stubenv.clear_fake_ai()
        return len(await usage_rows())

    # the consumer closes the stream after 2 chunks: one 'cancelled' row with estimated tokens
    n0 = await start()
    gen = runner.run_stream("chat", user_id=uid, prompt=big)
    got = [await gen.__anext__(), await gen.__anext__()]
    await gen.aclose()
    await gen.aclose()  # closing again changes nothing
    rows = await new_rows(n0)
    check(len(rows) == 1 and rows[0]["provider"] == "claude" and rows[0]["model_name"] == "claude-sonnet-5-6"
          and rows[0]["outcome"] == "cancelled" and rows[0]["cost_estimated"] is True
          and rows[0]["input_tokens"] == 200 and rows[0]["output_tokens"] == len("".join(got)) // 4
          and rows[0]["fallback_from"] is None and float(rows[0]["estimated_cost_usd"]) > 0,
          "stream_closed_after_2_chunks: exactly one 'cancelled' row, tokens estimated from the prompt and the text sent",
          (got, rows))
    check(health.is_available(T("claude", "claude-sonnet-5-6")), "stream_closed_after_2_chunks: no cool-off")

    # the request task is cancelled mid-stream: the row is still written (scheduled, not awaited in the cancel path)
    n0 = await start(claude="slow")
    got = []

    async def consume():
        async with aclosing(runner.run_stream("chat", user_id=uid, prompt=big)) as items:
            async for x in items:
                got.append(x)
    task = asyncio.create_task(consume())
    for _ in range(100):
        if got:
            break
        await asyncio.sleep(0.05)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    rows = await new_rows(n0)
    check(len(got) == 1 and len(rows) == 1 and rows[0]["outcome"] == "cancelled" and rows[0]["input_tokens"] == 200
          and rows[0]["output_tokens"] == len(got[0]) // 4,
          "stream_cancelled_mid_stream: the cancelled request still records one 'cancelled' row", (got, rows))

    # a stream that completes records exactly one row, with the provider's real usage
    n0 = await start()
    items = [x async for x in runner.run_stream("chat", user_id=uid, prompt=big)]
    rows = await new_rows(n0)
    check(isinstance(items[-1], runner.RunResult) and len(rows) == 1 and rows[0]["outcome"] == "used"
          and rows[0]["input_tokens"] == stubenv.FAKE_USAGE[0] and rows[0]["output_tokens"] == stubenv.FAKE_USAGE[1]
          and rows[0]["cost_estimated"] is False and rows[0]["served_model"] == "claude-sonnet-5-6",
          "stream_completed: exactly one 'used' row with the provider's usage and the served model", rows)
    # closed right after the RunResult: still one row
    n0 = await start()
    gen = runner.run_stream("chat", user_id=uid, prompt=big)
    async for x in gen:
        if isinstance(x, runner.RunResult):
            break
    await gen.aclose()
    rows = await new_rows(n0)
    check(len(rows) == 1 and rows[0]["outcome"] == "used", "stream_closed_after_result: no second row", rows)

    # nothing yielded: no extra row (closed before the first chunk, or every provider failed)
    n0 = await start()
    gen = runner.run_stream("chat", user_id=uid, prompt=big)
    await gen.aclose()
    await settings.save_panel("chat", FeatureSetting(T("claude", "claude-sonnet-5-6"), (), "panel"), "t6@x")
    stubenv.set_fake_ai(claude="server")
    try:
        [x async for x in runner.run_stream("chat", user_id=uid, prompt=big)]
        err = None
    except AllProvidersFailed as e:
        err = e
    rows = await new_rows(n0)
    check(isinstance(err, AllProvidersFailed) and rows == [],
          "stream_nothing_yielded: no row when closed before a chunk or when every provider failed", (err, rows))

    # E: a refused answer was billed: a 'rejected' row, then the backup's 'used' row; an HTTP error records nothing
    n0 = await start()
    r, called = await go(claude="refusal")
    rows = await new_rows(n0)
    check(isinstance(r, runner.RunResult) and called == ["claude", "openai"]
          and [(x["provider"], x["outcome"], x["fallback_from"]) for x in rows]
          == [("claude", "rejected", None), ("openai", "used", "claude")]
          and float(rows[0]["estimated_cost_usd"]) > 0,
          "rejected_answer_recorded: refusal -> claude 'rejected' row + openai 'used' row (fallback_from claude)",
          [(x["provider"], x["outcome"], x["fallback_from"]) for x in rows])
    n0 = await start()
    r, called = await go(claude="bad_json", parse=parse_json, prompt=Prompt("s", "u", json_schema={"type": "object"}))
    rows = await new_rows(n0)
    check([(x["provider"], x["outcome"]) for x in rows] == [("claude", "rejected"), ("openai", "used")],
          "rejected_answer_recorded: a parse that raises UnusableAnswer records the billed answer as rejected",
          [(x["provider"], x["outcome"]) for x in rows])
    n0 = await start()
    r, called = await go(claude="server")
    rows = await new_rows(n0)
    check(isinstance(r, runner.RunResult) and [(x["provider"], x["outcome"]) for x in rows] == [("openai", "used")],
          "http_error_not_recorded: a 503 attempt writes no row; only the answer used", rows)
    n0 = await start()
    items, err, called = await go_stream(claude="empty")
    rows = await new_rows(n0)
    check(err is None and [(x["provider"], x["outcome"], x["fallback_from"]) for x in rows]
          == [("claude", "rejected", None), ("openai", "used", "claude")],
          "rejected_answer_recorded: an empty streamed answer before any chunk is 'rejected', the backup 'used'",
          [(x["provider"], x["outcome"], x["fallback_from"]) for x in rows])
    check(health.is_available(T("claude", "claude-sonnet-5-6")), "rejected_answer_recorded: no cool-off")

    # a `call` that gives up after billed requests passes them on its UnusableAnswer
    n0 = await start()
    await settings.save_panel("chat", FeatureSetting(T("claude", "claude-sonnet-5-6"), (), "panel"), "t6@x")

    async def gives_up(client, t):
        raise UnusableAnswer("cut off", completion=Completion("", 100, 50, "stop", cached_input_tokens=20))
    try:
        await runner.run("chat", user_id=uid, call=gives_up)
        err = None
    except AllProvidersFailed as e:
        err = e
    rows = await new_rows(n0)
    check(isinstance(err, AllProvidersFailed) and len(rows) == 1 and rows[0]["outcome"] == "rejected"
          and rows[0]["input_tokens"] == 100 and rows[0]["output_tokens"] == 50 and rows[0]["cached_input_tokens"] == 20,
          "rejected_answer_recorded: UnusableAnswer(completion=...) from a call is recorded", rows)

    # review M4: the request is cancelled while the success's usage INSERT is in flight: exactly one row, never two
    import sql.ai_usage as ai_usage_sql
    real_insert = ai_usage_sql.insert_usage
    entered = asyncio.Event()

    async def slow_insert(doc):
        entered.set()
        await asyncio.sleep(0.3)
        await real_insert(doc)
    async def stream_request():
        return [x async for x in runner.run_stream("chat", user_id=uid, prompt=big)]

    async def run_request():
        return await runner.run("chat", user_id=uid, call=runner.default_call(big, "chat"))
    from sql import ai_settings
    for label, request in (("run_stream", stream_request), ("run", run_request)):
        n0 = await start()
        await execute_status_delete()
        entered.clear()
        ai_usage_sql.insert_usage = slow_insert
        try:
            task = asyncio.create_task(request())
            await asyncio.wait_for(entered.wait(), 10)
            task.cancel()
            try:
                await task
                cancelled = False
            except asyncio.CancelledError:
                cancelled = True
            rows = await new_rows(n0)
        finally:
            ai_usage_sql.insert_usage = real_insert
        check(cancelled and len(rows) == 1 and rows[0]["outcome"] == "used"
              and rows[0]["input_tokens"] == stubenv.FAKE_USAGE[0],
              f"success_write_survives_cancel: {label} cancelled during the usage INSERT still writes exactly one "
              "'used' row (M4)", (cancelled, rows))
        check(health.is_available(T("claude", "claude-sonnet-5-6")), f"success_write_survives_cancel: {label} no cool-off")
        st = await ai_settings.get_provider_status()
        check((st.get("claude") or {}).get("last_success_at") is not None,
              f"success_write_survives_cancel: {label} cancelled during the usage INSERT still saves the provider's "
              "last success (N1)", st)

    # review M6: the translation's cut-off retry writes one row per request, each priced on its own: 2.5 Pro's
    # long-prompt rate applies per request (150k-token chunks stay on the base rate although they sum past 200k)
    import insights_service as ins
    gc = get_client("gemini")
    script = []

    async def scripted_complete(model, prompt, *, effort=None, timeout=None):
        step = script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step
    await settings.save_panel("insight_translation", FeatureSetting(T("gemini", "gemini-2.5-pro"), (), "panel"), "t6@x")
    try:
        health.reset()
        stubenv.clear_fake_ai()
        n0 = len(await usage_rows())
        n_chunks = len(ins._split_markdown_sections(LONG_INSIGHT))
        script[:] = ([Completion("cut", 150_000, 1000, "length", served_model="gemini-2.5-pro")]
                     + [Completion(f"part {i}", 150_000, 2000, "stop", served_model="gemini-2.5-pro")
                        for i in range(n_chunks)])
        gc.complete = scripted_complete
        r = await runner.run("insight_translation", user_id=uid, call=ins._translation_call(LONG_INSIGHT))
        rows = await new_rows(n0)
        per_request = round((150_000 * 1.25 + 2000 * 10.00) / 1e6, 6)
        check(isinstance(r, runner.RunResult) and n_chunks > 1
              and [(x["outcome"], x["input_tokens"]) for x in rows]
              == [("rejected", 150_000)] + [("used", 150_000)] * n_chunks
              and float(rows[0]["estimated_cost_usd"]) == round((150_000 * 1.25 + 1000 * 10.00) / 1e6, 6)
              and all(float(x["estimated_cost_usd"]) == per_request for x in rows[1:]),
              "translation_rows_per_request: the cut-off attempt 'rejected', each chunk 'used', each at the base "
              "2.5 Pro rate (M6)", [(x["outcome"], x["input_tokens"], float(x["estimated_cost_usd"])) for x in rows])

        # a later chunk fails with an HTTP error: the requests billed before it are recorded as 'rejected'
        health.reset()
        n0 = len(await usage_rows())
        script[:] = [Completion("cut", 1000, 100, "length"), Completion("part 0", 500, 50, "stop"),
                     stubenv.FakeAPIError(503, None, "The service is unavailable")]
        try:
            await runner.run("insight_translation", user_id=uid, call=ins._translation_call(LONG_INSIGHT))
            err = None
        except AllProvidersFailed as e:
            err = e
        rows = await new_rows(n0)
        check(isinstance(err, AllProvidersFailed) and [(x["outcome"], x["input_tokens"]) for x in rows]
              == [("rejected", 1000), ("rejected", 500)],
              "translation_rows_per_request: chunks billed before an HTTP error are recorded 'rejected'; the failed "
              "request is not (M6)", [(x["outcome"], x["input_tokens"]) for x in rows])
    finally:
        script.clear()
        gc.__dict__.pop("complete", None)
        await settings.clear_panel("insight_translation")
        health.reset()

    # review M8: a Claude answer without usage is still recorded (estimated), e.g. when it is rejected
    cc_client = get_client("claude")
    real_create = cc_client._messages

    class _NoUsage:
        async def create(self, **k):
            return NS(content=[], stop_reason="refusal", model=k.get("model"))
    n0 = await start()
    cc_client._messages = lambda: _NoUsage()
    try:
        r, called = await go(prompt=big)
    finally:
        cc_client.__dict__.pop("_messages", None)
    rows = await new_rows(n0)
    check(isinstance(r, runner.RunResult) and real_create == cc_client._messages
          and [(x["provider"], x["outcome"], x["cost_estimated"], x["input_tokens"]) for x in rows]
          == [("claude", "rejected", True, 200), ("openai", "used", False, stubenv.FAKE_USAGE[0])],
          "claude_no_usage: a refusal without usage still writes a 'rejected' row, estimated from the prompt (M8)",
          [(x["provider"], x["outcome"], x["cost_estimated"], x["input_tokens"]) for x in rows])
    stubenv.clear_fake_ai()


def _sse(blocks, stop_reason, usage=None):
    """One canned Claude answer as the real API streams it: server-sent events for these content blocks. A tool_use
    block's `partial` (text) is sent as its arguments as is, e.g. arguments cut off half-way. `usage` is what the first
    event reports. Without a stop_reason the answer is unfinished: its last events are missing."""
    events = [{"type": "message_start", "message": {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-6", "content": [],
        "stop_reason": None, "stop_sequence": None,
        "usage": usage or {"input_tokens": 10, "output_tokens": 1}}}]
    for i, b in enumerate(blocks):
        start, deltas = dict(b), []
        if b["type"] == "text":
            start["text"] = ""
            deltas = [{"type": "text_delta", "text": b["text"][:4]}, {"type": "text_delta", "text": b["text"][4:]}]
        elif b["type"] == "thinking":
            start.update(thinking="", signature="")
            deltas = [{"type": "thinking_delta", "thinking": b["thinking"]},
                      {"type": "signature_delta", "signature": b["signature"]}]
        elif b["type"] == "tool_use":
            start["input"] = {}
            deltas = [{"type": "input_json_delta", "partial_json": start.pop("partial", None) or json.dumps(b["input"])}]
        events.append({"type": "content_block_start", "index": i, "content_block": start})
        events += [{"type": "content_block_delta", "index": i, "delta": d} for d in deltas]
        events.append({"type": "content_block_stop", "index": i})
    if stop_reason:
        events += [{"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                    "usage": {"output_tokens": 5}}, {"type": "message_stop"}]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


class RealClaude:
    """with RealClaude([(blocks, stop_reason), ...]) as bodies: the Claude client talks through the real SDK to these
    canned answers (see _sse), one per request (nothing leaves this process); `bodies` holds each request's JSON body.
    An unfinished answer (stop_reason None) never ends; `hanging` is set once everything it has was read."""

    def __init__(self, answers):
        import httpx2  # the HTTP library the anthropic SDK is built on; it refuses an httpx client

        from ai_providers.clients.base import get_client
        self._claude, self.bodies, answers = get_client("claude"), [], list(answers)
        self.hanging = asyncio.Event()

        async def body(blocks, stop_reason, *usage):
            yield _sse(blocks, stop_reason, *usage)
            if not stop_reason:
                self.hanging.set()
                await asyncio.Event().wait()

        def answer(request):
            self.bodies.append(json.loads(request.content))
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body(*answers.pop(0)))
        self._sdk = stubenv.REAL_ASYNC_ANTHROPIC(
            api_key="x", max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(answer)))

    def __enter__(self):
        self._claude._sdk = (os.getenv("ANTHROPIC_API_KEY"), self._sdk)
        return self.bodies

    def __exit__(self, *exc):
        self._claude._sdk = None  # the next call builds the fake again
        return False


async def lookup_checks():
    """Look-ups inside an answer: the Claude client's loop, then the runner around it."""
    from sqlalchemy import delete, insert

    from ai_providers import health, settings
    from sql import ai_settings
    from sql.db import execute
    from sql.tables import ai_provider_status, ai_usage, users

    stubenv.clear_fake_ai()
    await _lookup_client_checks()

    saved = (settings._env, dict(settings._env_units), settings._panel)
    uid = "lookups-runner-user"
    await execute(delete(users).where(users.c.id == uid))
    await execute(insert(users).values(id=uid, name="lookups", email="lookups-runner@x.test", password="x"))
    try:
        settings.set_panel_cache({})
        settings.reload_env({})
        await _lookup_runner_checks(uid)
    finally:
        stubenv.clear_fake_ai()
        health.reset()
        try:
            await ai_settings.delete_feature_setting("chat")
            await execute(ai_provider_status.delete())
            await execute(delete(ai_usage).where(ai_usage.c.user_id == uid))
            await execute(delete(users).where(users.c.id == uid))
        finally:
            settings._env, settings._panel = saved[0], saved[2]
            settings._env_units.clear()
            settings._env_units.update(saved[1])


def _lookup_prompt(rounds, run, system="sys", **limits):
    """A prompt the fake Claude answers with these look-up rounds (see stubenv), then with FAKE_REPLY."""
    from ai_providers.types import Lookups, Prompt, ToolSpec
    specs = (ToolSpec("find_entries", "Find entries.", {"type": "object", "properties": {"text": {"type": "string"}}}),
             ToolSpec("add_up", "Add entries up.", {"type": "object", "properties": {}}))
    return Prompt(system, "STUB_LOOKUPS " + json.dumps(rounds), lookups=Lookups(specs, run, **limits))


def _find(text):
    return {"name": "find_entries", "input": {"text": text}}


async def _found(name, args):
    return f"found {args.get('text')}", False


async def _lookup_client_checks():
    from ai_providers.clients.base import get_client
    from ai_providers.types import Completion, LookupCall, LookupRound, Prompt

    claude, model = get_client("claude"), "claude-sonnet-5-6"

    async def ask(prompt):
        """Everything the client's stream yields, in order."""
        stubenv.clear_claude_requests()
        return [x async for x in claude.stream(model, prompt)]

    def said(items):
        return "".join(x for x in items if isinstance(x, str))

    check([get_client(p).supports_lookups for p in ("claude", "openai", "gemini")] == [True, False, False],
          "lookups_supported: only the claude client can run look-ups")

    # 1. two rounds, then the answer
    ran = []

    async def noted(name, args):
        ran.append((name, args))
        return (f"found {args['text']}", False) if name == "find_entries" else ("no such month", True)
    prompt = _lookup_prompt([[_find("taxi")], [{"name": "add_up", "input": {"month": "Juune"}}]], noted)
    prompt.cache_system = True
    items = await ask(prompt)
    requests = list(stubenv.CLAUDE_REQUESTS)
    check([type(x) for x in items[:2]] == [LookupRound, LookupRound] and all(isinstance(x, str) for x in items[2:-1])
          and said(items) == stubenv.FAKE_REPLY and isinstance(items[-1], Completion)
          and (items[-1].text, items[-1].finish, items[-1].input_tokens) == ("", "stop", 10),
          "lookups_two_rounds: two LookupRounds, the reply, then the last request's Completion", items)
    check([x.calls for x in items[:2]] == [(LookupCall("find_entries", {"text": "taxi"}),),
                                           (LookupCall("add_up", {"month": "Juune"}),)]
          and all((x.spent.text, x.spent.input_tokens, x.spent.output_tokens) == ("", 10, 5) for x in items[:2])
          and ran == [("find_entries", {"text": "taxi"}), ("add_up", {"month": "Juune"})],
          "lookups_two_rounds: each round carries its calls and that request's usage; each call ran once", (items[:2], ran))
    first = {"role": "user", "content": [{"type": "text", "text": prompt.user}]}
    after_one = [first,
                 {"role": "assistant", "content": [NS(type="tool_use", id="toolu_fake_0_0", name="find_entries",
                                                      input={"text": "taxi"})]},
                 {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_fake_0_0",
                                               "content": "found taxi"}]}]
    after_two = after_one + [
        {"role": "assistant", "content": [NS(type="tool_use", id="toolu_fake_1_0", name="add_up",
                                             input={"month": "Juune"})]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_fake_1_0",
                                      "content": "no such month", "is_error": True}]}]
    check([r["messages"] for r in requests] == [[first], after_one, after_two],
          "lookups_messages: each request adds the answer's blocks unchanged and a tool_result per look-up (is_error "
          "for a refused one)", [r["messages"] for r in requests])
    tools = [{"name": "find_entries", "description": "Find entries.",
              "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "additionalProperties": False}},
             {"name": "add_up", "description": "Add entries up.",
              "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}}]
    check(all(r["tools"] == tools for r in requests),
          "lookups_tools: on every request, and not strict (our own check answers a wrong input)", requests[0]["tools"])
    check(all(r["system"] == [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}] for r in requests),
          "cache_system: the system prompt is a block marked for caching", requests[0]["system"])
    check(not any({"tool_choice", "temperature", "thinking"} & set(r) for r in requests),
          "lookups: no tool_choice while look-ups are allowed, no temperature, no thinking", [sorted(r) for r in requests])

    # 2. the calls of a round run at the same time; the results keep the calls' order
    started = {"a": asyncio.Event(), "b": asyncio.Event()}

    async def together(name, args):
        me, other = ("a", "b") if args["text"] == "a" else ("b", "a")
        started[me].set()
        await asyncio.wait_for(started[other].wait(), 5)
        if me == "a":
            await asyncio.sleep(0.05)  # the first call finishes last
        return f"found {me}", False
    items = await ask(_lookup_prompt([[_find("a"), _find("b")]], together))
    results_sent = stubenv.CLAUDE_REQUESTS[1]["messages"][2]["content"]
    check([(r["tool_use_id"], r["content"]) for r in results_sent]
          == [("toolu_fake_0_0", "found a"), ("toolu_fake_0_1", "found b")] and said(items) == stubenv.FAKE_REPLY,
          "lookups_at_the_same_time: two calls of a round overlap, their results keep the order", results_sent)

    # 3. text before a look-up
    items = await ask(_lookup_prompt([[{"text": "Let me check your taxis... "}, _find("a")]], _found))
    check(said(items) == stubenv.FAKE_REPLY, "lookups_preamble: a short one never reaches the consumer", items)
    items = await ask(_lookup_prompt([[{"text": "x" * 240}, _find("a")]], _found))
    check(said(items) == stubenv.FAKE_REPLY, "lookups_preamble: 240 characters are still held back", items)
    items = await ask(_lookup_prompt([[{"text": "x" * 150}, {"text": "y" * 150}, {"text": "z"}, _find("a")]], _found))
    check(items[:3] == ["x" * 150 + "y" * 150, "z", "\n\n"] and isinstance(items[3], LookupRound)
          and said(items[4:]) == stubenv.FAKE_REPLY,
          "lookups_preamble: past 240 characters it goes out as it comes, then a blank line", items)
    items = await ask(_lookup_prompt([[_find("a")], [{"text": "x" * 30}]], _found))
    check(items[1:-1] == ["x" * 30] and items[-1].finish == "stop", "lookups_short_answer: 30 characters arrive", items)

    # 4. after the last round it has to answer
    ran.clear()
    items = await ask(_lookup_prompt([[_find("a")], [_find("b")]], noted, max_rounds=1))
    requests = list(stubenv.CLAUDE_REQUESTS)
    check(len(requests) == 2 and "tool_choice" not in requests[0] and requests[1]["tool_choice"] == {"type": "none"}
          and requests[1]["tools"] == tools and said(items) == stubenv.FAKE_REPLY and len(ran) == 1,
          "lookups_max_rounds: the request after the last round keeps the tools and says tool_choice none", requests)

    # 5. too many calls in a round
    ran.clear()
    items = await ask(_lookup_prompt([[_find(str(i)) for i in range(7)]], noted, max_calls=6))
    results_sent = stubenv.CLAUDE_REQUESTS[1]["messages"][2]["content"]
    check([a["text"] for _, a in ran] == list("012345") and len(items[0].calls) == 6 and len(results_sent) == 7
          and not any("is_error" in r for r in results_sent[:6])
          and results_sent[6] == {"type": "tool_result", "tool_use_id": "toolu_fake_0_6",
                                  "content": "Too many look-ups at once; ask for fewer.", "is_error": True}
          and said(items) == stubenv.FAKE_REPLY, "lookups_max_calls: 6 run, the 7th gets an error result", results_sent)

    # 6. a look-up that breaks
    async def breaks(name, args):
        raise RuntimeError("boom sk-ant-abcdefghijkl")
    with LogCapture("ai_providers") as cap:
        items = await ask(_lookup_prompt([[_find("a")]], breaks))
    sent = stubenv.CLAUDE_REQUESTS[1]["messages"]
    logged = " ".join(r.getMessage() for r in cap.records)
    check(sent[2]["content"] == [{"type": "tool_result", "tool_use_id": "toolu_fake_0_0",
                                  "content": "The look-up failed.", "is_error": True}]
          and "boom" not in str(sent) and said(items) == stubenv.FAKE_REPLY,
          "lookups_run_raises: an error result without the exception's text; the answer still comes", sent)
    check("boom" in logged and "[redacted]" in logged and "sk-ant" not in logged,
          "lookups_run_raises: logged, without the key in it", logged)

    # 7. cut off half-way through a look-up's arguments (the real SDK keeps the half it has)
    ran.clear()
    half = {"type": "tool_use", "id": "toolu_1", "name": "find_entries", "input": {}, "partial": '{"text": "ta'}
    with RealClaude([([half], "max_tokens")]) as bodies:
        items = await ask(_lookup_prompt([], noted))
    check(len(items) == 1 and (items[0].text, items[0].finish) == ("", "length") and ran == [] and len(bodies) == 1,
          "lookups_cut_off: nothing runs; no text and finish length", (items, ran))
    with RealClaude([([{"type": "text", "text": "Let me check..."}, half], "max_tokens")]):
        items = await ask(_lookup_prompt([], noted))
    check(len(items) == 1 and (items[0].text, items[0].finish) == ("", "length") and ran == [],
          "lookups_cut_off: a short text before it is dropped, as before any look-up", (items, ran))
    with RealClaude([([{"type": "text", "text": "x" * 300}, half], "max_tokens")]):
        items = await ask(_lookup_prompt([], noted))
    check(said(items) == "x" * 300 and items[-1].finish == "length" and ran == [],
          "lookups_cut_off: text already sent stays, with finish length", (items, ran))
    with RealClaude([([{"type": "text", "text": "Two taxis, and"}], "max_tokens")]):
        items = await ask(_lookup_prompt([], noted))
    check(said(items) == "Two taxis, and" and items[-1].finish == "length",
          "lookups_cut_off: a short answer cut off without a look-up still goes out", items)

    # a refusal: what is still held back is not an answer either
    refused = ([{"type": "text", "text": "I am going to"}], "refusal")
    with RealClaude([refused]):
        items = await ask(_lookup_prompt([], noted))
    check(len(items) == 1 and (items[0].text, items[0].finish) == ("", "refusal"),
          "lookups_refusal: a short text before it is dropped", items)
    with RealClaude([([{"type": "text", "text": "x" * 300}, {**half, "partial": "{}"}], "tool_use"), refused]):
        items = await ask(_lookup_prompt([], _found))
    check(said(items) == "x" * 300 + "\n\n" + "I am going to" and items[-1].finish == "refusal",
          "lookups_refusal: it goes out when text went out before", items)

    # the provider's own check of a look-up's input gave up: like a refusal, and what went out is a cut-off answer
    for label, blocks in (("a short text and half a look-up", [{"type": "text", "text": "Let me check..."}, half]),
                          ("a short text", [{"type": "text", "text": "Let me check..."}])):
        with RealClaude([(blocks, "schema_enforcement_failed")]):
            items = await ask(_lookup_prompt([], noted))
        check(len(items) == 1 and (items[0].text, items[0].finish) == ("", "refusal") and ran == [],
              f"lookups_schema_failed: {label} is dropped, nothing runs, the answer can't be used", (items, ran))
    with RealClaude([([{"type": "text", "text": "x" * 300}, half], "schema_enforcement_failed")]):
        items = await ask(_lookup_prompt([], noted))
    check(said(items) == "x" * 300 and items[-1].finish == "length" and ran == [],
          "lookups_schema_failed: text already sent stays, as a cut-off answer", (items, ran))
    with RealClaude([([{"type": "text", "text": "x" * 300}, {**half, "partial": "{}"}], "tool_use"),
                     ([half], "schema_enforcement_failed")]):
        items = await ask(_lookup_prompt([], _found))
    check(said(items) == "x" * 300 + "\n\n" and items[-1].finish == "length",
          "lookups_schema_failed: ... also when it went out in an earlier round", items)
    with RealClaude([([{"type": "text", "text": "Two taxis."}], "odd_reason_three")]):
        items = await ask(_lookup_prompt([], noted))
    check(said(items) == "Two taxis." and items[-1].finish == "stop",
          "lookups: a stop reason nobody knows is a normal end", items)

    # an input that is no object: an error result, and the block goes back with an input the provider takes
    async def object_only(name, args):
        return ("fine", False) if isinstance(args, dict) else (f"{name} takes an object", True)
    for partial in ('["taxi"]', '"taxi"', "7", "null"):
        with RealClaude([([{**half, "partial": partial}], "tool_use"), ([{"type": "text", "text": "Two taxis."}], "end_turn")]) as bodies:
            items = await ask(_lookup_prompt([], object_only))
        sent = bodies[1]["messages"][1:] if len(bodies) == 2 else []
        check(sent == [{"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_1", "name": "find_entries", "input": {}}]},
                       {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "is_error": True,
                                                     "content": "find_entries takes an object"}]}]
              and said(items) == "Two taxis.", f"lookups_input: {partial} instead of an object is an error result", (sent, items))

    # 8. another model took over half-way through a round
    old = [{"type": "thinking", "thinking": "hm", "signature": "sig-old"}, {"type": "text", "text": "Looking."},
           {"type": "tool_use", "id": "toolu_old", "name": "find_entries", "input": {"text": "old"}}]
    fallback = {"type": "fallback", "from": {"model": model}, "to": {"model": "claude-opus-5-5"},
                "trigger": {"type": "refusal", "category": None}}
    new = [{"type": "thinking", "thinking": "so", "signature": "sig-new"},
           {"type": "tool_use", "id": "toolu_new", "name": "find_entries", "input": {"text": "new"}}]
    answer = [{"type": "text", "text": "Two taxis."}]
    with RealClaude([([*old, fallback, *new], "tool_use"), (answer, "end_turn")]) as bodies:
        items = await ask(_lookup_prompt([], noted))
    sent = bodies[1]["messages"] if len(bodies) == 2 else []
    check(sent[1:] == [{"role": "assistant", "content": [old[1], fallback, *new]},
                       {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_new",
                                                     "content": "found new"}]}]
          and ran == [("find_entries", {"text": "new"})] and said(items) == "Two taxis.",
          "lookups_after_fallback: the thinking and look-up before the fallback block are dropped, the block stays, "
          "only the look-up after it runs", (sent[1:], ran))

    ran.clear()
    with RealClaude([([old[2], fallback, *answer], "end_turn")]) as bodies:
        items = await ask(_lookup_prompt([], noted))
    check(said(items) == "Two taxis." and items[-1].finish == "stop" and ran == [] and len(bodies) == 1,
          "lookups_after_fallback: a look-up left before the block doesn't hide the short answer after it", items)

    # step 5: the whole loop through the real SDK
    with RealClaude([(new, "tool_use"), ([{"type": "text", "text": "y" * 300}], "end_turn")]) as bodies:
        items = await ask(_lookup_prompt([], _found))
    check([type(x) for x in items] == [LookupRound, str, Completion] and items[1] == "y" * 300
          and (items[0].spent.input_tokens, items[0].spent.output_tokens) == (10, 5),
          "lookups_real_sdk: its text events arrive", items)
    check(len(bodies) == 2 and bodies[1]["messages"][1:] == [
        {"role": "assistant", "content": new},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_new", "content": "found new"}]}]
          and bodies[1]["tools"] == tools and bodies[1]["stream"] is True,
          "lookups_real_sdk: the thinking block goes back with its signature, and the tool_use", bodies[-1])

    # 11. without look-ups every provider gets the request it got before they existed (captured at 37ee9a3)
    schema = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}
    plain = Prompt("sys", "question", max_tokens=321, temperature=0.5)
    full = Prompt("sys", "question", image=b"\x89PNG", image_mime="image/png", json_schema=schema, max_tokens=321,
                  temperature=0.5)
    claude_plain = {
        "model": "claude-sonnet-5-6", "max_tokens": 321,
        "messages": [{"role": "user", "content": [{"type": "text", "text": "question"}]}],
        "system": "sys", "output_config": {"effort": "low"},
        "betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    claude_full = {
        "model": "claude-sonnet-5-6", "max_tokens": 321,
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBORw=="}},
            {"type": "text", "text": "question"}]}],
        "system": "sys",
        "output_config": {"format": {"type": "json_schema", "schema": {
            "type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"],
            "additionalProperties": False}}, "effort": "low"},
        "betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
    openai_plain = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": "question"}],
        "max_completion_tokens": 321, "temperature": 0.5}
    openai_full = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": [
            {"type": "text", "text": "question"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw=="}}]}],
        "max_completion_tokens": 321, "temperature": 0.5, "response_format": {"type": "json_object"}}
    streamed, whole = {"stream_options": {"include_usage": True}, "stream": True}, {"stream": False}
    for p, m, wanted in (("claude", model, [(plain, claude_plain, claude_plain), (full, claude_full, claude_full)]),
                         ("openai", "gpt-4o-mini", [(plain, {**openai_plain, **streamed}, {**openai_plain, **whole}),
                                                    (full, {**openai_full, **streamed}, {**openai_full, **whole})])):
        for label, (pr, by_stream, by_complete) in zip(("text", "image and schema"), wanted):
            [x async for x in get_client(p).stream(m, pr, effort="low")]
            k = stubenv.LAST_KWARGS[p]
            await get_client(p).complete(m, pr, effort="low")
            k2 = stubenv.LAST_KWARGS[p]
            # as text: the order of the keys counts too
            check(json.dumps(k) == json.dumps(by_stream) and json.dumps(k2) == json.dumps(by_complete),
                  f"without_lookups_unchanged: {p}, {label}", (k, k2))
    image_part = {"inline_data": {"data": b"\x89PNG", "mime_type": "image/png"}}
    config = {"http_options": {"timeout": 60000}, "max_output_tokens": 321, "system_instruction": "sys", "temperature": 0.5}
    for label, pr, contents, cfg in (
            ("text", plain, "question", config),
            ("image and schema", full, [image_part, "question"], {**config, "response_mime_type": "application/json"})):
        for how in ("stream", "complete"):
            if how == "stream":
                [x async for x in get_client("gemini").stream("gemini-2.5-flash", pr, effort="low")]
            else:
                await get_client("gemini").complete("gemini-2.5-flash", pr, effort="low")
            k = dict(stubenv.LAST_KWARGS["gemini"])
            if isinstance(k["contents"], list):
                k["contents"] = [c if isinstance(c, str) else c.model_dump(exclude_none=True) for c in k["contents"]]
            k["config"] = k["config"].model_dump(exclude_none=True)
            check(k == {"model": "gemini-2.5-flash", "contents": contents, "config": cfg},
                  f"without_lookups_unchanged: gemini, {label}, {how}", k)


async def _lookup_runner_checks(uid):
    from datetime import UTC, datetime

    from sqlalchemy import select

    from ai_providers import health, runner, settings
    from ai_providers.types import FeatureSetting, LookupRound, Prompt, Target
    from sql import ai_usage as ai_usage_db
    from sql.db import fetch_all
    from sql.tables import ai_usage

    claude_main = FeatureSetting(Target("claude", "claude-sonnet-5-6"), None, "panel")
    seen = 0

    async def start(**fakes):
        nonlocal seen
        health.reset()
        await settings.save_panel("chat", claude_main, "lookups@x")
        stubenv.set_fake_ai(**fakes) if fakes else stubenv.clear_fake_ai()
        stubenv.clear_claude_requests()
        seen = len(await usage_rows())

    async def usage_rows():
        await asyncio.gather(*runner.pending_usage_writes())
        return await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid).order_by(*USAGE_ORDER))

    async def new_rows():
        """The usage rows since start(): (provider, outcome, fallback_from, estimated, tokens in, tokens out)."""
        return [(r["provider"], r["outcome"], r["fallback_from"], r["cost_estimated"], r["input_tokens"],
                 r["output_tokens"]) for r in (await usage_rows())[seen:]]

    def stream(prompt):
        return runner.run_stream("chat", user_id=uid, prompt=prompt)

    async def until(prompt, stop):
        """Read the stream until `stop(item)` is true, then close it, as a person who leaves does."""
        gen, items = stream(prompt), []
        async for x in gen:
            items.append(x)
            if stop(x):
                break
        await gen.aclose()
        return items

    def failing(kind):
        """A look-up after which every request to Claude fails with this kind."""
        async def run(name, args):
            stubenv.set_fake_ai(claude=kind)
            return "found", False
        return run

    def text_of(items):
        return "".join(x for x in items if isinstance(x, str))

    two_rounds = [[_find("a")], [_find("b")]]
    long_first = [[{"text": "x" * 300}, _find("a")]]
    REAL = (False, 10, 5)  # a request the provider reported: not estimated, stubenv.FAKE_USAGE

    # 9. success: one 'used' row per request, and the sums on the result
    await start()
    items = [x async for x in stream(_lookup_prompt(two_rounds, _found))]
    rows, last = await new_rows(), items[-1]
    check([type(x) for x in items[:2]] == [LookupRound, LookupRound] and text_of(items) == stubenv.FAKE_REPLY
          and isinstance(last, runner.RunResult) and last.value == last.completion.text == stubenv.FAKE_REPLY,
          "run_stream_lookups: the rounds are passed on, then the text and one RunResult", items)
    check(rows == [("claude", "used", None, *REAL)] * 3, "run_stream_lookups: three requests, three 'used' rows", rows)
    c = last.completion
    check((c.input_tokens, c.output_tokens, c.finish, c.served_model, len(c.requests))
          == (30, 15, "stop", "claude-sonnet-5-6", 3) and last.fallback_from is None,
          "run_stream_lookups: the result has the summed tokens and every request", c)
    await start()
    items = [x async for x in stream(Prompt("s", "u"))]
    check(items[-1].completion.requests == () and items[-1].completion.input_tokens == 10,
          "run_stream: an answer of one request stays as it was", items[-1].completion)

    # the second request fails: the first was billed, the backup answers. It never started (an HTTP error): no row for
    # it. It broke while its first text was held back: what the provider had reported by then.
    broken = ("claude", "rejected", None, True, 10, len(stubenv.FAKE_STREAM_PARTS[0]) // 4)
    for kind, second in (("server", []), ("fail_mid_stream", [broken])):
        await start()
        items = [x async for x in stream(_lookup_prompt([[_find("a")]], failing(kind)))]
        rows = await new_rows()
        check(rows == [("claude", "rejected", None, *REAL), *second, ("openai", "used", "claude", *REAL)]
              and text_of(items) == stubenv.FAKE_REPLY and items[-1].fallback_from == "claude"
              and items[-1].target.provider == "openai",
              f"run_stream_lookups: {kind} after a round -> 'rejected' for what started, the backup answers", (rows, items))
    await start()
    items = [x async for x in stream(_lookup_prompt([[_find("a")]], failing("refusal")))]
    rows = await new_rows()
    check(rows == [("claude", "rejected", None, *REAL)] * 2 + [("openai", "used", "claude", *REAL)]
          and text_of(items) == stubenv.FAKE_REPLY,
          "run_stream_lookups: a refusal after a round -> both requests 'rejected', the backup answers", (rows, items))
    await start()
    items, err = [], None
    try:
        async for x in stream(_lookup_prompt([[_find("a")]], failing("bad_request"))):
            items.append(x)
    except stubenv.FakeAPIError as e:
        err = e
    rows = await new_rows()
    check(err is not None and rows == [("claude", "rejected", None, *REAL)],
          "run_stream_lookups: an error of the request itself still raises, with the round recorded", (err, rows))

    # 7. cut off inside a look-up's arguments: no answer, so the backup is asked
    half = {"type": "tool_use", "id": "toolu_1", "name": "find_entries", "input": {}, "partial": '{"text": "ta'}
    for label, blocks in (("", [half]), (" after a short text", [{"type": "text", "text": "Let me check..."}, half])):
        await start()
        with RealClaude([(blocks, "max_tokens")]):
            items = [x async for x in stream(_lookup_prompt([], _found))]
        rows = await new_rows()
        check(rows == [("claude", "rejected", None, *REAL), ("openai", "used", "claude", *REAL)]
              and [type(x) for x in items] == [str] * (len(items) - 1) + [runner.RunResult]
              and text_of(items) == stubenv.FAKE_REPLY,
              f"run_stream_lookups: cut off inside a look-up{label} -> 'rejected', the backup answers", (rows, items))

    await start()
    with RealClaude([([{"type": "text", "text": "I am going to"}], "refusal")]):
        items = [x async for x in stream(_lookup_prompt([], _found))]
    rows = await new_rows()
    check(rows == [("claude", "rejected", None, *REAL), ("openai", "used", "claude", *REAL)]
          and text_of(items) == stubenv.FAKE_REPLY,
          "run_stream_lookups: a refusal after a short text -> 'rejected', the backup answers", (rows, items))

    for label, blocks in (("", [half]), (" after a short text", [{"type": "text", "text": "Let me check..."}, half])):
        await start()
        with RealClaude([(blocks, "schema_enforcement_failed")]):
            items = [x async for x in stream(_lookup_prompt([], _found))]
        rows = await new_rows()
        check(rows == [("claude", "rejected", None, *REAL), ("openai", "used", "claude", *REAL)]
              and text_of(items) == stubenv.FAKE_REPLY,
              f"run_stream_lookups: schema_enforcement_failed{label} -> 'rejected', the backup answers", (rows, items))
    await start()
    with RealClaude([([{"type": "text", "text": "x" * 300}, half], "schema_enforcement_failed")]):
        items = [x async for x in stream(_lookup_prompt([], _found))]
    rows = await new_rows()
    check(rows == [("claude", "used", None, *REAL)] and text_of(items) == "x" * 300
          and items[-1].completion.finish == "length",
          "run_stream_lookups: schema_enforcement_failed after text -> a cut-off answer, no backup", (rows, items))

    # a request with look-ups that is refused outright is asked once more, without them
    asked_again = []
    once = {"kind": "bad_request", "times": 1}

    async def plain():
        asked_again.append(1)
        return Prompt("full sys", "full question")

    def with_plain(rounds, run, instead=plain):
        asked_again.clear()
        return _lookup_prompt(rounds, run, instead=instead)

    def sent_plain(request):
        """The request is the one the full prompt has always given."""
        return (request.get("system"), request["messages"]) == (
            "full sys", [{"role": "user", "content": [{"type": "text", "text": "full question"}]}]) and "tools" not in request
    await start(claude=once)
    with LogCapture("ai_providers") as cap:
        items = [x async for x in stream(with_plain(two_rounds, _found))]
    rows, requests = await new_rows(), list(stubenv.CLAUDE_REQUESTS)
    check([type(x) for x in items] == [str] * (len(items) - 1) + [runner.RunResult] and text_of(items) == stubenv.FAKE_REPLY
          and items[-1].value == stubenv.FAKE_REPLY and items[-1].fallback_from is None
          and items[-1].target == claude_main.main and rows == [("claude", "used", None, *REAL)],
          "asked_again: the first request refused -> the same provider answers, one answer, one row", (rows, items))
    check(len(requests) == 2 and "tools" in requests[0] and sent_plain(requests[1]) and len(asked_again) == 1
          and health.is_available(claude_main.main), "asked_again: ... with the full prompt and no look-ups, no cool-off", requests)
    logged = [r.getMessage() for r in cap.at(logging.ERROR)]
    check(len(logged) == 1 and "invalid image" in logged[0] and "claude-sonnet-5-6" in logged[0],
          "asked_again: ... logged once, as an error", logged)

    def refused_after(kind):
        async def run(name, args):
            stubenv.set_fake_ai(claude=kind)
            return "found", False
        return run
    await start()
    items = [x async for x in stream(with_plain([[{"text": "Let me check... "}, _find("a")]], refused_after(once)))]
    rows, requests = await new_rows(), list(stubenv.CLAUDE_REQUESTS)
    check(rows == [("claude", "rejected", None, *REAL), ("claude", "used", None, *REAL)]
          and [type(x) for x in items[:1]] == [LookupRound] and text_of(items) == stubenv.FAKE_REPLY
          and len(requests) == 3 and sent_plain(requests[2]) and items[-1].completion.requests == (),
          "asked_again: refused after a round -> the round 'rejected', then one whole answer", (rows, items))

    # an input that is no JSON at all breaks the SDK's own reading of the answer
    await start()
    with LogCapture("ai_providers") as cap:
        with RealClaude([([{**half, "partial": "nope sk-ant-abcdefghijkl"}], "tool_use"),
                         ([{"type": "text", "text": "Two taxis."}], "end_turn")]) as bodies:
            items = [x async for x in stream(with_plain([], _found))]
    rows, logged = await new_rows(), " ".join(r.getMessage() for r in cap.at(logging.ERROR))
    check([r[:2] for r in rows] == [("claude", "rejected"), ("claude", "used")] and text_of(items) == "Two taxis."
          and len(bodies) == 2 and "tools" not in bodies[1] and "[redacted]" in logged and "sk-ant" not in logged,
          "asked_again: a look-up the SDK can't read -> its request 'rejected', then the answer; no key in the log",
          (rows, items, logged))

    # the second try fails too: as that error always went
    async def raised(prompt):
        items = []
        try:
            async for x in stream(prompt):
                items.append(x)
        except Exception as e:  # noqa: BLE001 - what the caller gets
            return items, e
        return items, None
    await start(claude="bad_request")
    items, err = await raised(with_plain([], _found))
    rows = await new_rows()
    check(isinstance(err, stubenv.FakeAPIError) and items == [] and rows == [] and len(stubenv.CLAUDE_REQUESTS) == 2
          and len(asked_again) == 1 and health.is_available(claude_main.main),
          "asked_again: refused again -> raised, asked twice in all, nobody blamed", (err, rows, len(stubenv.CLAUDE_REQUESTS)))

    async def then_limited():
        stubenv.set_fake_ai(claude="rate_limit")
        return await plain()
    await start(claude=once)
    items = [x async for x in stream(with_plain([], _found, then_limited))]
    rows = await new_rows()
    check(rows == [("openai", "used", "claude", *REAL)] and text_of(items) == stubenv.FAKE_REPLY
          and len(stubenv.CLAUDE_REQUESTS) == 2 and not health.is_available(claude_main.main),
          "asked_again: over its rate limit the second time -> cool-off, the backup answers", (rows, items))

    async def our_trouble():
        raise RuntimeError("our own trouble")
    await start(claude=once)
    items, err = await raised(with_plain([], _found, our_trouble))
    check(str(err) == "our own trouble" and items == [] and len(stubenv.CLAUDE_REQUESTS) == 1 and await new_rows() == []
          and health.is_available(claude_main.main), "asked_again: no prompt for it -> our error, nobody blamed", err)

    # never when the error is a provider's, text went out, or there were no look-ups
    await start(claude="server")
    items = [x async for x in stream(with_plain([], _found))]
    check(asked_again == [] and len(stubenv.CLAUDE_REQUESTS) == 1 and items[-1].fallback_from == "claude",
          "asked_again: not for an overloaded provider, the backup answers", items[-1])
    await start()
    items, err = await raised(with_plain(long_first, refused_after("bad_request")))
    rows = await new_rows()
    check(isinstance(err, stubenv.FakeAPIError) and asked_again == [] and text_of(items) == "x" * 300 + "\n\n"
          and rows == [("claude", "cancelled", None, *REAL)], "asked_again: not once text went out", (err, rows, items))
    await start(claude="bad_request")
    items, err = await raised(Prompt("s", "u"))
    check(isinstance(err, stubenv.FakeAPIError) and len(stubenv.CLAUDE_REQUESTS) == 1 and await new_rows() == [],
          "asked_again: not for a request without look-ups", (err, len(stubenv.CLAUDE_REQUESTS)))

    # the person leaves during the second try: each request has its one row
    await start()
    items = await until(with_plain([[_find("a")]], refused_after(once)), lambda x: isinstance(x, str))
    rows = await new_rows()
    check([r[:3] for r in rows] == [("claude", "rejected", None), ("claude", "cancelled", None)] and len(items) == 2,
          "asked_again: left while the second answer comes -> the round 'rejected', that one 'cancelled'", (rows, items))

    # the person leaves
    await start()
    await until(_lookup_prompt(two_rounds, _found), lambda x: isinstance(x, LookupRound))
    rows = await new_rows()
    check(rows == [("claude", "cancelled", None, *REAL)],
          "run_stream_lookups: closed after a round without text -> one 'cancelled' row", rows)
    await start()
    began = asyncio.Event()

    async def never_ends(name, args):
        began.set()
        await asyncio.Event().wait()

    async def read_all():
        return [x async for x in stream(_lookup_prompt(two_rounds, never_ends))]
    task = asyncio.create_task(read_all())
    await asyncio.wait_for(began.wait(), 10)
    task.cancel()
    await asyncio.wait([task], timeout=10)
    rows = await new_rows()
    check(task.cancelled() and rows == [("claude", "cancelled", None, *REAL)],
          "run_stream_lookups: cancelled while a look-up runs -> one 'cancelled' row", rows)

    # ... while request 2 is on its way: its input tokens are the provider's, its output what came so far. (17,000 in,
    # mostly the look-up's answer; the output is an estimate, so the row is marked as one.)
    round_one = ([{"type": "tool_use", "id": "toolu_1", "name": "find_entries", "input": {"text": "a"}}], "tool_use",
                 {"input_tokens": 5000, "output_tokens": 1})
    big = {"input_tokens": 12000, "cache_read_input_tokens": 4000, "cache_creation_input_tokens": 1000, "output_tokens": 1}
    for label, blocks, texts, tokens_out in (
            ("before it sent anything", [], [], 1),
            ("while its text is held back", [{"type": "thinking", "thinking": "t" * 80, "signature": "s"},
                                             {"type": "text", "text": "y" * 200}], [], 70),
            ("after its text went out", [{"type": "text", "text": "y" * 400}], ["y" * 400], 100)):
        await start()
        items = []

        async def read_on():
            async for x in stream(_lookup_prompt([], _found)):
                items.append(x)
        claude = RealClaude([round_one, (blocks, None, big)])
        with claude:
            task = asyncio.create_task(read_on())
            await asyncio.wait_for(claude.hanging.wait(), 10)
            task.cancel()
            await asyncio.wait([task], timeout=10)
        rows = await new_rows()
        cached = [(r["cached_input_tokens"], r["cache_write_tokens"]) for r in (await usage_rows())[seen:]]
        check(task.cancelled() and isinstance(items[0], LookupRound) and items[1:] == texts
              and rows == [("claude", "cancelled", None, False, 5000, 5), ("claude", "cancelled", None, True, 17000, tokens_out)]
              and cached == [(0, 0), (4000, 1000)],
              f"run_stream_lookups: left {label} -> request 2 recorded with its real input tokens", (rows, cached, items))
    # ... as text goes out that a finished request had held back, and between the text of a round and its look-ups
    await start()
    items = await until(_lookup_prompt(two_rounds, _found), lambda x: isinstance(x, str))
    rows = await new_rows()
    check(items[2:] == [stubenv.FAKE_REPLY] and rows == [("claude", "cancelled", None, *REAL)] * 3,
          "run_stream_lookups: closed at the held-back answer -> the usage the provider reported, once per request", rows)
    await start()
    items = await until(_lookup_prompt(long_first, _found), lambda x: x == "\n\n")
    rows = await new_rows()
    check(len(items) == 2 and rows == [("claude", "cancelled", None, *REAL)],
          "run_stream_lookups: closed at the blank line before the look-ups -> one row, as reported", rows)

    # text went out in round 1, then request 2 fails: too late for the backup
    for kind, second in (("server", []), ("fail_mid_stream", [("claude", "cancelled", *broken[2:])])):
        await start()
        items, err = [], None
        try:
            async for x in stream(_lookup_prompt(long_first, failing(kind))):
                items.append(x)
        except stubenv.FakeAPIError as e:
            err = e
        rows = await new_rows()
        check(err is not None and [type(x) for x in items] == [str, str, LookupRound]
              and rows == [("claude", "cancelled", None, *REAL), *second],
              f"run_stream_lookups: {kind} after a round's text raises; 'cancelled' for what started", (err, rows))

    # a backup that looks things up gives one answer: only the request that gave it names the provider that failed
    async def with_backup():
        """start(), with Claude as Gemini's backup; the moment before anything is recorded."""
        await start(gemini="server")
        await settings.save_panel("chat", FeatureSetting(Target("gemini", "gemini-2.5-flash"), (claude_main.main, Target(
            "openai", "gpt-4o-mini")), "panel"), "lookups@x")
        return datetime.now(UTC)

    async def counted(since):
        return await ai_usage_db.backup_answer_counts(since)
    since = await with_backup()
    items = [x async for x in stream(_lookup_prompt(two_rounds, _found))]
    rows, n = await new_rows(), await counted(since)
    check(rows == [("claude", "used", None, *REAL)] * 2 + [("claude", "used", "gemini", *REAL)]
          and items[-1].fallback_from == "gemini" and n == {"gemini": 1},
          "backup_answers: a backup's answer after two rounds of look-ups counts as one", (rows, n))
    since = await with_backup()
    await until(_lookup_prompt(two_rounds, _found), lambda x: isinstance(x, str))
    rows, n = await new_rows(), await counted(since)
    check(rows == [("claude", "cancelled", None, *REAL)] * 2 + [("claude", "cancelled", "gemini", *REAL)] and n == {"gemini": 1},
          "backup_answers: ... and as one when it was cut short", (rows, n))
    since = await with_backup()
    items = [x async for x in stream(_lookup_prompt([[_find("a")]], failing("refusal")))]
    rows, n = await new_rows(), await counted(since)
    check(rows == [("claude", "rejected", "gemini", *REAL)] * 2 + [("openai", "used", "gemini", *REAL)] and n == {"gemini": 1},
          "backup_answers: a backup's rejected look-ups don't count, the next one's answer does", (rows, n))

    # 10. a prompt made per target
    made = []

    async def prompt_for(target):
        made.append(target)
        return Prompt("sys", f"for {target.provider}")
    await start(claude="billing")
    items = [x async for x in stream(prompt_for)]
    check([t.provider for t in made] == ["claude", "openai"] and made[0] == claude_main.main
          and [r["messages"][0]["content"][0]["text"] for r in stubenv.CLAUDE_REQUESTS] == ["for claude"]
          and stubenv.LAST_KWARGS["openai"]["messages"][1]["content"] == "for openai"
          and items[-1].target == made[1], "prompt_for_target: asked once per target tried; its prompt is the one sent", made)
    made.clear()

    async def slow_for_claude(target):
        if target.provider == "claude":
            raise TimeoutError("the entries took too long")
        return await prompt_for(target)
    await start()
    items = [x async for x in stream(slow_for_claude)]
    check([t.provider for t in made] == ["openai"] and stubenv.CLAUDE_REQUESTS == []
          and items[-1].fallback_from == "claude", "prompt_for_target: its failure counts as that target's failure", items)


def pricing_checks():
    """AI cost fix: calculate_cost with the 2026-11-07 list prices (USD per 1M tokens, per minute for speech-to-text)."""
    import logging
    from datetime import UTC, datetime

    import ai_usage_service as aus
    cc = aus.calculate_cost
    M = 1_000_000
    near = lambda a, b: abs(a - b) < 1e-9  # noqa: E731

    # 1M in + 1M out = input + output price. gemini-2.5-pro and claude-haiku-5-5 bill a prompt over 200k / 100k
    # tokens on their long-prompt rate card, so they are checked with 100k in (+ 1M out) here; see long_context below.
    for provider, model, tin, want in (("openai", "gpt-4o-mini", M, 0.75), ("openai", "gpt-4o", M, 12.50),
                                       ("gemini", "gemini-2.5-flash", M, 2.80), ("gemini", "gemini-2.5-flash-lite", M, 0.50),
                                       ("gemini", "gemini-2.5-pro", 100_000, 10.125),
                                       ("gemini", "gemini-3.5-flash-lite", M, 2.80),
                                       ("claude", "claude-sonnet-5-6", M, 12.00), ("claude", "claude-haiku-5-5", 100_000, 0.51),
                                       ("claude", "claude-opus-5-6", M, 24.00), ("claude", "claude-sonnet-5-5", M, 12.00),
                                       ("claude", "claude-opus-5-5", M, 24.00)):
        got = cc(provider, model, tin, M, at=datetime(2026, 11, 7, tzinfo=UTC))
        check(near(got, want), f"pricing: {provider}/{model} {tin:,} in + 1M out = ${want}", got)
    check(near(cc("gemini", "gemini-2.5-pro", M, M), 17.50) and near(cc("claude", "claude-haiku-5-5", M, M), 3.00),
          "pricing: 1M-token prompts on gemini-2.5-pro / claude-haiku-5-5 use the long-prompt rates (2.50/15.00, 0.50/2.50)")
    check("gemini-2.0-flash-exp" not in aus.PRICING["gemini"], "pricing: the retired gemini-2.0-flash-exp is gone")
    check(near(cc("gemini", "gemini-2.5-flash", M, 0, audio_input=True), 1.00)
          and near(cc("gemini", "gemini-2.5-flash-lite", M, 0, audio_input=True), 0.30)
          and near(cc("gemini", "gemini-3.5-flash-lite", M, 0, audio_input=True), 0.30)
          and near(cc("gemini", "gemini-2.5-pro", 100_000, 0, audio_input=True), 0.125),
          "pricing: gemini audio input at the audio rate (2.5 flash 1.00, flash-lite 0.30, 3.5 flash-lite 0.30, "
          "others = text input)")
    before, after = datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)
    check(near(cc("gemini", "gemini-3.8-flash", M, M, at=before), 4.50)
          and near(cc("gemini", "gemini-3.8-flash", M, M, at=after), 9.00)
          and near(cc("gemini", "gemini-3.8-flash", M, 0, audio_input=True, at=before), 0.75)
          and near(cc("gemini", "gemini-3.8-flash", M, M, at=datetime(2026, 12, 31, 23, 59, 59)), 4.50),
          "pricing: gemini-3.8-flash 0.75/3.75 until 2026-12-31T23:59:59Z, 1.50/7.50 from 2027-01-01T00:00:00Z "
          "(naive = UTC; audio = text input)")
    check(near(cc("openai", " GPT-4o-Mini ", M, M), 0.75) and near(cc(" Gemini ", "GEMINI-2.5-FLASH", M, M), 2.80),
          "pricing: provider and model matched case-insensitively after trimming")
    check(near(cc("openai", "whisper-1", 0, 0, audio_seconds=90), 0.009)
          and near(cc("openai", "gpt-4o-mini-transcribe", 0, 0, audio_seconds=60), 0.003)
          and near(cc("openai", "gpt-transcribe", 0, 0, audio_seconds=60), 0.0045)
          and near(cc("openai", "gpt-4o-transcribe", 0, 0, audio_seconds=60), 0.006),
          "pricing: speech-to-text per minute (whisper-1 90 s = $0.009, gpt-4o-mini-transcribe 60 s = $0.003)")
    # unknown seconds: tokens are characters // 4; 5.5 characters per word, 2.5 words per second
    want = round(55 * 4 / 5.5 / 2.5 / 60 * 0.006, 6)
    check(near(cc("openai", "whisper-1", 55, 55), want) and want > 0 and near(aus.estimated_audio_seconds(55), 16.0),
          "pricing: per-minute with unknown seconds estimates them from the transcript tokens (55 tokens = 16 s)",
          (cc("openai", "whisper-1", 55, 55), want))

    # unknown models: never $0; warned once per (provider, model); unknown provider still 0
    aus._warned_unknown.clear()
    with LogCapture("ai_usage_service") as cap:
        got = [cc("openai", "gpt-9", M, M) for _ in range(3)]
        g = cc("gemini", "gemini-9-ultra", M, M, at=datetime(2026, 11, 7, tzinfo=UTC))
        g27 = cc("gemini", "gemini-9-ultra", M, M, at=after)
        a = cc("openai", "whisper-2", 0, 0, audio_seconds=60)
        a2 = cc("openai", "gpt-9o-transcribe", 0, 0, audio_seconds=120)
        c9 = cc("claude", "claude-next", M, M)
        none = cc("bard", "x", M, M)
    warns = [r.getMessage() for r in cap.at(logging.WARNING)]
    check(got == [12.5] * 3, "pricing_unknown: openai gpt-9 is priced at gpt-4o's prices (not 0)", got)
    check(near(g, 11.25) and near(g27, 11.50),
          "pricing_unknown: an unknown gemini model gets the highest gemini input and output prices, separately", (g, g27))
    check(near(a, 0.006) and near(a2, 0.012), "pricing_unknown: an unknown openai speech-to-text name is 0.006/min",
          (a, a2))
    check(near(c9, 24.0) and none == 0.0, "pricing_unknown: unknown claude model -> opus prices; unknown provider -> 0",
          (c9, none))
    check(sum("gpt-9" in w and "gpt-9o" not in w for w in warns) == 1 and len(warns) == 6,
          "pricing_unknown: the warning is logged once per (provider, model) per process", warns)

    # A: the served model is priced when known; snapshot names; unknown served -> requested
    dec = datetime(2026, 12, 5, tzinfo=UTC)
    check(near(cc("gemini", "gemini-2.5-pro", M, M, served_model="gemini-3.8-flash", at=dec), 4.50),
          "served_model: gemini-2.5-pro requested, gemini-3.8-flash served -> 3.8 flash prices")
    check(near(cc("gemini", "gemini-2.5-flash", M, M, served_model="models/gemini-3.5-flash-lite"), 2.80)
          and near(cc("openai", "gpt-4o-mini", M, M, served_model="gpt-4o-mini-2024-07-18"), 0.75)
          and near(cc("openai", "gpt-4o", M, M, served_model="gpt-4o-2024-08-06"), 12.5)
          and near(cc("claude", "claude-sonnet-5-6", M, M, served_model="claude-sonnet-5-6-20261221"), 12.0)
          and near(cc("gemini", "gemini-2.5-flash", M, M, served_model="gemini-2.5-flash-latest"), 2.80),
          "served_model: models/ prefix and -YYYY-MM-DD / -YYYYMMDD / -latest suffixes price as the base model")
    check(near(cc("gemini", "gemini-2.5-flash", M, M, served_model="gemini-2.5-flash-lite"), 0.50)
          and aus.resolve_model("gemini", "gemini-2.5-flash-lite") == "gemini-2.5-flash-lite"
          and aus.resolve_model("gemini", "gemini-2.5-flash-lite-2026-01-01") == "gemini-2.5-flash-lite",
          "served_model: gemini-2.5-flash-lite is never read as gemini-2.5-flash")
    check(near(cc("gemini", "gemini-2.5-pro", 100_000, M, served_model="gemini-x-preview"), 10.125)
          and near(cc("openai", "gpt-4o-mini", M, M, served_model="fake"), 0.75),
          "served_model: an unknown served model falls back to the requested model's prices")

    # B: cached input tokens
    check(near(cc("openai", "gpt-4o-mini", M, 0, cached_input_tokens=400_000), round(0.6 * 0.15 + 0.4 * 0.075, 6))
          and near(cc("openai", "gpt-4o", M, 0, cached_input_tokens=M), 1.25),
          "cached_tokens: openai gpt-4o-mini 1M prompt of which 400k cached = 600k x 0.15 + 400k x 0.075 per 1M")
    check(near(cc("gemini", "gemini-2.5-flash", M, 0, cached_input_tokens=400_000), round(0.6 * 0.30 + 0.4 * 0.03, 6))
          and near(cc("gemini", "gemini-2.5-flash-lite", M, 0, cached_input_tokens=M), 0.01)
          and near(cc("gemini", "gemini-2.5-pro", 100_000, 0, cached_input_tokens=100_000), 0.0125)
          and near(cc("gemini", "gemini-2.5-pro", M, 0, cached_input_tokens=100_000), round(0.1 * 0.25 + 0.9 * 2.50, 6))
          and near(cc("gemini", "gemini-3.5-flash-lite", M, 0, cached_input_tokens=M), 0.03)
          and near(cc("gemini", "gemini-3.8-flash", M, 0, cached_input_tokens=M, at=before), 0.075)
          and near(cc("gemini", "gemini-3.8-flash", M, 0, cached_input_tokens=M, at=after), 0.15),
          "cached_tokens: gemini cached rates (2.5 flash 0.03, flash-lite 0.01, 2.5 pro long prompt 0.25, "
          "3.5 flash-lite 0.03, 3.8 flash 0.075 then 0.15)")
    check(near(cc("gemini", "gemini-2.5-flash", M, 0, audio_input_tokens=M, cached_input_tokens=M), 0.10)
          and near(cc("gemini", "gemini-2.5-flash", M, 0, audio_input_tokens=500_000, cached_input_tokens=600_000),
                   round(0.5 * 0.03 + 0.1 * 0.10 + 0.4 * 1.00, 6)),
          "cached_tokens: cached tokens count against the text input first, then the audio (cached audio 0.10)")
    check(all(near(cc("claude", m, M, 0, cached_input_tokens=M), 0.10) for m in ("claude-sonnet-5-6", "claude-sonnet-5-5"))
          and all(near(cc("claude", m, M, 0, cached_input_tokens=M), 0.20) for m in ("claude-opus-5-6", "claude-opus-5-5"))
          and near(cc("claude", "claude-haiku-5-5", 100_000, 0, cached_input_tokens=100_000), 0.001)
          and near(cc("claude", "claude-sonnet-5-6", M, 0, cache_write_tokens=M), 2.50)
          and near(cc("claude", "claude-opus-5-6", M, 0, cache_write_tokens=M), 5.00)
          and near(cc("claude", "claude-haiku-5-5", 100_000, 0, cache_write_tokens=100_000), 0.0125)
          and near(cc("claude", "claude-sonnet-5-6", 3000, 0, cached_input_tokens=1000, cache_write_tokens=1000),
                   (1000 * 2.0 + 1000 * 0.1 + 1000 * 2.5) / M),
          "cached_tokens: claude cache reads (sonnet 0.10 and opus 0.20 = 0.05x, haiku 0.01 = 0.1x) and 5-minute "
          "cache writes (1.25x)")

    # C: the audio/text split, and the long-prompt rate cards
    check(near(cc("gemini", "gemini-2.5-flash", M, 0, audio_input_tokens=800_000), round(0.8 * 1.00 + 0.2 * 0.30, 6)),
          "audio_split: gemini audio tokens at 1.00, the rest at 0.30")
    close = lambda a, b: abs(a - b) < 2e-6  # noqa: E731  (the 6-decimal rounding of a half-micro-dollar)
    check(near(cc("gemini", "gemini-2.5-pro", 200_000, 0), 0.25) and close(cc("gemini", "gemini-2.5-pro", 200_001, 0),
                                                                           200_001 * 2.50 / M)
          and near(cc("gemini", "gemini-2.5-pro", 200_000, M), 10.25)
          and close(cc("gemini", "gemini-2.5-pro", 200_001, M), 200_001 * 2.50 / M + 15.0),
          "long_context: gemini-2.5-pro 200,000 prompt tokens at 1.25/10.00, 200,001 at 2.50/15.00",
          (cc("gemini", "gemini-2.5-pro", 200_001, 0), cc("gemini", "gemini-2.5-pro", 200_001, M)))
    check(near(cc("claude", "claude-haiku-5-5", 100_000, M), 0.51)
          and close(cc("claude", "claude-haiku-5-5", 100_001, M), 100_001 * 0.50 / M + 2.50),
          "long_context: claude-haiku-5-5 over 100,000 prompt tokens at 0.50/2.50")

    # review M7: gpt-4o*-transcribe billed by tokens when the call reported them (audio 6.00 / 3.00, text input
    # 2.50 / 1.25, output 10.00 / 5.00 per 1M); per minute otherwise; whisper-1 always per minute
    check(near(cc("openai", "gpt-4o-transcribe", M, M, audio_input_tokens=M), 16.00)
          and near(cc("openai", "gpt-4o-transcribe", M, 0, audio_input_tokens=800_000), round(0.8 * 6.00 + 0.2 * 2.50, 6))
          and near(cc("openai", "gpt-4o-mini-transcribe", M, M, audio_input_tokens=M), 8.00)
          and near(cc("openai", "gpt-4o-mini-transcribe", M, 0, audio_input_tokens=500_000),
                   round(0.5 * 3.00 + 0.5 * 1.25, 6)),
          "transcribe_tokens: gpt-4o-transcribe 1M audio + 1M out = $16; gpt-4o-mini-transcribe $8; text input apart")
    check(near(cc("openai", "gpt-4o-mini-transcribe", 600, 20, audio_input_tokens=600, audio_seconds=60), 0.003)
          and near(cc("openai", "gpt-4o-mini-transcribe", 55, 55), round(16.0 / 60 * 0.003, 6))
          and near(cc("openai", "whisper-1", M, M, audio_input_tokens=M),
                   round(aus.estimated_audio_seconds(M) / 60 * 0.006, 6)),
          "transcribe_tokens: a known duration or no audio tokens -> per minute; whisper-1 is never token-priced")
    aus._warned_unknown.discard(("openai", "gpt-5-transcribe"))
    check(near(cc("openai", "gpt-5-transcribe", M, M, audio_input_tokens=M), 16.00)
          and near(cc("openai", "gpt-5-transcribe", 0, 0, audio_seconds=60), 0.006),
          "transcribe_tokens: an unknown *transcribe* model with token usage gets the highest token prices")

    # review M9: -NNN version suffixes never cross from flash-lite to flash
    check(aus.resolve_model("gemini", "gemini-2.5-flash-lite-001") == "gemini-2.5-flash-lite"
          and aus.resolve_model("gemini", "gemini-2.5-flash-001") == "gemini-2.5-flash"
          and aus.resolve_model("gemini", "models/gemini-2.5-pro-002") == "gemini-2.5-pro",
          "resolve_model: -001 suffixes resolve to their own model (flash-lite stays flash-lite)")
    # review M5: "answered by" only for another model, not a dated snapshot of the same one
    check(not aus.served_differs("openai", "gpt-4o-mini", "gpt-4o-mini-2024-07-18")
          and not aus.served_differs("gemini", "gemini-2.5-flash", "models/gemini-2.5-flash-001")
          and not aus.served_differs("claude", "claude-sonnet-5-6", None)
          and not aus.served_differs("claude", "claude-sonnet-5-6", "")
          and aus.served_differs("gemini", "gemini-2.5-flash", "gemini-3.5-flash-lite")
          and aus.served_differs("gemini", "gemini-2.5-flash", "gemini-2.5-flash-lite")
          and aus.served_differs("claude", "claude-sonnet-5-6", "claude-sonnet-5-5")
          and aus.served_differs("gemini", "gemini-2.5-flash", "gemini-x-preview")
          and not aus.served_differs("openai", "my-custom-model", "my-custom-model-2026-01-01"),
          "served_differs: snapshots/aliases are the same model; another model (or an unknown one) differs")


async def cost_tracking_checks():
    """AI cost fix: track_ai_usage stores the cost and its detail, the cost cap sees it, and the recalculation
    script reprices stored rows (dry run, --apply, idempotent)."""
    import uuid
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from sqlalchemy import delete, insert, select

    from ai_usage_models import AIFeatureType, AIProviderType
    from ai_usage_service import calculate_cost, track_ai_usage
    from scripts import recalculate_ai_costs as rc
    from sql import ai_usage as ai_usage_db
    from sql.db import execute, fetch_all
    from sql.tables import ai_usage, users

    uid = f"t-cost-{uuid.uuid4().hex[:6]}"
    await execute(insert(users).values(id=uid, name="cost", email=f"{uid}@x.test", password="x"))
    try:
        since = datetime.now(UTC) - timedelta(seconds=5)
        rec = await track_ai_usage(uid, AIFeatureType.CHAT, AIProviderType.GEMINI, "gemini-2.5-flash", 1_000_000, 100_000,
                                   1_100_000, served_model="gemini-2.5-flash", cached_input_tokens=200_000)
        want = round(0.8 * 0.30 + 0.2 * 0.03 + 0.1 * 2.50, 6)
        rows = await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid))
        check(rec and abs(rec["estimated_cost_usd"] - want) < 1e-9 and len(rows) == 1
              and float(rows[0]["estimated_cost_usd"]) == want and rows[0]["cached_input_tokens"] == 200_000
              and rows[0]["served_model"] == "gemini-2.5-flash" and rows[0]["outcome"] == "used"
              and rows[0]["cost_estimated"] is False,
              "track_ai_usage: stores the new cost (2.5 flash at 0.30/2.50, cached at 0.03) and the detail columns", rows)
        spent = await ai_usage_db.user_cost_since(uid, since)
        check(abs(spent - want) < 1e-9, "track_ai_usage: the cost cap's user_cost_since sees the new cost", (spent, want))
        await track_ai_usage(uid, AIFeatureType.TRANSACTION_AUDIO_TRANSCRIPTION, AIProviderType.OPENAI, "whisper-1",
                             3, 3, 6, audio_seconds=90.0)
        rows = await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid).order_by(*USAGE_ORDER))
        check(float(rows[-1]["estimated_cost_usd"]) == 0.009 and rows[-1]["audio_seconds"] == 90.0,
              "track_ai_usage: whisper-1 90 s is stored as $0.009 with its audio_seconds", rows[-1])
        await track_ai_usage(uid, AIFeatureType.TRANSACTION_AUDIO_TRANSCRIPTION, AIProviderType.GEMINI,
                             "gemini-2.5-flash", 1000, 10, 1010, audio_input=True)
        rows = await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid).order_by(*USAGE_ORDER))
        check(rows[-1]["audio_input_tokens"] == 1000
              and float(rows[-1]["estimated_cost_usd"]) == round((1000 * 1.00 + 10 * 2.50) / 1e6, 6),
              "track_ai_usage: audio_input=True stores every input token as audio, priced at 1.00", rows[-1])
        await execute(delete(ai_usage).where(ai_usage.c.user_id == uid))

        # review M1: "answers given by a backup" counts used and cut-short backup answers, not rejected ones
        future = datetime(2031, 1, 1, tzinfo=UTC)  # alone in this window
        for n, outcome in enumerate(("rejected", "used", "cancelled", None, "rejected")):
            await execute(insert(ai_usage).values(id=f"{uid}-fb{n}", user_id=uid, feature_type="chat",
                                                  provider="claude", model_name="claude-sonnet-5-6",
                                                  fallback_from="gemini", outcome=outcome,
                                                  created_at=future + timedelta(seconds=n)))
        counts = await ai_usage_db.backup_answer_counts(future - timedelta(seconds=1))
        check(counts == {"gemini": 3}, "backup_answer_counts: rejected backup answers are not counted (M1)", counts)
        await execute(delete(ai_usage).where(ai_usage.c.user_id == uid))

        # the recalculation script: seeded rows at the old (wrong) costs
        t0 = datetime(2026, 11, 1, 12, tzinfo=UTC)
        seed = [
            # id, feature, provider, model, in, out, old cost, extra
            ("a", "chat", "gemini", "gemini-2.5-flash", 1_000_000, 100_000, 0.105, {}),
            ("b", "transaction_audio_transcription", "openai", "whisper-1", 55, 55, 0.0, {}),
            ("c", "transaction_audio_transcription", "gemini", "gemini-2.5-flash", 2000, 10, 0.000153, {}),
            ("d", "chat", "claude", "claude-sonnet-5-6", 1000, 100, 0.003, {}),  # already right: unchanged
            ("e", "chat", "openai", "gpt-4o-mini", 1_000_000, 0, 0.15, {"cached_input_tokens": 400_000,
                                                                        "served_model": "gpt-4o-mini-2024-07-18"}),
            ("f", "transaction_audio_transcription", "openai", "whisper-1", 3, 3, 0.0,
             {"audio_seconds": 30.0, "outcome": "used"}),
            ("g", "chat", "gemini", "gemini-3.8-flash", 1_000_000, 0, 0.0, {"created_at": datetime(2027, 1, 2, tzinfo=UTC)}),
            # review M9: the call date, not "now", picks the dated price (the last second of 2026)
            ("h", "chat", "gemini", "gemini-3.8-flash", 1_000_000, 0, 0.0,
             {"created_at": datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC)}),
            # review M2: a retired model (was $0): priced at gemini's highest prices, and listed
            ("i", "chat", "gemini", "gemini-2.0-flash-exp", 1000, 100, 0.0, {}),
            # review M3: a newer gemini voice row whose breakdown had no audio: text rate, not repriced as audio
            ("j", "transaction_audio_transcription", "gemini", "gemini-2.5-flash", 2000, 10, 0.000625, {"outcome": "used"}),
            # review M7: a newer gpt-4o-mini-transcribe row with its reported tokens: priced by tokens
            ("k", "transaction_audio_transcription", "openai", "gpt-4o-mini-transcribe", 600, 20, 0.0,
             {"outcome": "used", "audio_input_tokens": 600}),
        ]
        for i, f, p, m, tin, tout, cost, extra in seed:
            await execute(insert(ai_usage).values(**{
                "id": f"{uid}-{i}", "user_id": uid, "feature_type": f, "provider": p, "model_name": m,
                "input_tokens": tin, "output_tokens": tout, "total_tokens": tin + tout, "estimated_cost_usd": cost,
                "created_at": t0, **extra}))
        expect = {
            "a": round(0.30 + 0.1 * 2.50, 6),
            "b": round(16.0 / 60 * 0.006, 6),
            "c": round((2000 * 1.00 + 10 * 2.50) / 1e6, 6),
            "d": 0.003,
            "e": round(0.6 * 0.15 + 0.4 * 0.075, 6),
            "f": 0.003,
            "g": 1.50,
            "h": 0.75,
            "i": round((1000 * 1.25 + 100 * 10.00) / 1e6, 6),
            "j": 0.000625,
            "k": round((600 * 3.00 + 20 * 5.00) / 1e6, 6),
        }
        printed = []

        async def costs():
            got = await fetch_all(select(ai_usage.c.id, ai_usage.c.estimated_cost_usd).where(ai_usage.c.user_id == uid))
            return {r["id"].rsplit("-", 1)[1]: float(r["estimated_cost_usd"]) for r in got}
        old = await costs()
        dry = await rc.recalculate(False, user_id=uid, batch_size=3, out=printed.append)
        check(await costs() == old, "recalculate_dry_run: writes nothing", await costs())
        old_sum = sum(Decimal(str(s[6])) for s in seed)
        new_sum = sum(Decimal(str(v)).quantize(Decimal("0.000001")) for v in expect.values())
        check(dry["total"]["rows"] == 11 and dry["total"]["changed"] == 9 and dry["total"]["old"] == old_sum
              and dry["total"]["new"] == new_sum and dry["providers"]["claude"]["changed"] == 0
              and dry["providers"]["gemini"]["rows"] == 6 and dry["estimated_audio_rows"] == 1 and dry["applied"] == 0,
              "recalculate_dry_run: reports rows, old vs new sums per provider and in total, and the rows that change",
              (dry, old_sum, new_sum))
        unk = dry["unknown"]
        check(list(unk) == [("gemini", "gemini-2.0-flash-exp")]
              and unk[("gemini", "gemini-2.0-flash-exp")]["rows"] == 1
              and unk[("gemini", "gemini-2.0-flash-exp")]["new"] == Decimal(str(expect["i"])),
              "recalculate_unknown: the dry run lists each model missing from PRICING with rows and old/new cost (M2)",
              unk)
        text = "\n".join(printed)
        check("dry run" in text and "total" in text and "estimated" in text and "postgresql" not in text.lower()
              and "54329" not in text and "gemini/gemini-2.0-flash-exp: 1 row(s), old 0.000000, new 0.002250" in text
              and "--keep-unknown" in text,
              "recalculate_dry_run: the printout lists the unknown models (no connection string)", text)
        # --keep-unknown: the unknown model's row keeps its stored cost
        printed.clear()
        kept = await rc.recalculate(True, keep_unknown=True, user_id=uid, batch_size=3, out=printed.append)
        got = await costs()
        check(kept["applied"] == 8 and got["i"] == 0.0
              and all(abs(got[k] - v) < 1e-9 for k, v in expect.items() if k != "i")
              and "kept at their stored cost" in "\n".join(printed),
              "recalculate_keep_unknown: --apply --keep-unknown updates the known rows and leaves the unknown one",
              (kept["applied"], got))
        applied = await rc.recalculate(True, user_id=uid, batch_size=3, out=printed.append)
        got = await costs()
        check(applied["applied"] == 1 and all(abs(got[k] - v) < 1e-9 for k, v in expect.items()),
              "recalculate_apply: without --keep-unknown the remaining row is repriced too", (got, expect))
        check(got["j"] == 0.000625 and got["h"] == 0.75 and got["k"] == expect["k"],
              "recalculate: newer rows are not treated as legacy (M3); the call date picks 3.8's price (M9); "
              "gpt-4o-mini-transcribe rows are priced by their stored tokens (M7)", got)
        again = await rc.recalculate(True, user_id=uid, out=printed.append)
        check(again["applied"] == 0 and again["total"]["changed"] == 0 and await costs() == got,
              "recalculate_apply_again: a second --apply changes 0 rows", again["total"])
        # the stored detail columns are used: the same tokens with and without a recorded cache/served model differ
        check(abs(got["e"] - calculate_cost("openai", "gpt-4o-mini", 1_000_000, 0)) > 0.02,
              "recalculate: the stored cached tokens are priced at the cached rate")
    finally:
        await execute(delete(users).where(users.c.id == uid))  # ai_usage rows are NOT removed (user_id is SET NULL); the rest cascades


async def execute_status_delete():
    from sql.db import execute
    from sql.tables import ai_provider_status
    await execute(ai_provider_status.delete())


async def refresh_race_checks():
    """Task 7: load_panel must not overwrite a newer save_panel / clear_panel with a stale snapshot (in-memory store)."""
    from ai_providers import settings
    from ai_providers.types import FeatureSetting, Target

    T = Target
    store = settings.store
    orig = (store.list_feature_settings, store.upsert_feature_setting, store.delete_feature_setting)
    saved = (settings._env, dict(settings._env_units), settings._panel)
    rows: dict = {}
    ctl = {"hold": False, "reading": asyncio.Event(), "gate": asyncio.Event()}

    async def fake_list():
        snapshot = [dict(r) for r in rows.values()]   # what the database held when the read started
        if ctl["hold"]:
            ctl["reading"].set()
            await ctl["gate"].wait()                   # ... and the read finishes later
        return snapshot

    async def fake_upsert(feature, main_provider, main_model, backups, updated_by):
        rows[feature] = {"feature": feature, "main_provider": main_provider, "main_model": main_model,
                         "backups": backups}

    async def fake_delete(feature):
        return rows.pop(feature, None) is not None

    def arm():
        ctl.update(hold=True, reading=asyncio.Event(), gate=asyncio.Event())

    store.list_feature_settings, store.upsert_feature_setting, store.delete_feature_setting = (
        fake_list, fake_upsert, fake_delete)
    try:
        settings.set_panel_cache({})
        settings.reload_env({})
        x = FeatureSetting(T("openai", "gpt-4o"), (), "panel")
        y = FeatureSetting(T("claude", "claude-sonnet-5-6"), (), "panel")

        # a load that started before a newer save finishes after it: the save wins
        await settings.save_panel("chat", x, "t7@x")
        arm()
        task = asyncio.create_task(settings.load_panel())
        await ctl["reading"].wait()
        await settings.save_panel("chat", y, "t7@x")
        ctl["gate"].set()
        await task
        r = settings.resolve("chat")
        check(r.main == y.main and r.source == "panel", "refresh_race: a stale load does not overwrite a newer save", r)

        # ... and a newer clear
        arm()
        task = asyncio.create_task(settings.load_panel())
        await ctl["reading"].wait()
        await settings.clear_panel("chat")
        ctl["gate"].set()
        await task
        r = settings.resolve("chat")
        check(r.source == "default" and "chat" not in settings._panel,
              "refresh_race: a stale load does not bring back a cleared setting", r)

        # an undisturbed load still applies what is in the store
        ctl["hold"] = False
        rows["chat"] = {"feature": "chat", "main_provider": "openai", "main_model": "gpt-4o", "backups": None}
        await settings.load_panel()
        check(settings.resolve("chat").source == "panel" and settings.resolve("chat").main == T("openai", "gpt-4o"),
              "refresh_race: an undisturbed load applies the stored rows")
    finally:
        store.list_feature_settings, store.upsert_feature_setting, store.delete_feature_setting = orig
        settings._env, settings._panel = saved[0], saved[2]
        settings._env_units.clear()
        settings._env_units.update(saved[1])


ADMIN_FEATURES = ("chat", "chat_advanced", "insight_weekly", "insight_monthly", "insight_translation",
                  "insight_custom", "budget_suggestion", "budget_auto_create", "transaction_text", "transaction_image", "transaction_audio")
ADMIN_PROVIDERS = ("openai", "gemini", "claude")
ADMIN_PW = "t7-admin-pass-1"


def make_admins(c, db, prefix, roles):
    """Insert our own admins (never the root admin: test_api trips its login lockout); returns {role: email}."""
    import uuid
    from datetime import UTC, datetime

    import admin_utils
    made = {}
    for role in roles:
        email = f"{prefix}-{role}-{uuid.uuid4().hex[:6]}@example.com"
        db.admins.insert_one({"_id": str(uuid.uuid4()), "name": f"{prefix} {role}", "email": email,
                              "password": admin_utils.get_password_hash(ADMIN_PW), "role": role,
                              "created_at": datetime.now(UTC), "last_login": None})
        made[role] = email
    return made


def admin_login(c, email):
    r = c.post("/api/admin/login", json={"email": email, "password": ADMIN_PW})
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def admin_reset(c, headers):
    """Settings only through the admin API (the server has its own cache and health); fakes cleared."""
    stubenv.clear_fake_ai()
    for f in ADMIN_FEATURES:
        c.delete(f"/api/admin/ai/settings/{f}", headers=headers)
    for p in ADMIN_PROVIDERS:
        c.post(f"/api/admin/ai/test/{p}", headers=headers, json={})


async def admin_api_checks():
    """Task 7: /api/admin/ai settings, status and test, over HTTP against the stubbed server."""
    from datetime import UTC, datetime, timedelta

    import httpx
    from sqlalchemy import delete, insert

    from ai_providers import health, runner, settings
    from ai_providers.types import FeatureSetting, Prompt, Target
    from sql.db import execute
    from sql.tables import ai_provider_status, ai_usage, users

    T = Target
    c = httpx.Client(base_url="http://127.0.0.1:8765", timeout=60)
    db = __import__("pgcompat").get_db()
    made = make_admins(c, db, "t7", ("admin", "moderator", "super_admin"))

    def login(role):
        return admin_login(c, made[role])

    def reset():
        admin_reset(c, AD)

    uid = "t7-status-user"
    AD = MOD = SUP = {}
    try:
        AD, MOD, SUP = login("admin"), login("moderator"), login("super_admin")
        reset()

        # --- GET /settings
        r = c.get("/api/admin/ai/settings", headers=MOD)
        body = r.json() if r.status_code == 200 else {}
        feats = {f["key"]: f for f in body.get("features", [])}
        provs = {p["id"]: p for p in body.get("providers", [])}
        chat = feats.get("chat", {})
        check(r.status_code == 200 and set(feats) == set(ADMIN_FEATURES) and len(body["features"]) == 11
              and [f["key"] for f in body["features"]][:2] == ["chat", "chat_advanced"]
              and chat["effective"]["source"] == "default" and provs.get("claude", {}).get("configured") is True,
              "settings_get_moderator_ok", f"{r.status_code} {r.text[:300]}")
        check(set(provs) == set(ADMIN_PROVIDERS) and all(set(p) == {"id", "label", "configured"} for p in provs.values()),
              "settings_get: provider shape (known models are per feature)", provs)
        check(chat.get("effective") == {"main": {"provider": "gemini", "model": "gemini-3.5-flash-lite"},
                                        "backups": None, "source": "default"}
              and chat.get("panel") is None and chat.get("allowed") == ["openai", "gemini", "claude"]
              and chat.get("label")
              and set(chat) == {"key", "label", "allowed", "effective", "default_chain", "panel", "known_models"},
              "settings_get: feature shape", chat)
        # F1: each feature row lists the models its picker offers, per allowed provider
        audio = feats["transaction_audio"]
        gemini_models = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.5-pro"]
        check(audio.get("known_models") == {"openai": ["gpt-transcribe", "whisper-1", "gpt-4o-mini-transcribe", "gpt-4o-transcribe"],
                                            "gemini": gemini_models},
              "settings_get_known_models_per_feature: audio offers only the speech-to-text models on openai",
              audio.get("known_models"))
        check(chat.get("known_models") == {"openai": ["gpt-4o-mini", "gpt-4o"], "gemini": gemini_models,
                                           "claude": ["claude-sonnet-5-6", "claude-haiku-5-5", "claude-opus-5-6", "claude-sonnet-5-5",
                   "claude-opus-5-5"]}
              and all(set(f["known_models"]) == set(f["allowed"]) for f in feats.values())
              and not any("whisper-1" in ms for k, f in feats.items() if k != "transaction_audio"
                          for ms in f["known_models"].values()),
              "settings_get_known_models_per_feature: other features never offer whisper-1",
              {k: f.get("known_models") for k, f in feats.items()})
        check(chat.get("default_chain") == [{"provider": "openai", "model": "gpt-4o-mini"},
                                            {"provider": "claude", "model": "claude-sonnet-5-6"}],
              "settings_get: default_chain is what null backups expand to", chat.get("default_chain"))
        adv = feats.get("chat_advanced", {})
        check(adv.get("label") == "Advanced chat" and adv.get("allowed") == ["openai", "gemini", "claude"]
              and adv.get("effective") == {"main": {"provider": "claude", "model": "claude-sonnet-5-6"},
                                           "backups": None, "source": "default"}
              and adv.get("default_chain") == [{"provider": "openai", "model": "gpt-4o-mini"},
                                               {"provider": "gemini", "model": "gemini-3.5-flash-lite"}]
              and adv.get("known_models") == chat.get("known_models"),
              "settings_get: the 'Advanced chat' row (built-in claude-sonnet-5-6, the other providers as backups)", adv)
        check(feats["transaction_audio"]["allowed"] == ["openai", "gemini"]
              and [t["provider"] for t in feats["transaction_audio"]["default_chain"]] == ["gemini"],
              "settings_get: audio never offers or chains claude", feats["transaction_audio"])
        check("sk-" not in r.text and "AIza" not in r.text, "settings_get: no key material in the response")
        r2 = c.get("/api/admin/ai/settings")
        check(r2.status_code in (401, 403), "settings_get: no token is refused", r2.status_code)

        # --- PUT /settings/{feature}
        put = lambda feature, body, h=None: c.put(f"/api/admin/ai/settings/{feature}", headers=h or AD, json=body)  # noqa: E731
        claude = {"provider": "claude", "model": "claude-sonnet-5-6"}
        r = put("chat", {"main": claude, "backups": []})
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("effective") == {"main": claude, "backups": [], "source": "panel"}
              and j.get("warnings") == [] and j.get("panel") == {"main": claude, "backups": [], "source": "panel"},
              "settings_put_admin_ok_and_applied: PUT result", f"{r.status_code} {r.text[:300]}")
        r = c.get("/api/admin/ai/settings", headers=MOD)
        chat = {f["key"]: f for f in r.json()["features"]}["chat"]
        check(chat["effective"]["source"] == "panel" and chat["effective"]["main"] == claude
              and chat["effective"]["backups"] == [], "settings_put_admin_ok_and_applied: GET shows source panel", chat)
        check({f["key"]: f for f in r.json()["features"]}["insight_weekly"]["effective"]["source"] == "default",
              "settings_put: other features untouched")

        r = put("chat", {"main": claude, "backups": []}, MOD)
        check(r.status_code == 403, "settings_put_moderator_forbidden", r.status_code)
        r = c.put("/api/admin/ai/settings/chat", json={"main": claude, "backups": []})
        check(r.status_code in (401, 403), "settings_put: no token is refused", r.status_code)

        r = put("transaction_audio", {"main": claude, "backups": None})
        check(r.status_code == 422 and isinstance(r.json().get("detail"), list)
              and any("claude" in str(m).lower() for m in r.json()["detail"]),
              "settings_put_claude_audio_422", f"{r.status_code} {r.text[:200]}")
        r = put("chat", {"main": {"provider": "openai", "model": "gpt-4o"}, "backups": [
            {"provider": "openai", "model": "gpt-4o"}]})
        check(r.status_code == 422, "settings_put_duplicates_422: backup repeats the main", f"{r.status_code} {r.text[:200]}")
        r = put("chat", {"main": claude, "backups": [{"provider": "gemini", "model": "gemini-2.5-pro"},
                                                      {"provider": "gemini", "model": "gemini-2.5-pro"}]})
        check(r.status_code == 422, "settings_put_duplicates_422: a backup repeats an earlier backup", f"{r.status_code} {r.text[:200]}")
        chat = {f["key"]: f for f in c.get("/api/admin/ai/settings", headers=AD).json()["features"]}["chat"]
        check(chat["effective"]["main"] == claude and chat["effective"]["backups"] == [],
              "settings_put: a rejected PUT leaves the saved setting alone", chat["effective"])

        r = put("nope", {"main": claude, "backups": None})
        check(r.status_code == 404, "settings_put: unknown feature is 404", r.status_code)
        bad_bodies = {
            "unknown provider": {"main": {"provider": "bogus", "model": "x"}, "backups": None},
            "empty model": {"main": {"provider": "claude", "model": "   "}, "backups": None},
            "missing model": {"main": {"provider": "claude"}, "backups": None},
            "missing main": {"backups": None},
            "unknown field": {"main": claude, "backups": None, "extra": 1},
            "unknown nested field": {"main": {**claude, "key": "x"}, "backups": None},
            "backups not a list": {"main": claude, "backups": "none"},
            "model not a string": {"main": {"provider": "claude", "model": 5}, "backups": None},
            "bad backup": {"main": claude, "backups": [{"provider": "bogus", "model": "x"}]},
        }
        for label, b in bad_bodies.items():
            r = put("chat", b)
            check(r.status_code == 422, f"settings_put_422: {label}", f"{r.status_code} {r.text[:160]}")
        r = c.put("/api/admin/ai/settings/chat", headers=AD, content=b"not json")
        check(r.status_code == 422, "settings_put_422: not JSON", r.status_code)

        # F1: a model the feature cannot use is a 422 with a readable message (shown inline by the admin page)
        r = put("transaction_audio", {"main": {"provider": "openai", "model": "gpt-4o-mini"}, "backups": None})
        d = r.json().get("detail") if r.status_code == 422 else None
        check(r.status_code == 422 and isinstance(d, list) and len(d) == 1 and isinstance(d[0], str)
              and "speech-to-text" in d[0] and "gpt-4o-mini" in d[0],
              "settings_put_model_mismatch_422: audio on openai gpt-4o-mini", f"{r.status_code} {r.text[:300]}")
        r = put("chat", {"main": claude, "backups": [{"provider": "openai", "model": "whisper-1"}]})
        d = r.json().get("detail") if r.status_code == 422 else None
        check(r.status_code == 422 and isinstance(d, list) and len(d) == 1 and d[0].startswith("backup 1")
              and "voice input" in d[0], "settings_put_model_mismatch_422: whisper-1 as a chat backup", f"{r.status_code} {r.text[:300]}")
        r = put("transaction_audio", {"main": {"provider": "openai", "model": "gpt-4o-transcribe"},
                                      "backups": [{"provider": "gemini", "model": "gemini-2.5-pro"}]})
        check(r.status_code == 200, "settings_put: audio accepts an openai *transcribe* model and any gemini model",
              f"{r.status_code} {r.text[:300]}")
        c.delete("/api/admin/ai/settings/transaction_audio", headers=AD)

        # F7: a model name that looks like an API key is a 422 that never echoes it, and nothing is stored or logged
        secret = "sk-proj-t7PASTEDkey1234567890"
        r = put("chat", {"main": {"provider": "openai", "model": secret}, "backups": None})
        check(r.status_code == 422 and secret not in r.text and "API key" in r.text,
              "settings_put_key_like_model_422: rejected without echoing the key", f"{r.status_code} {r.text[:300]}")
        r = put("chat", {"main": claude, "backups": [{"provider": "gemini", "model": "AIzaSyT7pastedKEY12345"}]})
        check(r.status_code == 422 and "AIzaSy" not in r.text, "settings_put_key_like_model_422: a key-like backup too",
              f"{r.status_code} {r.text[:300]}")
        g = c.get("/api/admin/ai/settings", headers=AD)
        check(secret not in g.text and "AIzaSyT7" not in g.text
              and {f["key"]: f for f in g.json()["features"]}["chat"]["effective"]["main"] == claude,
              "settings_put_key_like_model_422: the saved setting is unchanged and no key is returned", g.text[:300])

        r = put("chat", {"main": {"provider": "openai", "model": " gpt-4o "}, "backups": None})
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j["effective"]["main"]["model"] == "gpt-4o" and j["effective"]["backups"] is None
              and [t["provider"] for t in j["default_chain"]] == ["gemini", "claude"],
              "settings_put: null backups means default; model is trimmed; default_chain follows the main", f"{r.status_code} {r.text[:300]}")
        r = put("chat", {"main": {"provider": "openai", "model": "gpt-4o"},
                         "backups": [{"provider": "claude", "model": "claude-haiku-5-5"}]})
        check(r.status_code == 200 and r.json()["effective"]["backups"] == [{"provider": "claude", "model": "claude-haiku-5-5"}],
              "settings_put: explicit backups are stored", r.text[:300])

        # --- unconfigured main: the handler's warnings come from setting_warnings (the server has every key)
        w = settings.setting_warnings(FeatureSetting(T("claude", "claude-sonnet-5-6"), (), "panel"),
                                      configured=lambda p: p != "claude")
        check(len(w) == 1 and "claude" in w[0].lower(), "unconfigured_warning", w)

        # --- DELETE
        r = c.delete("/api/admin/ai/settings/chat", headers=MOD)
        check(r.status_code == 403, "settings_delete: moderator forbidden", r.status_code)
        r = c.delete("/api/admin/ai/settings/nope", headers=AD)
        check(r.status_code == 404, "settings_delete: unknown feature is 404", r.status_code)
        r = c.delete("/api/admin/ai/settings/chat", headers=AD)
        j = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and j.get("effective", {}).get("source") in ("server", "default")
              and j.get("panel") is None, "settings_delete_resets", f"{r.status_code} {r.text[:300]}")
        chat = {f["key"]: f for f in c.get("/api/admin/ai/settings", headers=AD).json()["features"]}["chat"]
        check(chat["effective"]["source"] in ("server", "default") and chat["panel"] is None,
              "settings_delete_resets: GET agrees", chat)
        r = c.delete("/api/admin/ai/settings/chat", headers=AD)
        check(r.status_code == 200, "settings_delete: deleting again is harmless", r.status_code)

        # --- POST /test/{provider}
        r = c.post("/api/admin/ai/test/openai", headers=MOD, json={})
        check(r.status_code == 403, "test: moderator forbidden", r.status_code)
        r = c.post("/api/admin/ai/test/bogus", headers=AD, json={})
        check(r.status_code == 404, "test: unknown provider is 404", r.status_code)
        r = c.post("/api/admin/ai/test/openai", headers=AD, json={"model": "gpt-4o-mini", "x": 1})
        check(r.status_code == 422, "test: unknown field is 422", r.status_code)
        r = c.post("/api/admin/ai/test/openai", headers=AD, json={"model": "  "})
        check(r.status_code == 422, "test: empty model is 422", r.status_code)
        before = len(outbox_lines())
        r = c.post("/api/admin/ai/test/claude", headers=AD, json={"model": "claude-haiku-5-5"})
        calls = _outbox_ai_calls(before)
        check(r.status_code == 200 and r.json() == {"ok": True} and [x.get("model") for x in calls] == ["claude-haiku-5-5"],
              "test: success pings the given model", f"{r.status_code} {r.text} {calls}")
        before = len(outbox_lines())
        r = c.post("/api/admin/ai/test/openai", headers=AD)
        calls = _outbox_ai_calls(before)
        check(r.status_code == 200 and r.json() == {"ok": True} and [x.get("model") for x in calls] == ["gpt-4o-mini"],
              "test: no body pings the provider's default model", f"{r.status_code} {r.text} {calls}")

        def status_of(provider):
            body = c.get("/api/admin/ai/status", headers=MOD).json()
            return {p["id"]: p for p in body["providers"]}[provider]

        s = status_of("openai")
        check(s["state"] == "working" and s["configured"] is True and s["last_success_at"],
              "status: a successful test makes the provider working", s)

        # --- status after a failed test, and redaction
        stubenv.set_fake_ai(claude="echo_key")
        r = c.post("/api/admin/ai/test/claude", headers=AD, json={})
        j = r.json()
        check(r.status_code == 200 and j.get("ok") is False and "sk-e2e" not in r.text and j.get("error"),
              "status_shape_and_redaction: the test reports a redacted error", r.text)
        rs = c.get("/api/admin/ai/status", headers=MOD)
        sj = rs.json()
        s = {p["id"]: p for p in sj["providers"]}["claude"]
        check(rs.status_code == 200 and "sk-e2e" not in rs.text and "sk-ant" not in rs.text and "AIza" not in rs.text
              and s["state"] == "failing" and "[redacted]" in (s["last_error"] or ""),
              "status_shape_and_redaction: status is redacted and failing", f"{rs.status_code} {s}")
        check([p["id"] for p in sj["providers"]] == list(ADMIN_PROVIDERS)
              and all(set(p) == {"id", "label", "configured", "state", "cooling_until", "cooling_models", "last_error",
                                 "last_error_at", "last_success_at", "backup_answers_24h"} for p in sj["providers"])
              and all(p["state"] in ("working", "failing", "cooling", "unused") for p in sj["providers"])
              and s["cooling_until"] is None and s["cooling_models"] == [] and s["last_error_at"],
              "status_shape_and_redaction: status shape", sj)
        r = c.get("/api/admin/ai/status")
        check(r.status_code in (401, 403), "status: no token is refused", r.status_code)
        stubenv.clear_fake_ai()

        # a failed test does not take the provider out of rotation; a success afterwards puts it back to working
        r = c.post("/api/admin/ai/test/claude", headers=AD, json={})
        s = status_of("claude")
        check(r.json() == {"ok": True} and s["state"] == "working" and s["cooling_until"] is None,
              "test: a later success makes the provider working again", s)

        # not configured: no SDK call (R10)
        import ai_admin_routes
        from ai_providers.clients.base import get_client
        gc = get_client("claude")
        orig_cfg, orig_ping = gc.configured, gc.ping
        pings = []

        async def ping_spy(model):
            pings.append(model)

        gc.configured = lambda: False
        gc.ping = ping_spy
        try:
            out = await ai_admin_routes.test_provider("claude", ai_admin_routes.TestBody(), {"_id": "x", "email": "x"})
        finally:
            gc.configured, gc.ping = orig_cfg, orig_ping
        check(out == {"ok": False, "error": "not configured"} and pings == [],
              "test: an unconfigured provider answers 'not configured' without calling the SDK", (out, pings))

        # --- status_backup_count: one fallback from claude, then one old row and one other provider
        health.reset()
        await execute(delete(ai_usage).where((ai_usage.c.user_id == uid) | (ai_usage.c.id == "t7-old-row")))
        await execute(delete(users).where(users.c.id == uid))
        await execute(insert(users).values(id=uid, name="t7", email="t7-status@x.test", password="x"))
        n0 = status_of("claude")["backup_answers_24h"]
        g0 = status_of("gemini")["backup_answers_24h"]
        saved = (settings._env, dict(settings._env_units), settings._panel)
        try:
            settings.reload_env({})
            settings.set_panel_cache({"chat": FeatureSetting(T("claude", "claude-sonnet-5-6"), None, "panel")})
            stubenv.set_fake_ai(claude="billing")
            res = await runner.run("chat", user_id=uid, call=runner.default_call(Prompt("s", "u"), "chat"))
        finally:
            stubenv.clear_fake_ai()
            settings._env, settings._panel = saved[0], saved[2]
            settings._env_units.clear()
            settings._env_units.update(saved[1])
            health.reset()
        check(res.fallback_from == "claude", "status_backup_count: the in-process run fell back from claude", res)
        await execute(insert(ai_usage).values(
            id="t7-old-row", user_id=uid, feature_type="chat", provider="openai", model_name="gpt-4o-mini",
            fallback_from="gemini", created_at=datetime.now(UTC) - timedelta(hours=30)))
        s = status_of("claude")
        check(s["backup_answers_24h"] == n0 + 1 and s["backup_answers_24h"] >= 1,
              "status_backup_count: claude counts the fallback", s)
        check(status_of("gemini")["backup_answers_24h"] == g0, "status_backup_count: rows older than 24 h are not counted",
              status_of("gemini"))
        check(s["state"] == "failing" and "credit balance" in (s["last_error"] or ""),
              "status: the runner's billing failure shows as the last error", s)

        # --- admin_logs_written
        r = c.get("/api/admin/logs", headers=SUP, params={"limit": 100})
        logs = r.json() if r.status_code == 200 else []
        mine = [x for x in logs if x["admin_email"] == made["admin"]]
        upd = [x for x in mine if x["action"] == "ai_setting_update"]
        rst = [x for x in mine if x["action"] == "ai_setting_reset"]
        check(any("chat: main=openai:gpt-4o" in (x.get("details") or "") for x in upd)
              and any((x.get("details") or "").startswith("chat:") for x in rst)
              and not any("sk-" in (x.get("details") or "") for x in mine),
              "admin_logs_written: ai_setting_update and ai_setting_reset are logged", [x["action"] for x in mine][:6])
        n_logs = len(mine)
        c.delete("/api/admin/ai/settings/chat", headers=AD)  # nothing stored now: nothing to log
        r = c.get("/api/admin/logs", headers=SUP, params={"limit": 100})
        check(len([x for x in r.json() if x["admin_email"] == made["admin"]]) == n_logs,
              "admin_logs_written: resetting a setting that has no panel row writes no log entry")
    finally:
        try:
            reset()
        finally:
            health.reset()
            try:
                # ai_usage.user_id is ON DELETE SET NULL: delete this person's rows (and the fixed-id old row) explicitly
                await execute(delete(ai_usage).where((ai_usage.c.user_id == uid) | (ai_usage.c.id == "t7-old-row")))
                await execute(delete(users).where(users.c.id == uid))
                await execute(ai_provider_status.delete())
            finally:
                db.admins.delete_many({"email": {"$in": list(made.values())}})
                c.close()


def sse_frames(r):
    return [json.loads(line[6:]) for line in r.text.split("\n") if line.startswith("data: ")]


async def chat_checks():
    """Task 8: /api/chat/stream runs on the provider runner (one chatbot; ai_provider is validated and ignored)."""
    import uuid
    from datetime import UTC, datetime, timedelta

    import httpx
    from sqlalchemy import delete, func, select

    from sql.db import execute, fetch_all, fetch_value
    from sql.tables import ai_usage, chat_messages, chat_sessions, users

    c = httpx.Client(base_url="http://127.0.0.1:8765", timeout=60)
    db = __import__("pgcompat").get_db()
    made = make_admins(c, db, "t8", ("admin",))
    email, pw = f"t8-chat-{uuid.uuid4().hex[:6]}@example.com", "T8ChatPass123"
    uid = None
    AD = {}
    try:
        AD = admin_login(c, made["admin"])
        admin_reset(c, AD)
        r = c.post("/api/auth/register", json={"name": "T8 Chat", "email": email, "password": pw})
        db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
        uid = db.users.find_one({"email": email})["_id"]
        set_plan_sql(uid, "plus", in_days(30))
        U = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": email, "password": pw}).json()["access_token"]}
        r = c.post("/api/transactions", headers=U, json={
            "type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries", "amount": 12.5,
            "currency": "usd", "date": datetime.now(UTC).isoformat(), "description": "t8 groceries"})
        check(r.status_code == 200, "chat setup: a premium user with one transaction", f"{r.status_code} {r.text[:200]}")

        def chat(body):
            before = len(outbox_lines())
            resp = c.post("/api/chat/stream", headers=U, json=body)
            frames = sse_frames(resp) if resp.status_code == 200 else []
            return resp, frames, [x.get("provider") for x in _outbox_ai_calls(before)]

        def meta_first(frames):
            """Task 5 (plans): the stream opens with one meta frame (chunk "", done false, the mode used)."""
            return bool(frames) and frames[0].get("chunk") == "" and frames[0].get("done") is False and "mode_used" in frames[0]

        def normal_reply(resp, frames):
            chunks = [f for f in frames[1:-1] if f.get("done") is False and f.get("chunk")]
            last = frames[-1] if frames else {}
            return (resp.status_code == 200 and meta_first(frames) and chunks and len(chunks) == len(frames) - 2
                    and not any("error" in f for f in frames) and last.get("done") is True
                    and last.get("full_response") == "".join(f["chunk"] for f in chunks)
                    and "Fake answer" in last["full_response"])

        async def n_messages():
            return await fetch_value(select(func.count()).select_from(
                chat_messages.join(chat_sessions, chat_messages.c.session_id == chat_sessions.c.id))
                .where(chat_sessions.c.user_id == uid))

        async def usage():
            return await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid).order_by(*USAGE_ORDER))

        claude = {"provider": "claude", "model": "claude-sonnet-5-6"}
        put = lambda body: c.put("/api/admin/ai/settings/chat", headers=AD, json=body)  # noqa: E731

        # --- chat = claude from the panel
        r = put({"main": claude, "backups": None})
        check(r.status_code == 200, "chat: PUT chat = claude", f"{r.status_code} {r.text[:200]}")
        m0, u0 = await n_messages(), len(await usage())
        r, fr, called = chat({"message": "How much did I spend?"})
        check(normal_reply(r, fr) and called == ["claude"], "chat_uses_panel_provider",
              f"{r.status_code} {called} {fr[-2:]}")
        rows = await usage()
        check(len(rows) == u0 + 1 and rows[-1]["provider"] == "claude" and rows[-1]["feature_type"] == "chat"
              and rows[-1]["model_name"] == "claude-sonnet-5-6" and rows[-1]["fallback_from"] is None,
              "chat: exactly one usage row per exchange, from the runner (no duplicate tracking)",
              [(x["provider"], x["model_name"], x["fallback_from"]) for x in rows[u0:]])
        check(await n_messages() == m0 + 2, "chat: a successful exchange is saved to history", (m0, await n_messages()))

        for old in ("gemini", "openai"):
            r, fr, called = chat({"message": "hi", "ai_provider": old})
            check(normal_reply(r, fr) and called == ["claude"], f"chat_ignores_ai_provider_field: {old}",
                  f"{r.status_code} {called} {fr[-1:]}")

        r = c.post("/api/chat/stream", headers=U, json={"message": "hi", "ai_provider": "bard"})
        check(r.status_code == 422, "chat_invalid_ai_provider_422", f"{r.status_code} {r.text[:200]}")

        # --- claude has no credit: the default backups answer and the app sees a normal reply
        stubenv.set_fake_ai(claude="billing")
        u0 = len(await usage())
        r, fr, called = chat({"message": "hi"})
        check(normal_reply(r, fr) and called == ["claude", "openai"], "chat_fallback_invisible",
              f"{r.status_code} {called} {fr[-2:]}")
        rows = await usage()
        check(len(rows) == u0 + 1 and rows[-1]["provider"] == "openai" and rows[-1]["fallback_from"] == "claude",
              "chat_fallback_invisible: the usage row names the answering provider and fallback_from",
              [(x["provider"], x["fallback_from"]) for x in rows[u0:]])
        admin_reset(c, AD)

        # --- every provider fails: today's error frame, nothing saved, no usage row
        r = put({"main": claude, "backups": []})
        stubenv.set_fake_ai(claude="billing")
        m0, u0 = await n_messages(), len(await usage())
        r, fr, called = chat({"message": "hi"})
        last = fr[-1] if fr else {}
        check(r.status_code == 200 and len(fr) == 2 and meta_first(fr) and last.get("done") is True and last.get("error")
              and "credit" not in r.text and called == ["claude"],
              "chat_all_fail_error_frame_no_history: the meta frame, then one error frame", f"{r.status_code} {called} {fr}")
        check(await n_messages() == m0 and len(await usage()) == u0,
              "chat_all_fail_error_frame_no_history: no history, no usage row", (m0, u0))
        check(last.get("error") == "Ko Toe Pwar can't answer right now. Please try again in a moment.",
              "chat_all_fail: the error frame names Ko Toe Pwar (English user)", last.get("error"))
        r = c.put("/api/auth/language", headers=U, json={"language": "my"})
        try:
            r, fr, called = chat({"message": "hi"})
            last = fr[-1] if fr else {}
            check(r.status_code == 200 and last.get("done") is True
                  and last.get("error") == "ကိုတိုးပွား ယခု မဖြေနိုင်သေးပါ။ ခဏအကြာတွင် ထပ်ကြိုးစားပါ။",
                  "chat_all_fail: a Myanmar user gets the error frame in Myanmar", f"{r.status_code} {fr}")
        finally:
            c.put("/api/auth/language", headers=U, json={"language": "en"})
        admin_reset(c, AD)

        # --- the provider fails after the first chunk: chunks, then the error frame; nothing saved
        put({"main": {"provider": "gemini", "model": "gemini-3.5-flash-lite"}, "backups": None})
        stubenv.set_fake_ai(gemini="fail_mid_stream")
        m0 = await n_messages()
        r, fr, called = chat({"message": "hi"})
        check(r.status_code == 200 and len(fr) >= 3 and meta_first(fr) and fr[1].get("chunk") and fr[-1].get("error")
              and fr[-1].get("done") is True and called == ["gemini"],
              "chat: a mid-stream failure ends with the error frame (no second provider)", f"{called} {fr}")
        check(await n_messages() == m0, "chat: a mid-stream failure is not saved to history")
        admin_reset(c, AD)

        # --- with look-ups the start of an answer is held back, so a failure there still moves to the backup
        put({"main": claude, "backups": None})
        stubenv.set_fake_ai(claude="fail_mid_stream")
        r, fr, called = chat({"message": "hi"})
        check(normal_reply(r, fr) and fr[-1]["full_response"] == stubenv.FAKE_REPLY and called == ["claude", "openai"],
              "chat: a failure before any text went out is answered by the backup alone", f"{called} {fr}")
        admin_reset(c, AD)

        # --- refresh-data accepts and ignores ai_provider
        for q, want in (({}, 200), ({"ai_provider": "gemini"}, 200), ({"ai_provider": "openai"}, 200),
                        ({"ai_provider": "bard"}, 422)):
            r = c.post("/api/chat/refresh-data", headers=U, params=q)
            check(r.status_code == want, f"chat refresh-data {q or 'no ai_provider'} -> {want}", f"{r.status_code} {r.text[:200]}")

        await _chat_inprocess_checks(uid)
    finally:
        try:
            if AD:
                admin_reset(c, AD)
        finally:
            try:
                if uid:
                    await execute(delete(users).where(users.c.id == uid))  # ai_usage rows are NOT removed (user_id is SET NULL); the rest cascades
            finally:
                db.admins.delete_many({"email": {"$in": list(made.values())}})
                c.close()


async def _chat_inprocess_checks(uid):
    """FinancialChatbot.stream_chat in-process: prompt, temperatures, final usage, closing and runner outcomes."""
    from ai_chatbot import ChatServiceError, financial_chatbot
    from ai_providers import health, runner, settings
    from ai_providers.errors import AllProvidersFailed
    from ai_providers.types import Completion, Target
    from sql import books as books_db

    book = await books_db.ensure_personal_book(uid)  # the chat is about the user's personal book
    saved = (settings._env, dict(settings._env_units), settings._panel)
    health.reset()
    stubenv.clear_fake_ai()
    try:
        settings.set_panel_cache({})
        settings.reload_env({})

        async def collect(**kw):
            items = []
            async for item in financial_chatbot.stream_chat(book, "How much did I spend?", person_id=uid, **kw):
                items.append(item)
            return items

        for style, temp in (("normal", 0.3), ("concise", 0.2), ("explanatory", 0.4), ("odd", 0.3)):
            items = await collect(response_style=style)
            cfg = stubenv.LAST_KWARGS["gemini"]["config"]
            check(cfg.temperature == temp and cfg.max_output_tokens == 4000,
                  f"chat prompt: {style} style sends temperature {temp} and max tokens 4000",
                  (cfg.temperature, cfg.max_output_tokens))
        sysmsg = cfg.system_instruction or ""
        user_msg = stubenv.LAST_KWARGS["gemini"]["contents"]
        check(sysmsg.startswith("You are Ko Toe Pwar (ကိုတိုးပွား), the friendly money helper of the Toe Pwar app")
              and "Flow Finance AI" not in sysmsg and "Toe Pwar AI" not in sysmsg
              and "How much did I spend?" in user_msg and "Name: [NAME]" in user_msg and "T8 Chat" not in user_msg,
              "chat prompt: persona Ko Toe Pwar; the user prompt carries the profile and the question", sysmsg[:80])
        check("asks who you are" in sysmsg and "I'm Ko Toe Pwar" in sysmsg and "ကျွန်တော် ကိုတိုးပွားပါ" in sysmsg
              and "LANGUAGE CAPABILITY" in sysmsg and "CRITICAL RULES FOR ACCURACY" in sysmsg,
              "chat prompt: says his name in the user's language when asked who he is; the rest is kept",
              sysmsg[:200])
        text = "".join(t for t, u in items if t)
        final = items[-1]
        check(final[0] == "" and final[1] == {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15,
                                               "model_name": "gemini-3.5-flash-lite", "provider": "gemini",
                                               "fallback_from": None}
              and all(u is None for _, u in items[:-1]) and "Fake answer" in text,
              "chat stream_chat: chunks with None, then one final usage dict", items[-2:])

        await collect(chat_history=[{"role": "user", "content": "earlier question"},
                                    {"role": "assistant", "content": "earlier answer"}])
        user_msg = stubenv.LAST_KWARGS["gemini"]["contents"]
        # (AI audit: the speakers are "User" and "Ko Toe Pwar", under a note that the data above is current)
        check("User: earlier question" in user_msg and "Ko Toe Pwar: earlier answer" in user_msg,
              "chat prompt: the recent history is in the user prompt")

        # The runner is replaced to drive the outcomes the fakes can't reach directly.
        orig = runner.run_stream
        t = Target("claude", "claude-sonnet-5-6")
        closed = []

        def fake(*outcomes):
            async def run_stream(feature, *, user_id, prompt):
                try:
                    for o in outcomes:
                        if isinstance(o, BaseException):
                            raise o
                        yield o
                finally:
                    closed.append(feature)
            return run_stream

        try:
            runner.run_stream = fake("one", "two", runner.RunResult("onetwo", t, None, Completion("onetwo", 1, 1, "stop")))
            gen = financial_chatbot.stream_chat(book, "hi", person_id=uid)
            first = await gen.__anext__()
            await gen.aclose()
            check(first == ("one", None) and closed == ["chat"],
                  "chat: closing the chat stream early closes the runner stream at once", (first, closed))

            runner.run_stream = fake("partial", runner.RunResult("partial", t, "gemini", Completion("partial", 3, 2, "filtered")))
            try:
                items = await collect()
                err = None
            except Exception as e:  # noqa: BLE001
                items, err = [], e
            check(err is None and items[0] == ("partial", None) and items[-1][1]["provider"] == "claude"
                  and items[-1][1]["fallback_from"] == "gemini" and len(items) == 2,
                  "chat: a filtered ending after chunks ends the stream normally (text already sent stands)",
                  (items, err))

            runner.run_stream = fake(AllProvidersFailed([]))
            try:
                await collect()
                err = None
            except Exception as e:  # noqa: BLE001
                err = e
            check(isinstance(err, ChatServiceError) and err.user_message == ChatServiceError.DEFAULT_MESSAGE
                  and "Ko Toe Pwar" in err.user_message and err.message_for("en") == ChatServiceError.DEFAULT_MESSAGE
                  and "ကိုတိုးပွား" in err.message_for("my"),
                  "chat: AllProvidersFailed becomes ChatServiceError with the default message, naming Ko Toe Pwar (EN / MY)",
                  repr(err))
            specific = ChatServiceError("We couldn't load your account. Please log in again.")
            check(specific.message_for("my") == specific.user_message,
                  "chat: a specific ChatServiceError message is sent as it is", specific.message_for("my"))
        finally:
            runner.run_stream = orig
    finally:
        stubenv.clear_fake_ai()
        health.reset()
        settings._env, settings._panel = saved[0], saved[2]
        settings._env_units.clear()
        settings._env_units.update(saved[1])


LONG_INSIGHT = "".join(
    f"## Section {n}\n" + "".join(f"- Point {n}.{i}: you spent $1{i}.00 on groceries this week.\n" for i in range(30))
    for n in range(4))  # about 6000 characters in 4 markdown sections: the chunked retry needs several chunks


async def insight_checks():
    """Task 9: insights run on the provider runner (one row per user, read across providers, translation)."""
    import uuid
    from datetime import UTC, datetime, timedelta

    import httpx
    from sqlalchemy import delete

    from sql.db import execute
    from sql.tables import users

    c = httpx.Client(base_url="http://127.0.0.1:8765", timeout=120)
    db = __import__("pgcompat").get_db()
    made = make_admins(c, db, "t9", ("admin",))
    AD = {}
    uids = []

    def premium_user(label, with_tx=True):
        email, pw = f"t9-{label}-{uuid.uuid4().hex[:6]}@example.com", "T9InsightPass123"
        c.post("/api/auth/register", json={"name": f"T9 {label}", "email": email, "password": pw})
        db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
        uid = db.users.find_one({"email": email})["_id"]
        set_plan_sql(uid, "plus", in_days(30))
        uids.append(uid)
        hdr = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": email, "password": pw}).json()["access_token"]}
        if with_tx:
            c.post("/api/transactions", headers=hdr, json={
                "type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries", "amount": 12.5,
                "currency": "usd", "date": app_now().isoformat(), "description": "t9 groceries"})
        return uid, hdr

    def newest(uid, insight_type="weekly"):
        return db.insights.find_one({"user_id": uid, "insight_type": insight_type}, sort=[("generated_at", -1)])

    def n_rows(uid):
        return db.insights.count_documents({"user_id": uid})

    def put(feature, provider, model, backups=None):
        return c.put(f"/api/admin/ai/settings/{feature}", headers=AD,
                     json={"main": {"provider": provider, "model": model}, "backups": backups})

    def calls(before):
        return [x.get("provider") for x in _outbox_ai_calls(before)]

    try:
        AD = admin_login(c, made["admin"])
        admin_reset(c, AD)
        uid, U = premium_user("main")

        # --- regenerate ignores ai_provider: the insight_weekly setting decides, and the row names the answerer
        r = put("insight_weekly", "claude", "claude-sonnet-5-6")
        check(r.status_code == 200, "insights setup: PUT insight_weekly = claude", f"{r.status_code} {r.text[:200]}")
        before, rows0 = len(outbox_lines()), n_rows(uid)
        r = c.post("/api/insights/regenerate", headers=U, params={"ai_provider": "openai", "insight_type": "weekly"})
        row = newest(uid)
        check(r.status_code == 200 and row and row["ai_provider"] == "claude" and r.json().get("id") == row["_id"]
              and calls(before) == ["claude"] and n_rows(uid) == rows0 + 1,
              "insight_regenerate_uses_setting", f"{r.status_code} {r.text[:200]} {row and row['ai_provider']} {calls(before)}")
        claude_row = row

        # --- reads take the newest row across providers
        for p in ("gemini", "openai"):
            before = len(outbox_lines())
            r = c.get("/api/insights", headers=U, params={"ai_provider": p, "insight_type": "weekly"})
            check(r.status_code == 200 and claude_row and r.json().get("id") == claude_row["_id"] and calls(before) == [],
                  f"insight_get_ignores_provider: ai_provider={p}", f"{r.status_code} {r.text[:200]} {calls(before)}")
        r = c.get("/api/insights", headers=U, params={"ai_provider": "bard"})
        check(r.status_code == 422, "insights: an unknown ai_provider is still rejected (422)", r.status_code)

        # --- fallback: the stored provider is the one that answered
        stubenv.set_fake_ai(claude="billing")
        before = len(outbox_lines())
        r = c.post("/api/insights/regenerate", headers=U, params={"insight_type": "weekly"})
        row = newest(uid)
        check(r.status_code == 200 and row["ai_provider"] == "openai" and calls(before) == ["claude", "openai"],
              "insights: after a fallback the row names the answering provider", f"{r.status_code} {row['ai_provider']} {calls(before)}")
        admin_reset(c, AD)

        # --- translation on claude
        r = put("insight_translation", "claude", "claude-sonnet-5-6")
        check(r.status_code == 200, "insights setup: PUT insight_translation = claude", f"{r.status_code} {r.text[:200]}")
        before = len(outbox_lines())
        r = c.post("/api/insights/translate-myanmar", headers=U, params={"ai_provider": "openai", "insight_type": "weekly"})
        row = newest(uid)
        check(r.status_code == 200 and row.get("content_mm") and calls(before) == ["claude"],
              "translation_on_claude", f"{r.status_code} {r.text[:200]} {calls(before)} mm={bool(row.get('content_mm'))}")

        # --- translation cut off at the output limit: re-translated section by section
        long_id = "t9-long-" + uuid.uuid4().hex[:8]
        db.insights.insert_one({"_id": long_id, "user_id": uid, "ai_provider": "gemini", "insight_type": "weekly",
                                "content": LONG_INSIGHT, "content_mm": None, "is_placeholder": False,
                                "generated_at": datetime.now(UTC)})
        stubenv.set_fake_ai(claude="length_once")
        before = len(outbox_lines())
        r = c.post("/api/insights/translate-myanmar", headers=U, params={"insight_type": "weekly"})
        row = db.insights.find_one({"_id": long_id})
        n_calls = calls(before)
        check(r.status_code == 200 and row.get("content_mm") and len(n_calls) >= 3 and set(n_calls) == {"claude"},
              "translation_length_retry: the cut-off reply is retried in section chunks and content_mm is stored",
              f"{r.status_code} {r.text[:200]} calls={n_calls} mm={(row.get('content_mm') or '')[:60]!r}")
        check(row.get("content_mm") and row["content_mm"].count("Fake answer") == len(n_calls) - 1,
              "translation_length_retry: content_mm joins one translation per chunk (not the cut-off reply)",
              (row.get("content_mm") or "")[:200])
        stubenv.clear_fake_ai()

        # --- every provider fails: a stored placeholder is still shown (200), mirrors test_backend_r4
        uid2, U2 = premium_user("down")
        db.insights.insert_one({"_id": "t9-ph-" + uid2[:8], "user_id": uid2, "ai_provider": "gemini",
                                "insight_type": "weekly", "content": "## Welcome to Toe Pwar!", "is_placeholder": True,
                                "generated_at": datetime.now(UTC) - timedelta(days=1)})
        stubenv.set_fake_ai(openai="server", gemini="server", claude="server")
        r = c.get("/api/insights", headers=U2, params={"insight_type": "weekly", "ai_provider": "gemini"})
        check(r.status_code == 200 and "Welcome to Toe Pwar" in (r.json().get("content") or ""),
              "all_fail_returns_placeholder", f"{r.status_code} {r.text[:200]}")
        r = c.get("/api/insights", headers=U, params={"insight_type": "weekly"})
        check(r.status_code == 200 and r.json().get("id") == long_id, "all_fail: a stored real insight is shown (200)",
              f"{r.status_code} {r.text[:200]}")

        # --- nothing stored and every provider fails: always 503 (429 is only the person's own allowance), never a 500
        uid3, U3 = premium_user("none")
        for kinds, want, label in (({"openai": "server", "gemini": "server", "claude": "server"}, 503, "server"),
                                   ({"openai": "rate_limit", "gemini": "rate_limit", "claude": "rate_limit"}, 503, "rate limit"),
                                   ({"openai": "billing", "gemini": "rate_limit", "claude": "server"}, 503, "billing")):
            admin_reset(c, AD)
            stubenv.set_fake_ai(**kinds)
            r = c.get("/api/insights", headers=U3, params={"insight_type": "weekly"})
            check(r.status_code == want and r.json().get("detail") == "The AI service is temporarily unavailable, so we "
                  "couldn't get your insights. Please try again later.",
                  f"insights: every provider failing ({label}) with nothing stored -> {want}", f"{r.status_code} {r.text[:200]}")
            r = c.post("/api/insights/regenerate", headers=U3, params={"insight_type": "weekly"})
            check(r.status_code == want and "temporarily unavailable" in str(r.json().get("detail")),
                  f"insights: regenerate with every provider failing ({label}) -> {want}", f"{r.status_code} {r.text[:200]}")
            # U's stored insight has no Myanmar text yet: translating it needs an AI call
            db.insights.update_many({"user_id": uid}, {"$set": {"content_mm": None}})
            r = c.post("/api/insights/translate-myanmar", headers=U, params={"insight_type": "weekly"})
            check(r.status_code == want and "temporarily unavailable" in str(r.json().get("detail")),
                  f"insights: translate with every provider failing ({label}) -> {want}", f"{r.status_code} {r.text[:200]}")
        check(n_rows(uid3) == 0, "insights: nothing is stored when every provider failed", n_rows(uid3))
        admin_reset(c, AD)

        # --- a user without data gets a placeholder stored under the feature's current main provider
        uid4, U4 = premium_user("empty", with_tx=False)
        put("insight_monthly", "claude", "claude-sonnet-5-6")
        before = len(outbox_lines())
        r = c.get("/api/insights", headers=U4, params={"insight_type": "monthly", "ai_provider": "openai"})
        row = newest(uid4, "monthly")
        check(r.status_code == 200 and row and row["is_placeholder"] and row["ai_provider"] == "claude"
              and calls(before) == [], "insights: a placeholder is stored with the feature's main provider (no AI call)",
              f"{r.status_code} {row and (row['is_placeholder'], row['ai_provider'])} {calls(before)}")
        admin_reset(c, AD)

        # --- the manual weekly route generates once
        rows0 = n_rows(uid)
        before = len(outbox_lines())
        r = c.post("/api/insights/generate-weekly", headers=U)
        check(r.status_code == 200 and n_rows(uid) == rows0 + 1 and len(calls(before)) == 1,
              "insights: POST generate-weekly generates one insight (no loop over providers)",
              f"{r.status_code} {r.text[:200]} rows {rows0}->{n_rows(uid)} calls={calls(before)}")
        check(r.status_code == 200 and r.json().get("results") == {newest(uid)["ai_provider"]: "success"},
              "insights: generate-weekly results stay keyed by provider (the one that answered)", r.text[:200])
        stubenv.set_fake_ai(openai="rate_limit", gemini="rate_limit", claude="rate_limit")
        r = c.post("/api/insights/generate-weekly", headers=U)
        check(r.status_code == 200 and r.json().get("results") == {"gemini": "rate_limited"},
              "insights: generate-weekly, every provider rate limited -> {main provider: rate_limited}", r.text[:200])
        admin_reset(c, AD)

        await _insight_inprocess_checks(uid)
    finally:
        try:
            stubenv.clear_fake_ai()
            if AD:
                admin_reset(c, AD)
        finally:
            try:
                for u in uids:
                    await execute(delete(users).where(users.c.id == u))  # ai_usage rows are NOT removed (user_id is SET NULL); the rest cascades
            finally:
                db.admins.delete_many({"email": {"$in": list(made.values())}})
                c.close()


async def _insight_inprocess_checks(uid):
    """insights_service in-process: the jobs generate once per user in the background, prompts and token limits."""
    import insights_service as ins
    from ai_providers import health, runner, settings
    from ai_providers.types import FeatureSetting, Target
    from sql import books as books_db
    from sql.db import execute as sql_execute, fetch_all, fetch_value
    from sql.tables import insights as insights_t
    from sqlalchemy import delete, func, select
    from tz_utils import default_zone  # the user has no saved zone

    book = await books_db.ensure_personal_book(uid)  # the user's insights are their personal book's

    stubenv.patch_loaded_modules()
    saved = (settings._env, dict(settings._env_units), settings._panel)
    health.reset()
    stubenv.clear_fake_ai()
    orig_run = runner.run
    runs = []

    async def spy(feature, **kw):
        runs.append((feature, kw.get("background"), kw.get("user_id")))
        return await orig_run(feature, **kw)

    async def count(insight_type):
        return await fetch_value(select(func.count()).select_from(insights_t).where(
            insights_t.c.book_id == book, insights_t.c.insight_type == insight_type))

    def use(feature, provider, model):
        settings.set_panel_cache({feature: FeatureSetting(Target(provider, model), None, "panel")})

    try:
        settings.set_panel_cache({})
        settings.reload_env({})
        runner.run = spy
        for label, itype, feature in (("weekly", "weekly", "insight_weekly"), ("monthly", "monthly", "insight_monthly")):
            # The insights made above cover this period, and the job skips a book that already has its period's
            # insight (insights_service._has_period_insight): start this book's type afresh.
            await sql_execute(delete(insights_t).where(insights_t.c.book_id == book, insights_t.c.insight_type == itype))
            n0 = await count(itype)
            runs.clear()
            await stubenv.run_local_job(f"{itype}_insights", book)  # the scheduled job of the user's book
            n1 = await count(itype)
            check(n1 == n0 + 1, f"job_generates_once_per_user: the {label} job inserts exactly 1 row", (n0, n1))
            check(runs == [(feature, True, uid)], f"job_generates_once_per_user: the {label} job runs {feature} once in the background",
                  runs)
        runner.run = orig_run

        # prompts and token limits per answering provider (temperature 0.4, lowered from 0.7 by the AI audit: a report
        # of the user's figures needs consistency; never sent to Claude)
        for feature, gen, limits in (("insight_weekly", ins.generate_weekly_insight, {"openai": 2500, "gemini": 8192, "claude": 12000}),
                                     ("insight_monthly", ins.generate_monthly_insight, {"openai": 3000, "gemini": 8192, "claude": 12000})):
            for provider, model in (("openai", "gpt-4o-mini"), ("gemini", "gemini-2.5-flash"), ("claude", "claude-sonnet-5-6")):
                use(feature, provider, model)
                row = await gen(book, tz=default_zone())
                kw = stubenv.LAST_KWARGS[provider]
                if provider == "openai":
                    got = (kw.get("max_completion_tokens"), kw.get("temperature"), kw["messages"][0]["content"][:40])
                elif provider == "gemini":
                    got = (kw["config"].max_output_tokens, kw["config"].temperature, (kw["config"].system_instruction or "")[:40])
                else:
                    got = (kw.get("max_tokens"), kw.get("temperature", "absent"), (kw.get("system") or "")[:40])
                want_temp = "absent" if provider == "claude" else 0.4
                persona = "You are Ko Toe Pwar"  # F9: weekly too (was "Flow Finance AI", then "Toe Pwar AI")
                check(row and row["ai_provider"] == provider and got[0] == limits[provider] and got[1] == want_temp
                      and got[2].startswith(persona) and kw.get("model") == model,
                      f"insights prompt: {feature} on {provider} sends max tokens {limits[provider]}, temperature {want_temp}",
                      (row and row.get("ai_provider"), got, kw.get("model")))

        check("Flow Finance AI" not in open(ins.__file__, encoding="utf-8").read(),
              "insights persona: no 'Flow Finance AI' left in insights_service (F9)")
        import custom_insights_service as cis
        persona = "You are Ko Toe Pwar (ကိုတိုးပွား), the friendly money helper of the Toe Pwar app: "
        check(ins._build_weekly_system_prompt().startswith(persona) and ins._build_monthly_system_prompt().startswith(persona)
              and cis.custom_system_prompt().startswith(persona)
              and "Toe Pwar AI" not in open(ins.__file__, encoding="utf-8").read()
              and "Toe Pwar AI" not in open(cis.__file__, encoding="utf-8").read(),
              "insights persona: weekly, monthly and custom insights are written by Ko Toe Pwar",
              (ins._build_weekly_system_prompt()[:90], cis.custom_system_prompt()[:90]))
        from notification_service import translate as _nt
        keys = ("weekly_insights_msg", "monthly_insights_msg", "budget_auto_created_msg_ai")
        got = {(k, lang): _nt(k, lang, budget_name="Food") for k in keys for lang in ("en", "my")}
        check(all(("Ko Toe Pwar" if lang == "en" else "ကိုတိုးပွား") in v and "Toe Pwar AI" not in v
                  and "AI optimization" not in v and "AI " not in v for (k, lang), v in got.items()),
              "notifications: the insights-ready and AI auto-created budget messages name Ko Toe Pwar (EN / MY)", got)

        # translation: per-provider limits, temperature 0.3 as before, the default model is gemini-3.8-flash
        settings.set_panel_cache({})
        await ins.translate_insight_to_myanmar("## Hi\nYou spent $5.", user_id=uid, is_placeholder=False)
        cfg = stubenv.LAST_KWARGS["gemini"]["config"]
        check(stubenv.LAST_KWARGS["gemini"]["model"] == "gemini-3.8-flash" and cfg.max_output_tokens == 32768
              and cfg.temperature == 0.3, "translation: built-in gemini-3.8-flash, 32768 tokens, temperature 0.3",
              (stubenv.LAST_KWARGS["gemini"]["model"], cfg.max_output_tokens, cfg.temperature))
        use("insight_translation", "openai", "gpt-4o-mini")
        await ins.translate_insight_to_myanmar("## Hi\nYou spent $5.", user_id=uid, is_placeholder=False)
        kw = stubenv.LAST_KWARGS["openai"]
        check(kw.get("max_completion_tokens") == 8000 and kw.get("temperature") == 0.3, "translation: openai 8000 tokens, temperature 0.3",
              (kw.get("max_completion_tokens"), kw.get("temperature")))
        use("insight_translation", "claude", "claude-sonnet-5-6")
        await ins.translate_insight_to_myanmar("## Hi\nYou spent $5.", user_id=uid, is_placeholder=False)
        kw = stubenv.LAST_KWARGS["claude"]
        check(kw.get("max_tokens") == 32000 and "temperature" not in kw, "translation: claude 32000 tokens, no temperature",
              (kw.get("max_tokens"), kw.get("temperature")))
        check(not hasattr(ins, "TRANSLATION_GEMINI_MODEL"), "translation: the hard-coded TRANSLATION_GEMINI_MODEL is gone")

        # cut off once on claude: the chunked retry runs on claude too; usage is tracked once, tokens summed
        from sql.tables import ai_usage

        async def translation_usage():
            return await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid,
                                                          ai_usage.c.feature_type == "translation")
                                   .order_by(*USAGE_ORDER))

        async def new_usage(seen):
            return [r for r in await translation_usage() if r["id"] not in seen]

        health.reset()
        seen = {r["id"] for r in await translation_usage()}
        stubenv.set_fake_ai(claude="length_once")
        before = len(outbox_lines())
        mm = await ins.translate_insight_to_myanmar(LONG_INSIGHT, user_id=uid, is_placeholder=False)
        called = [x.get("provider") for x in _outbox_ai_calls(before)]
        new = await new_usage(seen)
        check(called == ["claude"] * 5 and mm.count("Fake answer") == 4,
              "translation: the cut-off retry runs on the same provider (one attempt + 4 chunks)", (called, mm[:80]))
        # (AI cost fix, review M6: one row per provider request, each priced on its own)
        check([(r["provider"], r["outcome"], r["input_tokens"], r["output_tokens"]) for r in new]
              == [("claude", "rejected", 10, 5)] + [("claude", "used", 10, 5)] * 4,
              "translation: one usage row per request: the cut-off attempt 'rejected', the 4 chunks 'used'",
              [(r["provider"], r["outcome"], r["input_tokens"], r["output_tokens"]) for r in new])

        # a chunk still cut off: the next provider translates the whole text (never mixing providers)
        seen = {r["id"] for r in await translation_usage()}
        stubenv.set_fake_ai(claude={"kind": "length_once", "times": 10})
        before = len(outbox_lines())
        try:
            mm = await ins.translate_insight_to_myanmar(LONG_INSIGHT, user_id=uid, is_placeholder=False)
            err = None
        except Exception as e:  # noqa: BLE001
            mm, err = "", e
        called = [x.get("provider") for x in _outbox_ai_calls(before)]
        check(err is None and called == ["claude", "claude", "openai"] and mm.count("Fake answer") == 1,
              "translation: a chunk still cut off moves to the backup, which answers the whole text alone",
              (called, repr(err), mm[:80]))
        rows = await new_usage(seen)
        # (AI cost fix: claude's two billed requests are two 'rejected' rows)
        check([(r["provider"], r["fallback_from"], r["outcome"], r["input_tokens"]) for r in rows]
              == [("claude", None, "rejected", 10), ("claude", None, "rejected", 10), ("openai", "claude", "used", 10)],
              "translation: claude's billed attempts are 'rejected' rows (one per request); the backup's usage row "
              "names fallback_from=claude", [(r["provider"], r["fallback_from"], r["outcome"], r["input_tokens"])
                                             for r in rows])

        # ... and with no backups it still fails as InsightAIError (nothing cached, as before)
        settings.set_panel_cache({"insight_translation": FeatureSetting(Target("claude", "claude-sonnet-5-6"), (), "panel")})
        health.reset()
        stubenv.set_fake_ai(claude={"kind": "length_once", "times": 10})
        try:
            await ins.translate_insight_to_myanmar(LONG_INSIGHT, user_id=uid, is_placeholder=False)
            err = None
        except Exception as e:  # noqa: BLE001
            err = e
        check(isinstance(err, ins.InsightAIError) and err.provider == "claude" and not ins.is_rate_limit_error(err)
              and not ins.is_billing_error(err),
              "translation: no backups and a chunk still cut off -> InsightAIError", repr(err))
        stubenv.clear_fake_ai()

        # AllProvidersFailed -> InsightAIError(rate_limited=all_rate_limited, provider=<main provider>)
        settings.set_panel_cache({"insight_weekly": FeatureSetting(Target("claude", "claude-sonnet-5-6"), (), "panel")})
        for kind, rate_limited, billing in (("rate_limit", True, False), ("server", False, False), ("billing", False, True)):
            health.reset()
            stubenv.set_fake_ai(claude=kind)
            try:
                await ins.generate_weekly_insight(book, tz=default_zone())
                err = None
            except Exception as e:  # noqa: BLE001
                err = e
            check(isinstance(err, ins.InsightAIError) and err.provider == "claude"
                  and ins.is_rate_limit_error(err) == rate_limited and ins.is_billing_error(err) == billing,
                  f"insights: every provider failing ({kind}) -> InsightAIError(rate_limited={rate_limited}, provider=claude)"
                  f"{', billing' if billing else ''}", (repr(err), getattr(err, "provider", None)))
        stubenv.clear_fake_ai()
        import ai_chatbot
        check(not hasattr(ai_chatbot.financial_chatbot, "gpt_model"), "insights: FinancialChatbot.gpt_model is gone (R1)")

        # F10: the manual weekly-insight route logs the failure text redacted
        import contextlib
        import io

        import main as backend_main
        from families.book import Book
        orig_weekly = ins.generate_weekly_insight

        async def weekly_fails(book_id, **_):  # on demand it is also given the book's zone (tz)
            raise RuntimeError("upstream refused key sk-proj-t9MANUALkey1234567 for this request")
        ins.generate_weekly_insight = weekly_fails
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                # the route reads the plan from the user (the route is Plus and Pro only)
                res = await backend_main.manually_generate_weekly_insights(
                    book=Book.personal({"_id": uid, "personal_book_id": book, "subscription_type": "plus",
                                        "subscription_expires_at": None}))
        finally:
            ins.generate_weekly_insight = orig_weekly
        printed = out.getvalue()
        check(res.get("results") and list(res["results"].values()) == ["error"] and "Manual weekly insight failed" in printed
              and "t9MANUAL" not in printed and "[redacted]" in printed,
              "manual_weekly_logs_redacted: the failure is printed with the key redacted", (res, printed[-300:]))
    finally:
        runner.run = orig_run
        stubenv.clear_fake_ai()
        health.reset()
        settings._env, settings._panel = saved[0], saved[2]
        settings._env_units.clear()
        settings._env_units.update(saved[1])


async def budget_checks():
    """Task 10: budget suggestions and auto-created budgets run on the provider runner."""
    import uuid
    from datetime import UTC, datetime, timedelta

    import httpx
    from sqlalchemy import delete, select

    from sql.db import execute, fetch_all
    from sql.tables import ai_usage, users

    c = httpx.Client(base_url="http://127.0.0.1:8765", timeout=120)
    db = __import__("pgcompat").get_db()
    made = make_admins(c, db, "t10", ("admin",))
    AD = {}
    uids = []

    def premium_user(label, n_tx=12):
        email, pw = f"t10-{label}-{uuid.uuid4().hex[:6]}@example.com", "T10BudgetPass123"
        c.post("/api/auth/register", json={"name": f"T10 {label}", "email": email, "password": pw})
        db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
        uid = db.users.find_one({"email": email})["_id"]
        set_plan_sql(uid, "plus", in_days(30))
        uids.append(uid)
        hdr = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": email, "password": pw}).json()["access_token"]}
        for i in range(n_tx):
            c.post("/api/transactions", headers=hdr, json={
                "type": "outflow", "main_category": "Food & Daily Living", "sub_category": "Groceries",
                "amount": 10 + i, "currency": "usd", "date": (datetime.now(UTC) - timedelta(days=i)).isoformat(),
                "description": f"t10 groceries {i}"})
        return uid, hdr

    def put(feature, provider, model, backups=None):
        return c.put(f"/api/admin/ai/settings/{feature}", headers=AD,
                     json={"main": {"provider": provider, "model": model}, "backups": backups})

    def calls(before):
        return [x.get("provider") for x in _outbox_ai_calls(before)]

    async def usage(uid, feature):
        return await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid, ai_usage.c.feature_type == feature)
                               .order_by(*USAGE_ORDER))

    suggest_body = {"period": "monthly", "start_date": datetime.now(UTC).isoformat(), "currency": "usd", "analysis_months": 3}

    try:
        AD = admin_login(c, made["admin"])
        admin_reset(c, AD)
        uid, U = premium_user("main")

        # --- budget_suggest_on_claude
        r = put("budget_suggestion", "claude", "claude-sonnet-5-6")
        check(r.status_code == 200, "budget setup: PUT budget_suggestion = claude", f"{r.status_code} {r.text[:200]}")
        before = len(outbox_lines())
        r = c.post("/api/budgets/ai-suggest", headers=U, json=suggest_body)
        body = r.json() if r.status_code == 200 else {}
        cats = body.get("category_budgets") or []
        rows = await usage(uid, "budget_suggestion")
        check(r.status_code == 200 and calls(before) == ["claude"] and cats and cats[0]["main_category"] == "Food & Daily Living"
              and cats[0]["allocated_amount"] == 450 and "Ko Toe Pwar can't answer" not in " ".join(body.get("warnings") or []),
              "budget_suggest_on_claude: 200, one claude call, the AI's categories are used",
              f"{r.status_code} {r.text[:300]} {calls(before)}")
        check(len(rows) == 1 and rows[0]["provider"] == "claude" and rows[0]["model_name"] == "claude-sonnet-5-6"
              and rows[0]["fallback_from"] is None, "budget_suggest_on_claude: exactly one usage row, provider claude",
              [(x["provider"], x["model_name"], x["fallback_from"]) for x in rows])
        admin_reset(c, AD)

        # --- a bad answer falls back to the next provider; the usage row names the provider that failed
        put("budget_suggestion", "claude", "claude-sonnet-5-6")
        stubenv.set_fake_ai(claude="bad_json")
        before = len(outbox_lines())
        n0 = len(await usage(uid, "budget_suggestion"))
        r = c.post("/api/budgets/ai-suggest", headers=U, json=suggest_body)
        rows = (await usage(uid, "budget_suggestion"))[n0:]
        cats = (r.json().get("category_budgets") if r.status_code == 200 else None) or []
        check(r.status_code == 200 and calls(before) == ["claude", "openai"] and cats and cats[0]["allocated_amount"] == 450,
              "budget_bad_json_falls_back: 200 from openai after claude's bad JSON", f"{r.status_code} {r.text[:200]} {calls(before)}")
        check([(x["provider"], x["fallback_from"], x["outcome"]) for x in rows]
              == [("claude", None, "rejected"), ("openai", "claude", "used")],
              "budget_bad_json_falls_back: claude's billed bad answer is 'rejected'; the used row has fallback_from claude",
              [(x["provider"], x["fallback_from"]) for x in rows])
        admin_reset(c, AD)

        # --- every provider fails: never a 500, no provider text; today's non-AI suggestions with a warning
        put("budget_suggestion", "claude", "claude-sonnet-5-6", backups=[])
        stubenv.set_fake_ai(claude="server")
        before = len(outbox_lines())
        n0 = len(await usage(uid, "budget_suggestion"))
        r = c.post("/api/budgets/ai-suggest", headers=U, json=suggest_body)
        body = r.json() if r.status_code == 200 else {}
        check(r.status_code in (200, 503) and "The service" not in r.text and calls(before) == ["claude"],
              "budget_all_fail_503: every provider failing is never a 500 and leaks no provider text",
              f"{r.status_code} {r.text[:200]} {calls(before)}")
        check(r.status_code == 200 and body.get("category_budgets")
              and "Ko Toe Pwar can't answer right now, so these suggestions use simple rules instead." in (body.get("warnings") or [])
              and len(await usage(uid, "budget_suggestion")) == n0,
              "budget_all_fail: the basic (non-AI) suggestions come back with a warning naming Ko Toe Pwar, no usage row",
              f"{r.status_code} {r.text[:300]}")
        admin_reset(c, AD)

        # --- F3: a request-level provider error is a 400 with a fixed message: no provider text, no fallback
        import transaction_routes as _tr
        for provider, model in (("claude", "claude-sonnet-5-6"), ("openai", "gpt-4o-mini")):
            put("budget_suggestion", provider, model)
            stubenv.set_fake_ai(**{provider: "bad_request"})
            before = len(outbox_lines())
            n0 = len(await usage(uid, "budget_suggestion"))
            r = c.post("/api/budgets/ai-suggest", headers=U, json=suggest_body)
            check(r.status_code == 400 and r.json().get("detail") == _tr._AI_BAD_REQUEST
                  and "invalid image" not in r.text and "Error code" not in r.text and calls(before) == [provider]
                  and len(await usage(uid, "budget_suggestion")) == n0,
                  f"budget_bad_request_400: {provider} bad_request -> fixed 400, no provider text, no fallback",
                  f"{r.status_code} {r.text[:300]} {calls(before)}")
            admin_reset(c, AD)
        put("budget_suggestion", "claude", "claude-sonnet-5-6")
        stubenv.set_fake_ai(claude="odd_error")
        r = c.post("/api/budgets/ai-suggest", headers=U, json=suggest_body)
        check(r.status_code == 400 and r.json().get("detail") == _tr._AI_BAD_REQUEST and "odd provider" not in r.text,
              "budget_bad_request_400: an exception without a status is the same fixed 400", f"{r.status_code} {r.text[:300]}")
        admin_reset(c, AD)

        # --- few entries: the AI makes a first guess, recorded like any answer; nothing at all: basic, no AI call
        uid2, U2 = premium_user("few", n_tx=3)
        before = len(outbox_lines())
        r = c.post("/api/budgets/ai-suggest", headers=U2, json=suggest_body)
        rows = await usage(uid2, "budget_suggestion")
        check(r.status_code == 200 and len(calls(before)) == 1 and r.json()["used_ai"] is True
              and [x["outcome"] for x in rows] == ["used"],
              "budget_suggest: 3 entries are enough to ask the AI, with one usage row",
              f"{r.status_code} {r.text[:200]} {calls(before)} {[x['outcome'] for x in rows]}")
        uid3, U3 = premium_user("none", n_tx=0)
        before = len(outbox_lines())
        r = c.post("/api/budgets/ai-suggest", headers=U3, json=suggest_body)
        check(r.status_code == 200 and calls(before) == [] and r.json()["used_ai"] is False,
              "budget_suggest: nothing at all to go on uses basic suggestions, no AI call",
              f"{r.status_code} {r.text[:200]} {calls(before)}")

        await _budget_inprocess_checks(uid)
    finally:
        try:
            stubenv.clear_fake_ai()
            if AD:
                admin_reset(c, AD)
        finally:
            try:
                for u in uids:
                    await execute(delete(users).where(users.c.id == u))  # ai_usage rows are NOT removed (user_id is SET NULL); the rest cascades
            finally:
                db.admins.delete_many({"email": {"$in": list(made.values())}})
                c.close()


async def _budget_inprocess_checks(uid):
    """budget_service in-process: schema and limits per provider, the parser, the auto-create fallback, the route's 503."""
    from datetime import UTC, datetime, timedelta

    from fastapi import HTTPException
    from sqlalchemy import select

    import budget_routes
    from families.book import Book
    import budget_service as bs
    from ai_providers import health, settings
    from ai_providers.errors import AllProvidersFailed, UnusableAnswer
    from ai_providers.types import Completion, FeatureSetting, Target
    from budget_models import AIBudgetRequest
    from sql import books as books_db
    from sql.db import fetch_all
    from sql.tables import ai_usage

    stubenv.patch_loaded_modules()
    saved = (settings._env, dict(settings._env_units), settings._panel)
    health.reset()
    stubenv.clear_fake_ai()
    now = datetime.now(UTC)
    book = await books_db.ensure_personal_book(uid)  # the budgets are the user's personal book's; the AI cost the user's
    # the route now reserves a budget_suggestion use: this is the test's Plus user (5 a month), as in the HTTP checks
    plus_user = {"_id": uid, "personal_book_id": book, "subscription_type": "plus"}
    from sql.categories import load_index
    index = await load_index()
    food = index.by_key("outflow:food_daily_living")  # budget lines are stored by category id
    parent = {"start_date": now - timedelta(days=30), "end_date": now + timedelta(days=1), "currency": "usd",
              "category_budgets": [{"category_id": food.id, "main_category_id": food.id,
                                    "main_category": "Food & Daily Living", "allocated_amount": 100.0,
                                    "spent_amount": 60.0, "percentage_used": 60.0, "is_exceeded": False}],
              "total_budget": 100.0, "total_spent": 60.0, "percentage_used": 60.0}

    def use(feature, provider, model, backups=()):
        settings.set_panel_cache({feature: FeatureSetting(Target(provider, model), backups, "panel")})

    async def auto(feature="budget_auto_create"):
        return await bs._generate_ai_category_budgets(book, bs.BudgetPeriod.MONTHLY, now, now + timedelta(days=30), parent)

    async def usage(feature):
        return await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid, ai_usage.c.feature_type == feature)
                               .order_by(*USAGE_ORDER))

    try:
        settings.set_panel_cache({})
        settings.reload_env({})

        # --- the request each provider gets: temperature 0.3 (never to Claude), a json schema, explicit limits
        schema = bs._BUDGET_JSON_SCHEMA
        item = schema["properties"]["categories"]["items"]
        check(schema.get("additionalProperties") is False and item.get("additionalProperties") is False
              and set(schema["required"]) == {"categories", "reasoning"}
              and set(item["required"]) == {"main_category", "allocated_amount"},
              "budget schema: explicit required lists and additionalProperties false (only what the model decides: "
              "no spend, percentage or exceeded flag to make up)", schema)
        for feature in ("budget_suggestion", "budget_auto_create"):
            for provider, model in (("openai", "gpt-4o-mini"), ("gemini", "gemini-2.5-flash"), ("claude", "claude-sonnet-5-6")):
                use(feature, provider, model)
                if feature == "budget_auto_create":
                    out = await auto()
                else:
                    out = (await bs.BudgetAnalyzer(book, ai_user_id=uid).generate_ai_suggestions(
                        bs.BudgetPeriod.MONTHLY, now, None, 3, None, None, "usd")).category_budgets
                kw = stubenv.LAST_KWARGS[provider]
                if provider == "openai":
                    got = (kw.get("max_completion_tokens"), kw.get("temperature"), (kw.get("response_format") or {}).get("type"))
                elif provider == "gemini":
                    got = (kw["config"].max_output_tokens, kw["config"].temperature, kw["config"].response_mime_type)
                else:
                    fmt = (kw.get("output_config") or {}).get("format") or {}
                    got = (kw.get("max_tokens"), kw.get("temperature", "absent"), fmt.get("type"))
                want = {"openai": (4096, 0.3, "json_schema"), "gemini": (8192, 0.3, "application/json"),
                        "claude": (8000, "absent", "json_schema")}[provider]
                # The fake AI answers 450: a suggestion shows it as is; an auto-created line is held to 2x what the
                # parent's line had (100): 200.
                answer = 450 if feature == "budget_suggestion" else 200
                check(got == want and kw.get("model", model) == model and out and out[0].allocated_amount == answer,
                      f"budget request: {feature} on {provider} sends {want}", (got, out[:1]))

        # --- the parser: today's field checks, anything unusable moves on to the next provider
        parse = bs._parse_budget_answer(index)

        def refuses(text):
            try:
                parse(Completion(text, 1, 1, "stop"))
                return False
            except UnusableAnswer:
                return True

        good = '{"categories": [{"main_category": "food & daily living", "allocated_amount": 5, "spent_amount": 0, ' \
               '"percentage_used": 0, "is_exceeded": false}, {"main_category": "Nope", "allocated_amount": 1}], "reasoning": "r"}'
        res = parse(Completion(good, 1, 1, "stop"))
        check([x.main_category for x in res["categories"]] == ["Food & Daily Living"] and res["reasoning"].startswith("r")
              and "excluded" in res["reasoning"], "budget parse: keeps valid categories (case-insensitive), drops unknown ones", res)
        check(all(refuses(t) for t in ("not json", "[]", '{"reasoning": "x"}', '{"categories": "x"}', '{"categories": []}',
                                       '{"categories": [{"main_category": "Nope", "allocated_amount": 1}]}')),
              "budget parse: bad JSON, wrong shape or no valid category is unusable")

        # --- AllProvidersFailed / unusable answers: the non-AI fallbacks, as before
        want_adjusted = [x.allocated_amount for x in bs._generate_adjusted_budgets(parent, 31)]
        # (AI cost fix: a billed bad-JSON answer is recorded as one 'rejected' row; a 5xx attempt was not billed)
        for label, fakes, want_rows in (("every provider fails", {"claude": "server"}, []),
                                        ("bad json", {"claude": "bad_json"}, [("claude", "rejected")])):
            health.reset()
            use("budget_auto_create", "claude", "claude-sonnet-5-6")
            n0 = len(await usage("budget_auto_create"))
            stubenv.set_fake_ai(**fakes)
            out = await auto()
            rows = (await usage("budget_auto_create"))[n0:]
            check([x.allocated_amount for x in out] == want_adjusted and want_adjusted == [90.0]
                  and [(x["provider"], x["outcome"]) for x in rows] == want_rows,
                  f"budget auto-create: {label} -> the adjusted (non-AI) budgets, usage rows {want_rows}",
                  ([x.allocated_amount for x in out], [(x["provider"], x["outcome"]) for x in rows]))
        stubenv.clear_fake_ai()
        health.reset()

        use("budget_suggestion", "claude", "claude-sonnet-5-6")
        stubenv.set_fake_ai(claude="server")
        s = await bs.BudgetAnalyzer(book, ai_user_id=uid).generate_ai_suggestions(bs.BudgetPeriod.MONTHLY, now, None, 3, None, None, "usd")
        check(s.category_budgets and s.category_budgets[0].allocated_amount != 450
              and "Ko Toe Pwar can't answer right now, so these suggestions use simple rules instead." in s.warnings,
              "budget suggest: every provider failing -> basic suggestions plus a warning naming Ko Toe Pwar",
              ([x.allocated_amount for x in s.category_budgets], s.warnings))
        s = await bs.BudgetAnalyzer(book, "my", ai_user_id=uid).generate_ai_suggestions(bs.BudgetPeriod.MONTHLY, now, None, 3, None, None, "usd")
        check("ကိုတိုးပွား ယခု မဖြေနိုင်သေးသဖြင့် ဤအကြံပြုချက်များကို ရိုးရှင်းသော စည်းမျဉ်းများဖြင့် တွက်ထားပါသည်။" in s.warnings,
              "budget suggest: a Myanmar user gets that warning in Myanmar", s.warnings)
        stubenv.clear_fake_ai()

        # --- F3: any other exception escaping the runner is logged redacted at error level and becomes a fixed 400
        import logging
        orig_run = bs._runner.run

        async def rejects(*a, **k):
            raise RuntimeError("Error code: 413 - request_too_large for key sk-proj-t10BUDGETkey1234567")
        bs._runner.run = rejects
        use("budget_suggestion", "claude", "claude-sonnet-5-6")
        try:
            with LogCapture("budget_service") as cap:
                req = AIBudgetRequest(period="monthly", start_date=now, currency="usd", analysis_months=3)
                try:
                    await budget_routes.get_ai_budget_suggestions(req, book=Book.personal(plus_user))
                    err = None
                except HTTPException as e:
                    err = e
        finally:
            bs._runner.run = orig_run
        errs = [r.getMessage() for r in cap.at(logging.ERROR)]
        check(err is not None and err.status_code == 400
              and err.detail == "The AI service could not process this request. Please check it and try again."
              and "413" not in str(err.detail),
              "budget_rejected_400: the route answers the fixed 400", err and (err.status_code, err.detail))
        check(len(errs) == 1 and "[redacted]" in errs[0] and not any("t10BUDGET" in r.getMessage() for r in cap.records),
              "budget_rejected_400: one redacted error-level log line", [(r.levelname, r.getMessage()) for r in cap.records])

        # --- the route: AllProvidersFailed that reaches it is a 503 with a fixed message, never a 500 with provider text
        orig = bs.BudgetAnalyzer.generate_ai_suggestions

        async def boom(self, *a, **k):
            raise AllProvidersFailed([])
        bs.BudgetAnalyzer.generate_ai_suggestions = boom
        try:
            req = AIBudgetRequest(period="monthly", start_date=now, currency="usd", analysis_months=3)
            for lang, want in (("en", "Ko Toe Pwar can't suggest a budget right now. Please try again in a moment."),
                               ("my", "ကိုတိုးပွား ယခု ဘတ်ဂျက် အကြံပြု၍ မရသေးပါ။ ခဏအကြာတွင် ထပ်ကြိုးစားပါ။")):
                try:
                    await budget_routes.get_ai_budget_suggestions(req, book=Book.personal({**plus_user, "language": lang}))
                    err = None
                except HTTPException as e:
                    err = e
                check(err is not None and err.status_code == 503 and err.detail == want,
                      f"route: AllProvidersFailed -> 503 naming Ko Toe Pwar, in the user's language ({lang})",
                      (err and (err.status_code, err.detail)))
        finally:
            bs.BudgetAnalyzer.generate_ai_suggestions = orig
        check(not hasattr(bs, "AsyncOpenAI") and "gpt-4o-mini" not in open(bs.__file__, encoding="utf-8").read()
              and "track_ai_usage" not in open(bs.__file__, encoding="utf-8").read(),
              "budget_service: no direct OpenAI call, hard-coded model or own usage tracking is left")
    finally:
        stubenv.clear_fake_ai()
        health.reset()
        settings._env, settings._panel = saved[0], saved[2]
        settings._env_units.clear()
        settings._env_units.update(saved[1])


async def transaction_checks():
    """Task 11: transaction text, receipt image and voice run on the provider runner."""
    import io
    import uuid
    from datetime import UTC, datetime, timedelta

    import httpx
    from PIL import Image
    from sqlalchemy import delete, select

    from sql.db import execute, fetch_all
    from sql.tables import ai_usage, users

    c = httpx.Client(base_url="http://127.0.0.1:8765", timeout=120)
    db = __import__("pgcompat").get_db()
    made = make_admins(c, db, "t11", ("admin",))
    AD = {}
    uids = []

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 30, 30)).save(buf, "PNG")
    PNG = buf.getvalue()

    def premium_user(label):
        email, pw = f"t11-{label}-{uuid.uuid4().hex[:6]}@example.com", "T11TxPass123"
        c.post("/api/auth/register", json={"name": f"T11 {label}", "email": email, "password": pw})
        db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
        uid = db.users.find_one({"email": email})["_id"]
        set_plan_sql(uid, "plus", in_days(30))
        uids.append(uid)
        hdr = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": email, "password": pw}).json()["access_token"]}
        return uid, hdr

    def put(feature, provider, model, backups=None):
        return c.put(f"/api/admin/ai/settings/{feature}", headers=AD,
                     json={"main": {"provider": provider, "model": model}, "backups": backups})

    def calls(before):
        return [x.get("provider") for x in _outbox_ai_calls(before)]

    async def usage(uid, feature):
        return await fetch_all(select(ai_usage).where(ai_usage.c.user_id == uid, ai_usage.c.feature_type == feature)
                               .order_by(*USAGE_ORDER))

    def image_post(H):
        return c.post("/api/transactions/extract-from-image", headers=H, files={"image": ("r.png", PNG, "image/png")})

    def audio_post(H, **data):
        return c.post("/api/transactions/transcribe-audio", headers=H,
                      files={"audio": ("voice.m4a", b"\x00\x01\x02\x03", "audio/mp4")}, data=data)

    try:
        AD = admin_login(c, made["admin"])
        admin_reset(c, AD)
        uid, U = premium_user("main")

        # --- text_extract_on_gemini
        r = put("transaction_text", "gemini", "gemini-2.5-flash")
        check(r.status_code == 200, "tx setup: PUT transaction_text = gemini", f"{r.status_code} {r.text[:200]}")
        before = len(outbox_lines())
        r = c.post("/api/transactions/extract-from-text", headers=U, json={"text": "coffee 2.5 dollars"})
        body = r.json() if r.status_code == 200 else {}
        rows = await usage(uid, "transaction_text_extraction")
        check(r.status_code == 200 and calls(before) == ["gemini"] and body.get("amount") == 2.5
              and body.get("type") == "outflow" and body.get("description") == "coffee",
              "text_extract_on_gemini: 200 with the canned transaction, one gemini call", f"{r.status_code} {r.text[:300]} {calls(before)}")
        check(len(rows) == 1 and rows[0]["provider"] == "gemini" and rows[0]["model_name"] == "gemini-2.5-flash"
              and rows[0]["fallback_from"] is None, "text_extract_on_gemini: exactly one usage row, provider gemini",
              [(x["provider"], x["model_name"], x["fallback_from"]) for x in rows])

        # --- the multi-transaction route on the same provider keeps its post-processing (zero amount dropped)
        before = len(outbox_lines())
        r = c.post("/api/transactions/extract-multiple-from-text", headers=U, json={"text": "lunch 4.5, grab 3, something"})
        body = r.json() if r.status_code == 200 else {}
        check(r.status_code == 200 and calls(before) == ["gemini"] and len(body.get("transactions") or []) == 2
              and "omitted" in (body.get("analysis") or ""),
              "multi_extract_on_gemini: 200, the zero-amount item is dropped as before", f"{r.status_code} {r.text[:300]}")
        admin_reset(c, AD)

        # --- a bad answer falls back; the usage row names the provider that failed
        put("transaction_text", "claude", "claude-sonnet-5-6")
        stubenv.set_fake_ai(claude="bad_json")
        before = len(outbox_lines())
        n0 = len(await usage(uid, "transaction_text_extraction"))
        r = c.post("/api/transactions/extract-from-text", headers=U, json={"text": "coffee 2.5 dollars"})
        rows = (await usage(uid, "transaction_text_extraction"))[n0:]
        check(r.status_code == 200 and calls(before) == ["claude", "openai"] and r.json().get("amount") == 2.5,
              "text_bad_json_falls_back: 200 from openai after claude's bad JSON", f"{r.status_code} {r.text[:200]} {calls(before)}")
        check([(x["provider"], x["fallback_from"], x["outcome"]) for x in rows]
              == [("claude", None, "rejected"), ("openai", "claude", "used")],
              "text_bad_json_falls_back: claude's billed bad answer is 'rejected'; the used row has fallback_from claude",
              [(x["provider"], x["fallback_from"], x["outcome"]) for x in rows])
        admin_reset(c, AD)

        # --- F1: a model-level 400 (a model typed under "Other..." that the endpoint can't use) falls back to the
        # backup and shows on the status card: the model cools and the provider's last error is set
        r = put("transaction_text", "openai", "gpt-5-mini", backups=[{"provider": "gemini", "model": "gemini-2.5-flash"}])
        check(r.status_code == 200, "tx setup: PUT transaction_text = openai gpt-5-mini, backup gemini", f"{r.status_code} {r.text[:200]}")
        for kind in ("invalid_model", "unsupported_param", "unsupported_value"):
            stubenv.clear_fake_ai()
            # a successful Test of the pair clears its cool-off from the previous round
            admin_reset_status = c.post("/api/admin/ai/test/openai", headers=AD, json={"model": "gpt-5-mini"})
            stubenv.set_fake_ai(**{"openai@gpt-5-mini": kind})
            before = len(outbox_lines())
            r = c.post("/api/transactions/extract-from-text", headers=U, json={"text": "coffee 2.5 dollars"})
            st = {p["id"]: p for p in c.get("/api/admin/ai/status", headers=AD).json()["providers"]}["openai"]
            check(r.status_code == 200 and r.json().get("amount") == 2.5 and calls(before) == ["openai", "gemini"]
                  and admin_reset_status.status_code == 200,
                  f"tx_model_level_400_falls_back: {kind} on openai gpt-5-mini -> 200 from gemini",
                  f"{r.status_code} {r.text[:200]} {calls(before)}")
            check(st["state"] == "failing" and [m["model"] for m in st["cooling_models"]] == ["gpt-5-mini"]
                  and st["cooling_until"] is None and st["last_error"],
                  f"tx_model_level_400_falls_back: {kind} shows on the status card (gpt-5-mini cooling, last error)", st)
        stubenv.clear_fake_ai()
        c.post("/api/admin/ai/test/openai", headers=AD, json={"model": "gpt-5-mini"})  # un-cool the pair for later checks
        admin_reset(c, AD)

        # --- image_extract_on_claude
        put("transaction_image", "claude", "claude-sonnet-5-6")
        before = len(outbox_lines())
        r = image_post(U)
        body = r.json() if r.status_code == 200 else {}
        ai = _outbox_ai_calls(before)
        rows = await usage(uid, "transaction_image_extraction")
        check(r.status_code == 200 and [x.get("provider") for x in ai] == ["claude"] and ai and ai[0].get("has_image") is True
              and body.get("amount") == 2.5,
              "image_extract_on_claude: 200, the claude call carries an image block", f"{r.status_code} {r.text[:300]} {ai}")
        check(len(rows) == 1 and rows[0]["provider"] == "claude" and rows[0]["model_name"] == "claude-sonnet-5-6",
              "image_extract_on_claude: one usage row, provider claude", [(x["provider"], x["model_name"]) for x in rows])
        admin_reset(c, AD)

        # --- image_bad_request_no_fallback: a request-level error is a 400 with a fixed message and no other provider is tried
        put("transaction_image", "claude", "claude-sonnet-5-6")
        stubenv.set_fake_ai(claude="bad_request")
        before = len(outbox_lines())
        n0 = len(await usage(uid, "transaction_image_extraction"))
        r = image_post(U)
        import transaction_routes as _tr
        check(r.status_code == 400 and r.json().get("detail") == _tr._AI_BAD_REQUEST and calls(before) == ["claude"]
              and len(await usage(uid, "transaction_image_extraction")) == n0,
              "image_bad_request_no_fallback: 400 with the fixed message, no openai call, no usage row",
              f"{r.status_code} {r.text[:200]} {calls(before)}")
        admin_reset(c, AD)

        # --- a request-level error with no numeric status at all: still the fixed 400, never provider text (R17)
        for feature, post in (("transaction_text", lambda: c.post("/api/transactions/extract-from-text", headers=U, json={"text": "x 1"})),
                              ("transaction_text", lambda: c.post("/api/transactions/extract-multiple-from-text", headers=U, json={"text": "x 1"})),
                              ("transaction_image", lambda: image_post(U)),
                              ("transaction_audio", lambda: audio_post(U))):
            main = "openai" if feature == "transaction_audio" else "claude"
            put(feature, main, "whisper-1" if main == "openai" else "claude-sonnet-5-6")
            stubenv.set_fake_ai(**{main: "odd_error"})
            before = len(outbox_lines())
            r = post()
            check(r.status_code == 400 and r.json().get("detail") == _tr._AI_BAD_REQUEST and "odd provider" not in r.text
                  and calls(before) == [main], f"tx_odd_error_400: {feature} -> fixed 400, no provider text, no fallback",
                  f"{r.status_code} {r.text[:200]} {calls(before)}")
            admin_reset(c, AD)

        # --- silent audio: ONE provider call, a 200 with an empty transcription, usage still tracked (R16)
        stubenv.set_fake_ai(openai="empty")
        before = len(outbox_lines())
        n0 = len(await usage(uid, "transaction_audio_transcription"))
        r = audio_post(U)
        check(r.status_code == 200 and r.json() == {"transcription": ""} and calls(before) == ["openai"]
              and len(await usage(uid, "transaction_audio_transcription")) == n0 + 1,
              "audio_silence: 200 with an empty transcription after exactly one provider call", f"{r.status_code} {r.text[:200]} {calls(before)}")
        admin_reset(c, AD)

        # --- every provider failing: 503 with the fixed message, never provider text, no usage row
        for feature, post in (("transaction_text", lambda: c.post("/api/transactions/extract-from-text", headers=U, json={"text": "x 1"})),
                              ("transaction_image", lambda: image_post(U)),
                              ("transaction_audio", lambda: audio_post(U))):
            main = ("openai", "whisper-1") if feature == "transaction_audio" else ("claude", "claude-sonnet-5-6")
            put(feature, main[0], main[1], backups=[])
            stubenv.set_fake_ai(**{main[0]: "server"})
            before = len(outbox_lines())
            r = post()
            check(r.status_code == 503 and r.json().get("detail") == "AI is temporarily unavailable"
                  and "The service" not in r.text and calls(before) == [main[0]],
                  f"tx_all_fail_503: {feature} -> 503 'AI is temporarily unavailable'", f"{r.status_code} {r.text[:200]} {calls(before)}")
            admin_reset(c, AD)

        # --- audio_falls_back_to_gemini
        put("transaction_audio", "openai", "whisper-1")
        stubenv.set_fake_ai(openai="billing")
        before = len(outbox_lines())
        n0 = len(await usage(uid, "transaction_audio_transcription"))
        r = audio_post(U, language="my")
        rows = (await usage(uid, "transaction_audio_transcription"))[n0:]
        check(r.status_code == 200 and without_token(r.json()) == {"transcription": "fake transcript"}
              and r.json().get("voice_token") and calls(before) == ["openai", "gemini"],
              "audio_falls_back_to_gemini: 200 transcript from gemini", f"{r.status_code} {r.text[:200]} {calls(before)}")
        check(len(rows) == 1 and rows[0]["provider"] == "gemini" and rows[0]["fallback_from"] == "openai"
              and rows[0]["model_name"] == "gemini-3.5-flash-lite",
              "audio_falls_back_to_gemini: one usage row from gemini with fallback_from openai",
              [(x["provider"], x["fallback_from"], x["model_name"]) for x in rows])
        admin_reset(c, AD)

        # --- audio on the built-in default (whisper-1), language handling as before
        before = len(outbox_lines())
        n0 = len(await usage(uid, "transaction_audio_transcription"))
        r = audio_post(U, language="en")
        rows = (await usage(uid, "transaction_audio_transcription"))[n0:]
        check(r.status_code == 200 and calls(before) == ["openai"] and len(rows) == 1 and rows[0]["model_name"] == "whisper-1",
              "audio default: whisper-1 on openai, one usage row", f"{r.status_code} {r.text[:200]} {[x['model_name'] for x in rows]}")
        r = audio_post(U, language="fr")
        check(r.status_code == 400 and "Unsupported language" in r.text, "audio: an unsupported language is still a 400", f"{r.status_code} {r.text[:150]}")
        r = put("transaction_audio", "claude", "claude-sonnet-5-6")
        check(r.status_code == 422, "audio: claude cannot be chosen for transaction_audio", f"{r.status_code} {r.text[:150]}")

        await _transaction_inprocess_checks(uid)
    finally:
        try:
            stubenv.clear_fake_ai()
            if AD:
                admin_reset(c, AD)
        finally:
            try:
                for u in uids:
                    await execute(delete(users).where(users.c.id == u))  # ai_usage rows are NOT removed (user_id is SET NULL); the rest cascades
                from sql.tables import ai_provider_status
                await execute(ai_provider_status.delete())
            finally:
                db.admins.delete_many({"email": {"$in": list(made.values())}})
                c.close()


async def _transaction_inprocess_checks(uid):
    """transaction_routes in-process: schemas, the request each provider gets, and the parser's leniency."""
    import io

    from fastapi import UploadFile
    from PIL import Image

    import transaction_routes as tr
    from ai_providers import health, settings
    from ai_providers.errors import AllProvidersFailed, UnusableAnswer
    from ai_providers.types import Completion, FeatureSetting, Target
    from models import TextExtractionRequest
    from tz_utils import default_zone, local_today

    stubenv.patch_loaded_modules()
    saved = (settings._env, dict(settings._env_units), settings._panel)
    health.reset()
    stubenv.clear_fake_ai()
    # the routes now reserve entry uses: this is the test's Plus user (150 a month), as in the HTTP checks above
    user = {"_id": uid, "default_currency": "usd", "subscription_type": "plus"}
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 120, 200)).save(buf, "PNG")
    png = buf.getvalue()

    def use(feature, provider, model, backups=()):
        settings.set_panel_cache({feature: FeatureSetting(Target(provider, model), backups, "panel")})

    def kw_of(provider):
        kw = stubenv.LAST_KWARGS[provider]
        if provider == "openai":
            return (kw.get("max_completion_tokens"), kw.get("temperature"), (kw.get("response_format") or {}).get("type"))
        if provider == "gemini":
            return (kw["config"].max_output_tokens, kw["config"].temperature, kw["config"].response_mime_type)
        fmt = (kw.get("output_config") or {}).get("format") or {}
        return (kw.get("max_tokens"), kw.get("temperature", "absent"), fmt.get("type"))

    try:
        settings.set_panel_cache({})
        settings.reload_env({})

        # --- explicit closed schemas
        item = tr._TX_ITEM_SCHEMA
        multi = tr._MULTI_JSON_SCHEMA
        fields = {"kind", "type", "main_category", "sub_category", "date", "description", "amount", "currency", "account",
                  "to_account", "confidence", "reasoning"}
        check(item.get("additionalProperties") is False and set(item["required"]) == fields and set(item["properties"]) == fields
              and multi.get("additionalProperties") is False and multi["properties"]["transactions"]["items"] is not None
              and multi["properties"]["transactions"]["items"].get("additionalProperties") is False
              and set(multi["required"]) == {"transactions", "total_count", "overall_confidence", "analysis"},
              "tx schemas: explicit required lists and additionalProperties false", (item, multi))

        # --- the request each provider gets: today's temperature 0.3 (never to Claude), a json schema, explicit limits
        want = {
            "transaction_text": {"openai": (4000, 0.3, "json_schema"), "gemini": (8192, 0.3, "application/json"),
                                 "claude": (8000, "absent", "json_schema")},
            "transaction_text_multi": {"openai": (8000, 0.3, "json_schema"), "gemini": (8192, 0.3, "application/json"),
                                       "claude": (8000, "absent", "json_schema")},
            "transaction_image": {"openai": (1000, 0.3, "json_schema"), "gemini": (8192, 0.3, "application/json"),
                                  "claude": (8000, "absent", "json_schema")},
        }
        from families.book import Book
        # The routes default an entry with no currency to the book's; here the person's own book.
        pbook = Book(id="tx-request-book", kind="personal", person=user, family=None, member=None, read_only=False)
        for provider, model in (("openai", "gpt-4o-mini"), ("gemini", "gemini-2.5-flash"), ("claude", "claude-sonnet-5-6")):
            use("transaction_text", provider, model)
            out = await tr.extract_transaction_from_text(TextExtractionRequest(text="coffee 2.5"), current_user=user, book=pbook)
            check(kw_of(provider) == want["transaction_text"][provider] and out.amount == 2.5,
                  f"tx request: text on {provider} sends {want['transaction_text'][provider]}", (kw_of(provider), out.amount))
            out = await tr.extract_multiple_transactions_from_text(TextExtractionRequest(text="a 1, b 2"), current_user=user, book=pbook)
            check(kw_of(provider) == want["transaction_text_multi"][provider] and len(out.transactions) == 2,
                  f"tx request: multi text on {provider} sends {want['transaction_text_multi'][provider]}", (kw_of(provider), len(out.transactions)))
            use("transaction_image", provider, "gpt-4o" if provider == "openai" else model)
            up = UploadFile(file=io.BytesIO(png), filename="r.png")
            out = await tr.extract_transaction_from_image(image=up, current_user=user, book=pbook)
            check(kw_of(provider) == want["transaction_image"][provider] and out.amount == 2.5,
                  f"tx request: image on {provider} sends {want['transaction_image'][provider]}", (kw_of(provider), out.amount))
            out = await tr.extract_multiple_transactions_from_image(image=UploadFile(file=io.BytesIO(png), filename="r.png"),
                                                                    current_user=user, book=pbook)
            check(kw_of(provider) == want["transaction_text_multi"][provider] and [x.amount for x in out.transactions] == [4.5, 3, 0]
                  and out.total_count == 3 and out.transactions[2].confidence == 0,
                  f"tx request: an image of several on {provider} has room for all; one without an amount stays, unsure",
                  (kw_of(provider), out))

        # --- the request sends the receipt as one JPEG image whichever provider answers
        import base64
        use("transaction_image", "openai", "gpt-4o")
        await tr.extract_transaction_from_image(image=UploadFile(file=io.BytesIO(png), filename="r.png"), current_user=user,
                                        book=pbook)
        url = stubenv.LAST_KWARGS["openai"]["messages"][1]["content"][1]["image_url"]["url"]
        raw = base64.b64decode(url.split("base64,", 1)[1]) if url.startswith("data:image/jpeg;base64,") else b""
        check(raw[:2] == b"\xff\xd8", "tx image: openai gets the resized JPEG as image/jpeg", url[:40])

        # --- voice: language and filename reach the provider as before
        use("transaction_audio", "openai", "whisper-1")
        for lang, want_lang in (("my", "my"), ("mm", "my"), ("en", "en"), (None, None)):
            up = UploadFile(file=io.BytesIO(b"\x00\x01"), filename="note.m4a")
            res = await tr.transcribe_audio(audio=up, language=lang, current_user=user)
            kw = stubenv.LAST_KWARGS["openai"]
            check(without_token(res) == {"transcription": "fake transcript"} and res.get("voice_token")
                  and kw.get("language") == want_lang and kw["model"] == "whisper-1"
                  and kw["file"][0].endswith(".m4a"), f"tx audio: language {lang!r} reaches whisper as {want_lang!r}", kw)
        up = UploadFile(file=io.BytesIO(b"\x00\x01"), filename="noext")
        await tr.transcribe_audio(audio=up, language=None, current_user=user)
        check(stubenv.LAST_KWARGS["openai"]["file"][0].endswith(".wav"), "tx audio: a file name without extension is sent as .wav",
              stubenv.LAST_KWARGS["openai"]["file"][0])

        # --- silence transcribes to "": still a normal 200 with an empty transcription (as before the runner)
        stubenv.set_fake_ai(openai="empty", gemini="empty")
        use("transaction_audio", "openai", "whisper-1", backups=(Target("gemini", "gemini-2.5-flash"),))
        before = len(outbox_lines())
        res = await tr.transcribe_audio(audio=UploadFile(file=io.BytesIO(b"\x00\x01"), filename="s.wav"), language=None, current_user=user)
        n_calls = [x.get("provider") for x in _outbox_ai_calls(before)]
        check(res == {"transcription": ""} and n_calls == ["openai"],
              "tx audio: silence is a 200 with an empty transcription after exactly one provider call", (res, n_calls))
        key = os.environ.pop("GOOGLE_API_KEY", None)  # the next target is not configured: still the one call, still a 200
        try:
            before = len(outbox_lines())
            res = await tr.transcribe_audio(audio=UploadFile(file=io.BytesIO(b"\x00\x01"), filename="s.wav"), language=None, current_user=user)
            n_calls = [x.get("provider") for x in _outbox_ai_calls(before)]
        finally:
            if key is not None:
                os.environ["GOOGLE_API_KEY"] = key
        check(res == {"transcription": ""} and n_calls == ["openai"],
              "tx audio: silence with an unconfigured backup is still a 200 (one call)", (res, n_calls))
        stubenv.clear_fake_ai()
        health.reset()

        # --- runner allow_empty: an empty answer that finished normally is valid (and tracked); nothing else changes
        from ai_providers import runner as rn

        def answer(text, finish):
            async def call(client, t):
                return Completion(text, 3, 4, finish)
            return call

        use("transaction_audio", "openai", "whisper-1", backups=(Target("gemini", "gemini-2.5-flash"),))
        from sqlalchemy import select as _select

        from sql.db import fetch_all as _fetch_all
        from sql.tables import ai_usage as _ai_usage
        n0 = len(await _fetch_all(_select(_ai_usage).where(_ai_usage.c.user_id == uid,
                                                           _ai_usage.c.feature_type == "transaction_audio_transcription")))
        r1 = await rn.run("transaction_audio", user_id=uid, call=answer("", "stop"), allow_empty=True)
        n1 = len(await _fetch_all(_select(_ai_usage).where(_ai_usage.c.user_id == uid,
                                                           _ai_usage.c.feature_type == "transaction_audio_transcription")))
        check(r1.value.text == "" and r1.target.provider == "openai" and r1.fallback_from is None and n1 == n0 + 1,
              "runner allow_empty=True: an empty stop answer is valid and tracked as usage", (r1.target, n1 - n0))
        for label, text, finish in (("an empty answer", "", "stop"), ("a refusal", "x", "refusal"), ("a filtered answer", "x", "filtered"),
                                    ("an empty cut-off answer", "", "length")):
            allow = label != "an empty answer"  # the default (allow_empty False) must still reject empty
            try:
                await rn.run("transaction_audio", user_id=None, call=answer(text, finish), allow_empty=allow)
                bad = False
            except AllProvidersFailed as e:
                bad = len(e.failures) == 2
            check(bad, f"runner: {label} is still unusable ({'allow_empty=True' if allow else 'default'}); both targets tried", label)
            health.reset()
        try:
            big = UploadFile(file=io.BytesIO(b"\x00" * (25 * 1024 * 1024 + 1)), filename="big.wav")
            await tr.transcribe_audio(audio=big, language=None, current_user=user)
            err = None
        except tr.HTTPException as e:
            err = e
        check(err is not None and err.status_code == 413, "tx audio: more than 25MB is a 413", err and err.status_code)

        # --- the parser accepts everything today's code accepts and post-processes; only unusable JSON moves on
        def refuses(parse, text):
            try:
                parse(Completion(text, 1, 1, "stop"))
                return False
            except UnusableAnswer:
                return True

        check(all(refuses(tr._parse_extraction_json, t) for t in ("not json", "", "[]", '"x"', "7", "null")),
              "tx parse: unparseable JSON or a non-object is unusable (next provider)")
        lenient = ['{}', '{"amount": 0, "confidence": 0.01}', '{"type": "weird", "main_category": "Nope", "amount": "abc"}',
                   '{"transactions": "x"}', '{"transactions": []}', '{"amount": -5, "confidence": 7, "date": "garbage"}']
        check(not any(refuses(tr._parse_extraction_json, t) for t in lenient),
              "tx parse: low confidence, zero or odd amounts, unknown categories and empty lists are still accepted")
        built = await tr._build_extraction({"amount": 0, "confidence": 0.9, "main_category": "Nope"}, "usd", keep_invalid_amount=True,
                                           today=local_today(default_zone()))
        check(built is not None and built.amount == 0 and built.confidence == 0,
              "tx parse: a zero amount still reaches the route's own handling (amount 0, confidence 0)")

        src = open(tr.__file__, encoding="utf-8").read()
        check(not any(s in src for s in ("gpt-4o", "whisper-1", "AsyncOpenAI", "track_ai_usage", "OPENAI_API_KEY")),
              "transaction_routes: no direct OpenAI call, hard-coded model, key check or own usage tracking is left")

        # --- F11: the "request rejected -> 400" path is logged at error level, redacted
        import logging
        orig_run = tr._runner.run

        async def rejects(*a, **k):
            raise RuntimeError("provider said no for key sk-proj-t11LOGGEDkey123456")
        tr._runner.run = rejects
        try:
            with LogCapture("transaction_routes") as cap:
                try:
                    await tr._run_ai("transaction_text", uid, call=None)
                    err = None
                except tr.HTTPException as e:
                    err = e
        finally:
            tr._runner.run = orig_run
        errs = [r.getMessage() for r in cap.at(logging.ERROR)]
        check(err is not None and err.status_code == 400 and err.detail == tr._AI_BAD_REQUEST
              and len(errs) == 1 and "transaction_text" in errs[0] and "[redacted]" in errs[0]
              and not any("t11LOGGED" in r.getMessage() for r in cap.records),
              "tx_rejected_logged_at_error: one redacted error-level log line, the fixed 400",
              (err and (err.status_code, err.detail), [(r.levelname, r.getMessage()) for r in cap.records]))
    finally:
        stubenv.clear_fake_ai()
        health.reset()
        settings._env, settings._panel = saved[0], saved[2]
        settings._env_units.clear()
        settings._env_units.update(saved[1])


async def usage_stats_checks():
    """Task 12: the admin AI-usage endpoints report cost per provider (Claude included) and fallback_from."""
    import uuid
    from datetime import UTC, datetime, timedelta

    import httpx
    from sqlalchemy import delete, select

    from sql.db import execute, fetch_all
    from sql.tables import ai_usage, users

    c = httpx.Client(base_url="http://127.0.0.1:8765", timeout=60)
    db = __import__("pgcompat").get_db()
    made = make_admins(c, db, "t12", ("admin", "moderator"))
    email, pw = f"t12-usage-{uuid.uuid4().hex[:6]}@example.com", "T12UsagePass123"
    uid = None
    AD = {}
    try:
        AD = admin_login(c, made["admin"])
        admin_reset(c, AD)
        c.post("/api/auth/register", json={"name": "T12 Usage", "email": email, "password": pw})
        db.users.update_one({"email": email}, {"$set": {"is_verified": True}})
        uid = db.users.find_one({"email": email})["_id"]
        set_plan_sql(uid, "plus", in_days(30))
        U = {"Authorization": "Bearer " + c.post("/api/auth/login", json={"email": email, "password": pw}).json()["access_token"]}

        def stats():
            return c.get("/api/admin/ai-usage/stats", headers=AD)

        def mine():
            r = c.get("/api/admin/ai-usage/users", headers=AD, params={"limit": 100})
            return next((u for u in r.json() if u["user_id"] == uid), None) if r.status_code == 200 else None

        def chat():
            return c.post("/api/chat/stream", headers=U, json={"message": "hi"})

        before = stats()
        b = before.json().get("cost_by_provider", {}) if before.status_code == 200 else {}
        check(before.status_code == 200 and isinstance(b, dict) and "openai_total_cost" not in before.json()
              and "gemini_total_cost" not in before.json(),
              "usage_stats_include_claude: stats has cost_by_provider and no fixed openai/gemini fields",
              f"{before.status_code} {before.text[:200]}")

        # --- a claude-answered request
        put = c.put("/api/admin/ai/settings/chat", headers=AD,
                    json={"main": {"provider": "claude", "model": "claude-sonnet-5-6"}, "backups": None})
        check(put.status_code == 200, "usage_stats_include_claude: PUT chat = claude", f"{put.status_code} {put.text[:200]}")
        r = chat()
        check(r.status_code == 200 and "Fake answer" in r.text, "usage_stats_include_claude: the claude chat answered",
              f"{r.status_code} {r.text[:200]}")
        # The chat's usage row is written by its own task (runner._spawn_write) and can land after the stream ends, so
        # wait for it in the table. The stats endpoint rounds each provider's cost to 4 decimals and one fake chat
        # costs less than $0.0001, so the rounded total may not move: "grew" is checked on the unrounded row
        # instead, and the endpoint only has to report claude and not go down.
        deadline = time.monotonic() + 10
        while True:
            mine_rows = await fetch_all(select(ai_usage.c.estimated_cost_usd).where(
                ai_usage.c.user_id == uid, ai_usage.c.provider == "claude"))
            if mine_rows or time.monotonic() > deadline:
                break
            await asyncio.sleep(0.1)
        added = sum(float(r["estimated_cost_usd"]) for r in mine_rows)
        after = stats().json()
        a = after.get("cost_by_provider", {})
        check(added > 0 and a.get("claude", 0) > 0 and a.get("claude", 0) >= b.get("claude", 0),
              "usage_stats_include_claude: the chat's claude cost was recorded and cost_by_provider['claude'] reports it",
              (b, a, added))
        check(all(isinstance(v, (int, float)) for v in a.values()) and abs(sum(a.values()) - after["total_cost_usd"]) < 0.001,
              "usage_stats: the provider costs add up to the total", (a, after["total_cost_usd"]))

        u = mine() or {}
        uc = u.get("cost_by_provider", {})
        check(uc.get("claude", 0) > 0 and "openai_cost" not in u and "gemini_cost" not in u
              and abs(sum(uc.values()) - u.get("total_cost_usd", -1)) < 0.001,
              "usage_stats_include_claude: the per-user row has cost_by_provider with claude", u)

        # --- records carry fallback_from; a backup answer names the provider that failed
        recs = c.get(f"/api/admin/ai-usage/user/{uid}", headers=AD).json()
        check(isinstance(recs, list) and len(recs) == 1 and "fallback_from" in recs[0] and recs[0]["fallback_from"] is None
              and recs[0]["provider"] == "claude",
              "usage_records_include_fallback_from: a first-choice answer has fallback_from null", recs)
        admin_reset(c, AD)
        c.put("/api/admin/ai/settings/chat", headers=AD,
              json={"main": {"provider": "claude", "model": "claude-sonnet-5-6"}, "backups": None})
        stubenv.set_fake_ai(claude="billing")
        r = chat()
        check(r.status_code == 200 and "Fake answer" in r.text, "usage_records_include_fallback_from: the backup answered",
              f"{r.status_code} {r.text[:200]}")
        recs = c.get(f"/api/admin/ai-usage/user/{uid}", headers=AD).json()
        got = sorted((x["provider"], x["fallback_from"]) for x in recs)
        check(len(recs) == 2 and ("openai", "claude") in got and ("claude", None) in got,
              "usage_records_include_fallback_from: the backup's record names fallback_from claude", got)
        # --- review M5: served_model is returned in full; served_differs only for another model, not a snapshot
        from sqlalchemy import insert as sa_insert

        from sql.tables import ai_usage as ai_usage_t
        for rid, provider, model, served in (("snap", "openai", "gpt-4o-mini", "gpt-4o-mini-2024-07-18"),
                                             ("moved", "gemini", "gemini-2.5-flash", "gemini-3.5-flash-lite")):
            await execute(sa_insert(ai_usage_t).values(
                id=f"{uid}-{rid}", user_id=uid, feature_type="chat", provider=provider,
                model_name=model, served_model=served, outcome="used"))
        recs = {x["id"]: x for x in c.get(f"/api/admin/ai-usage/user/{uid}", headers=AD).json()}
        snap, moved = recs.get(f"{uid}-snap", {}), recs.get(f"{uid}-moved", {})
        check(snap.get("served_model") == "gpt-4o-mini-2024-07-18" and snap.get("served_differs") is False
              and moved.get("served_model") == "gemini-3.5-flash-lite" and moved.get("served_differs") is True
              and moved.get("outcome") == "used" and moved.get("cost_estimated") is False,
              "usage_records_served_differs: a dated snapshot is not 'answered by'; a rerouted model is (M5)",
              (snap, moved))
        await execute(delete(ai_usage_t).where(ai_usage_t.c.id.in_([f"{uid}-snap", f"{uid}-moved"])))
        # --- the usage filter knows the custom insight type (422 before the enum value existed)
        MODR = admin_login(c, made["moderator"])
        r = c.get(f"/api/admin/ai-usage/user/{uid}", headers=MODR, params={"feature_type": "custom_insight"})
        check(r.status_code == 200 and r.json() == [], "usage_filter_custom_insight: a moderator can filter by custom_insight",
              f"{r.status_code} {r.text[:200]}")
        u = mine() or {}
        # (the fake's openai cost rounds to 0.0 at 4 places, so check the key is listed, not its size)
        check("openai" in u.get("cost_by_provider", {}) and u.get("cost_by_provider", {}).get("claude", 0) > 0,
              "usage_stats: the per-user row has both the claude and the backup's provider", u)
    finally:
        try:
            if AD:
                admin_reset(c, AD)
        finally:
            try:
                if uid:
                    await execute(delete(users).where(users.c.id == uid))  # ai_usage rows are NOT removed (user_id is SET NULL); the rest cascades
            finally:
                db.admins.delete_many({"email": {"$in": list(made.values())}})
                c.close()


async def all_async_checks():
    resolution_checks()  # pure; kept inside the single event loop run per the suite's convention
    await fake_checks()
    await kind_checks()
    migration_checks()
    await panel_checks()
    error_checks()
    await health_checks()
    await client_checks()
    control_format_checks()
    try:
        await runner_checks()
    except Exception as e:  # noqa: BLE001 - report instead of aborting the suite
        import traceback
        traceback.print_exc()
        check(False, "runner_checks ran to completion", repr(e))
    try:
        await lookup_checks()
    except Exception as e:  # noqa: BLE001 - report instead of aborting the suite
        import traceback
        traceback.print_exc()
        check(False, "lookup_checks ran to completion", repr(e))
    try:
        pricing_checks()
        await cost_tracking_checks()
    except Exception as e:  # noqa: BLE001 - report instead of aborting the suite
        import traceback
        traceback.print_exc()
        check(False, "pricing / cost tracking checks ran to completion", repr(e))
    await refresh_race_checks()
    try:
        await admin_api_checks()
    except Exception as e:  # noqa: BLE001 - report instead of aborting the suite
        import traceback
        traceback.print_exc()
        check(False, "admin_api_checks ran to completion", repr(e))
    try:
        await chat_checks()
    except Exception as e:  # noqa: BLE001 - report instead of aborting the suite
        import traceback
        traceback.print_exc()
        check(False, "chat_checks ran to completion", repr(e))
    try:
        await insight_checks()
    except Exception as e:  # noqa: BLE001 - report instead of aborting the suite
        import traceback
        traceback.print_exc()
        check(False, "insight_checks ran to completion", repr(e))
    try:
        await budget_checks()
    except Exception as e:  # noqa: BLE001 - report instead of aborting the suite
        import traceback
        traceback.print_exc()
        check(False, "budget_checks ran to completion", repr(e))
    try:
        await transaction_checks()
    except Exception as e:  # noqa: BLE001 - report instead of aborting the suite
        import traceback
        traceback.print_exc()
        check(False, "transaction_checks ran to completion", repr(e))
    try:
        await usage_stats_checks()
    except Exception as e:  # noqa: BLE001 - report instead of aborting the suite
        import traceback
        traceback.print_exc()
        check(False, "usage_stats_checks ran to completion", repr(e))


def stub_mode_checks():
    """Outside fake mode (E2E_FAKE_AI unset) every client still raises AIStubError."""
    code = (
        "import asyncio, os, sys; sys.path.insert(0, os.path.dirname(%r)); import stubenv, openai, anthropic\n"
        "from google import genai\n"
        "async def go():\n"
        "    out = []\n"
        "    for f in (lambda: openai.AsyncOpenAI().chat.completions.create(model='m', messages=[]),\n"
        "              lambda: genai.Client().aio.models.generate_content(model='m', contents='x'),\n"
        "              lambda: anthropic.AsyncAnthropic().beta.messages.create(model='m', max_tokens=1, messages=[])):\n"
        "        try:\n"
        "            await f(); out.append('ok')\n"
        "        except stubenv.AIStubError:\n"
        "            out.append('stub')\n"
        "    print(','.join(out))\n"
        "asyncio.run(go())\n" % os.path.abspath(__file__)
    )
    import subprocess
    env = {k: v for k, v in os.environ.items() if k != "E2E_FAKE_AI"}
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    check(p.stdout.strip() == "stub,stub,stub", "without E2E_FAKE_AI all three clients raise AIStubError",
          (p.stdout + p.stderr)[-300:])


def main():
    stubenv.clear_fake_ai()
    try:
        asyncio.run(all_async_checks())  # ONE event loop: the backend's async DB engine binds to the first loop
        stub_mode_checks()
    finally:
        stubenv.clear_fake_ai()
    failed = results.count(False)
    print(f"\n{len(results) - failed}/{len(results)} passed", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
