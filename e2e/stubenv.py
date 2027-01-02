"""Isolates the Flow backend for E2E testing.

Import this BEFORE any backend module. It:
  * blocks .env loading (so production database URLs/API keys/Firebase creds are never read)
  * points the app at a local throwaway PostgreSQL
  * replaces OpenAI / Gemini / Claude clients, SMTP, Firebase messaging and Telegram alerts with recorders that never
    touch the network

With E2E_FAKE_AI=1 the three AI clients answer with canned replies and can be made to fail on demand:
set_fake_ai(claude="billing") writes FAKE_CONTROL, which every fake call re-reads (so it also steers a
separately running server). Without E2E_FAKE_AI every AI call raises AIStubError.

Claude's chat look-ups: a request with `tools` whose first user message contains `STUB_LOOKUPS <json>` (one line: a list
of rounds, each a list of {"name": ..., "input": {...}} or {"text": "..."} items) is answered with those rounds, one per
request, then with the normal answer. CLAUDE_REQUESTS keeps every Claude request's keyword arguments.

A pause point for races: arm_pause(key) writes PAUSE_CONTROL; patch_loaded_modules() wraps moves.payer_move so that
the next call for that entry id (it runs in the edit and delete routes after their read and before the money lock) writes
"paused" and waits until the state changes (release_pause()) or PAUSE_MAX_S passes, then returns the real answer. A test
starts a request, wait_paused(key), sends the competing request, release_pause(), and reads the first answer.
clear_pause() removes the file. The same holds exist, keyed by an account id (arm_pause(account_id)), on
accounts.entries.for_create / for_update (the held request has passed its pre-lock account check) and on the set-balance
route's account read (accounts.service._reachable); and, keyed by a repeat id, on a repeat copy's account check
(recurring_transaction_service._repeat_account) and moves.repeat_payer. arm_pause(key, skip=1) holds the second matching
call instead of the first (the re-check under the lock). Production never imports this module, so it has no such hook.
"""
import asyncio
import json
import os
import sys
import threading
import time

BACKEND = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend")
OUTBOX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outbox.jsonl")

# ---- 1. never read the real .env ----
import dotenv
dotenv.load_dotenv = lambda *a, **k: False
dotenv.dotenv_values = lambda *a, **k: {}

os.environ.update({
    "ADMIN_BOOTSTRAP_EMAIL": "root-admin@example.com",
    "ADMIN_BOOTSTRAP_PASSWORD": "e2e-root-admin-pass",
    # Local throwaway PostgreSQL.
    "DATABASE_URL": os.environ.get("E2E_PG_URL", "postgresql://flow@127.0.0.1:54329/flow_e2e"),
    "API_DOCS": os.environ.get("API_DOCS", "1"),  # test_sweep reads the schema; "0" is how the live server runs
    "SECRET_KEY": "e2e-local-secret-not-production",
    "OPENAI_API_KEY": "sk-e2e-stub",
    "GOOGLE_API_KEY": "e2e-stub",
    "ANTHROPIC_API_KEY": "sk-ant-e2e-stub",
    "EMAIL_SENDER": "e2e@localhost",
    "EMAIL_PASSWORD": "stub",
    "FIREBASE_CREDENTIALS_PATH": os.path.join(os.path.dirname(OUTBOX), "no-such-firebase.json"),
    "FIREBASE_CREDENTIALS_JSON_STR": "{}",
    "OPENAI_BASE_URL": "http://127.0.0.1:9/v1",  # belt and braces: dead local port
    # Telegram alerts are on in the stub, with a fake token that holds SECRET (no answer, log or outbox line may show it).
    # telegram_alerts._post is replaced by a recorder below, and its API base points at a dead local port.
    "TELEGRAM_BOT_TOKEN": "e2e-telegram-SECRET-token",
    "TELEGRAM_CHAT_ID": "e2e-chat-4242",
})


_outbox_lock = threading.Lock()


def record(kind, **payload):
    # One at a time: messages sent from several threads at once would overwrite each other's line.
    with _outbox_lock, open(OUTBOX, "a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": kind, **payload}, default=str) + "\n")


class AIStubError(Exception):
    pass


# ---- 2. AI clients ----
import openai


class _Raiser:
    def __init__(self, label):
        self._label = label

    def __getattr__(self, name):
        return _Raiser(f"{self._label}.{name}")

    def __call__(self, *a, **k):
        record("ai_call", target=self._label)
        raise AIStubError(f"AI stubbed for E2E ({self._label})")


class StubAsyncOpenAI:
    def __init__(self, *a, **k):
        self.chat = _Raiser("openai.chat")
        self.audio = _Raiser("openai.audio")
        self.embeddings = _Raiser("openai.embeddings")
        self.responses = _Raiser("openai.responses")


FAKE_AI = os.environ.get("E2E_FAKE_AI") == "1"
FAKE_REPLY = "## Fake answer\nYou spent money on groceries."
# The answer to a translation request ("Translate this to Myanmar"): mostly Myanmar script, as the server checks
# before saving a translation (insights_service.translation_problem), and still carrying "Fake answer".
FAKE_REPLY_MM = "## Fake answer\nကုန်စုံအတွက် ငွေသုံးခဲ့သည်။"
FAKE_STREAM_PARTS = ("## Fake answer\n", "You spent ", "money on groceries.")
FAKE_USAGE = (10, 5, 15)  # prompt, completion, total tokens


def _ns(**k):
    from types import SimpleNamespace
    return SimpleNamespace(**k)


# ---- failure control (shared by the in-process fakes and a separately running server) ----
FAKE_CONTROL = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".data", "fake_ai.json")

# Control file: {key: value}. A key is a provider id ("claude") or "provider@model" ("claude@claude-typo"); a model
# key wins over the provider key for that model. A value is a kind ("billing") or {"kind": "billing", "times": N}
# (the next N calls fail that way, then the entry is removed). See _raise_for / _begin for what each kind does.
FAKE_PROVIDERS = ("openai", "gemini", "claude")
_RAISING_KINDS = ("billing", "auth", "rate_limit", "server", "timeout", "model_not_found", "bad_request", "echo_key",
                 "odd_error",  # odd_error: a plain exception with no status at all (a request-level error classify() can't place)
                 "invalid_model",  # OpenAI's 400 for a model the endpoint can't use (param "model", no code)
                 "unsupported_param",  # OpenAI's 400 code unsupported_parameter (e.g. max_tokens on a reasoning model)
                 "unsupported_value")  # OpenAI's 400 code unsupported_value, param temperature (reasoning models)
# An odd successful answer, not an error. length_once: a reply cut off at the output limit (OpenAI finish_reason
# "length", Gemini MAX_TOKENS, Claude stop_reason "max_tokens"), on the first matching call only. slow: a normal
# streamed answer that waits SLOW_STREAM_DELAY seconds before each part (so a client can disconnect mid-stream).
# no_transactions: a valid JSON answer to the multi-transaction prompt that finds nothing (an empty "transactions").
# off_topic: the custom insight's off-topic marker (OFF_TOPIC_TEXT) as the whole answer, on every provider.
_ANSWER_KINDS = ("refusal", "empty", "bad_json", "fail_mid_stream", "length_once", "slow", "no_transactions", "off_topic")
OFF_TOPIC_TEXT = "[[NOT_FINANCE]]"  # custom_insights_service.OFF_TOPIC_MARKER
SLOW_STREAM_DELAY = 1.0
_ONCE_KINDS = ("length_once",)  # consumed by the first matching call, even without "times"
FAKE_KINDS = _RAISING_KINDS + _ANSWER_KINDS  # later tasks add kinds here


class FakeAPIError(Exception):
    """What a fake provider SDK raises: an HTTP-style error with a status, a provider code, a message and (like
    OpenAI's structured errors) the request parameter at fault."""

    def __init__(self, status_code, code, message, param=None):
        super().__init__(f"Error code: {status_code} - {message}")
        self.status_code = status_code
        self.code = code
        self.message = message
        self.param = param


def _check_control(kinds):
    """Raise ValueError for an unknown provider, an empty model, an unknown kind or a bad `times`."""
    for key, value in kinds.items():
        provider, at, model = str(key).partition("@")
        if provider not in FAKE_PROVIDERS or (at and not model.strip()):
            raise ValueError(f"fake AI control key {key!r}: expected one of {FAKE_PROVIDERS}, optionally @model")
        if isinstance(value, dict):
            times = value.get("times")
            if set(value) - {"kind", "times"} or value.get("kind") not in FAKE_KINDS or (
                    "times" in value and (type(times) is not int or times < 1)):
                raise ValueError(f"fake AI control value {value!r} for {key!r}: expected "
                                 f'{{"kind": one of {FAKE_KINDS}, "times": a positive int}}')
        elif value not in FAKE_KINDS:
            raise ValueError(f"fake AI control kind {value!r} for {key!r}: expected one of {FAKE_KINDS}")


def _write_control(data):
    os.makedirs(os.path.dirname(FAKE_CONTROL), exist_ok=True)
    tmp = f"{FAKE_CONTROL}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    for attempt in range(20):  # atomic replace; on Windows a concurrent reader can briefly lock the target
        try:
            os.replace(tmp, FAKE_CONTROL)
            return
        except PermissionError:
            if attempt == 19:
                raise
            __import__("time").sleep(0.01)


def _write_json_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    for attempt in range(20):  # atomic replace; on Windows a concurrent reader can briefly lock the target
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            __import__("time").sleep(0.01)


# ---- pause point (races): {"entry_id": str, "state": "armed" | "paused" | "released"} ----
PAUSE_CONTROL = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".data", "pause.json")
PAUSE_MAX_S = 15.0  # a held request lets go by itself after this long, so a broken test cannot hang the stub


def _read_pause():
    try:
        with open(PAUSE_CONTROL, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def arm_pause(key: str, skip: int = 0) -> None:
    """The next call at a pause point for this key holds until release_pause(). The key is an entry id (moves.payer_move),
    an account id (the account checks accounts.entries.for_create / for_update and the set-balance account read
    accounts.service._reachable) or a repeat id (recurring_transaction_service._repeat_account, moves.repeat_payer).
    `skip`: let that many matching calls pass first (skip=1 holds the re-check under the lock, not the first check)."""
    _write_json_atomic(PAUSE_CONTROL, {"entry_id": key, "state": "armed", "skip": skip})


def wait_paused(key: str, timeout: float = 10.0) -> bool:
    """True once a request is held at the pause point for this key (entry, account or repeat id)."""
    end = time.time() + timeout
    while time.time() < end:
        data = _read_pause()
        if data.get("entry_id") == key and data.get("state") == "paused":
            return True
        time.sleep(0.02)
    return False


def release_pause() -> None:
    data = _read_pause()
    if data:
        _write_json_atomic(PAUSE_CONTROL, {**data, "state": "released"})


def clear_pause() -> None:
    for attempt in range(20):
        try:
            os.remove(PAUSE_CONTROL)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            if attempt == 19:
                raise
            __import__("time").sleep(0.01)


def set_fake_ai(**kinds):
    """Make fake providers fail on demand, e.g. set_fake_ai(claude="billing", openai="timeout").

    Replaces the whole control file, so providers not named succeed. Kinds: billing, auth, rate_limit, server,
    timeout, model_not_found, bad_request, echo_key, odd_error, invalid_model, unsupported_param, unsupported_value
    (raise); refusal (claude), empty, bad_json (odd successful
    answer); fail_mid_stream (streaming calls only); length_once (a reply cut off at the output limit, on the
    first matching call only); slow (streaming calls wait SLOW_STREAM_DELAY seconds before each part);
    no_transactions (JSON-mode answers carry an empty "transactions" list); off_topic (the answer is OFF_TOPIC_TEXT,
    the custom insight's off-topic marker). Model-scoped keys need dict unpacking:
    set_fake_ai(**{"claude@claude-typo": "model_not_found"}); a count limits a failure:
    set_fake_ai(claude={"kind": "rate_limit", "times": 2}). Typos raise ValueError.
    """
    _check_control(kinds)
    _write_control(kinds)


def clear_fake_ai():
    try:
        os.remove(FAKE_CONTROL)
    except FileNotFoundError:
        pass


def _control():
    try:
        with open(FAKE_CONTROL, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _raise_for(provider, kind):
    claude = provider == "claude"
    if kind == "timeout":
        raise TimeoutError("fake request timed out")
    if kind == "billing":
        if claude:
            raise FakeAPIError(400, None, "Your credit balance is too low to access the Anthropic API")
        raise FakeAPIError(402, "insufficient_quota", "You exceeded your current quota")
    if kind == "auth":
        raise FakeAPIError(401, "invalid_api_key", "Invalid API key")
    if kind == "rate_limit":
        raise FakeAPIError(429, "rate_limit_exceeded", "Rate limit reached")
    if kind == "server":
        raise FakeAPIError(529 if claude else 503, None, "The service is overloaded" if claude else "The service is unavailable")
    if kind == "model_not_found":
        raise FakeAPIError(404, "model_not_found", "The model does not exist")
    if kind == "bad_request":
        raise FakeAPIError(400, None, "invalid image")
    if kind == "echo_key":
        raise FakeAPIError(401, "invalid_api_key", "Incorrect API key provided: sk-e2eSECRETabcdef123")
    if kind == "odd_error":
        raise ValueError("odd provider text: cannot use this request")
    if kind == "invalid_model":
        raise FakeAPIError(400, None, "Invalid model. The model argument should be left blank.", param="model")
    if kind == "unsupported_param":
        raise _unsupported_max_tokens()
    if kind == "unsupported_value":
        raise FakeAPIError(400, "unsupported_value", "Unsupported value: 'temperature' does not support 0.3 with this "
                           "model. Only the default (1) value is supported.", param="temperature")


def _unsupported_max_tokens():
    return FakeAPIError(400, "unsupported_parameter", "Unsupported parameter: 'max_tokens' is not supported with this "
                        "model. Use 'max_completion_tokens' instead.", param="max_tokens")


LAST_KWARGS = {}  # provider id -> the keyword arguments of its latest fake SDK call (in-process checks read this)


def _take_kind(provider, model):
    """The kind configured for this call ("provider@model" first, then "provider"), consuming one of its `times`."""
    data = _control()
    key = next((k for k in (f"{provider}@{model}", provider) if k in data), None)
    if key is None:
        return None
    value = data[key]
    if not isinstance(value, dict):
        if value in _ONCE_KINDS:
            del data[key]
            _write_control(data)
        return value
    times = value.get("times", 1 if value.get("kind") in _ONCE_KINDS else None)
    if isinstance(times, int):
        if times <= 1:
            del data[key]
        else:
            data[key] = {**value, "times": times - 1}
        _write_control(data)
    return value.get("kind")


def _begin(provider, target, model, streaming=False, **extra):
    """Record the call, raise the configured failure, else return the configured odd-answer kind (or None)."""
    record("ai_call", provider=provider, target=target, model=model, **extra)
    kind = _take_kind(provider, model)
    if kind in _RAISING_KINDS:
        _raise_for(provider, kind)
    if kind == "fail_mid_stream" and not streaming:
        return None
    return kind


def _stream_delay(kind=None):
    # E2E_FAKE_AI_DELAY (seconds, default 0) slows the stream so a client
    # can be checked mid-stream (e.g. the web chat's Cancel button). The "slow"
    # kind does the same for one provider, steered from a test.
    delay = float(os.environ.get("E2E_FAKE_AI_DELAY") or 0)
    return max(delay, SLOW_STREAM_DELAY) if kind == "slow" else delay


def _canned_json(prompt):
    """The JSON the fakes answer a JSON-mode prompt with: a budget (budget prompts), else one transaction or several."""
    today = __import__("datetime").date.today().isoformat()
    if "allocated_amount" in prompt:  # the budget prompts (suggestions and auto-create) show this field in their format
        return json.dumps({"categories": [
            {"main_category": "Food & Daily Living", "allocated_amount": 450, "spent_amount": 0,
             "percentage_used": 0, "is_exceeded": False},
            {"main_category": "Transportation", "allocated_amount": 120, "spent_amount": 0,
             "percentage_used": 0, "is_exceeded": False}],
            "reasoning": "Fake budget based on your recent spending."})
    # Accounts and moves (Task 6): the user's text carries a marker. STUB_ACCOUNTS answers a move out of "AYA" into
    # "Cash", an entry paid with "kpay" and an entry on an account nobody has; STUB_LISTED says which of the accounts
    # named ZedWallet... and ZedArchived... the prompt listed (in the description, "none" for neither).
    if "STUB_ACCOUNTS" in prompt or "STUB_LISTED" in prompt:
        def item(**k):
            return {"kind": "entry", "type": "outflow", "main_category": "Food & Daily Living",
                    "sub_category": "Groceries", "date": today, "description": "stub", "amount": 1500,
                    "currency": "mmk", "confidence": 0.9, "reasoning": "stub", "account": "", "to_account": "", **k}
        move = item(kind="move", type="", main_category="", sub_category="", description="atm", amount=20000,
                    account="AYA", to_account="Cash")
        if "STUB_LISTED" in prompt:
            items = [item(description=",".join(n for n in ("ZedWallet", "ZedArchived") if n in prompt) or "none")]
        else:
            items = [item(account="kpay"), move, item(amount=700, account="Mystery Bank")]
        if '\\"transactions\\"' in prompt or "multiple" in prompt.lower():
            return json.dumps({"transactions": items, "total_count": len(items), "overall_confidence": 0.8,
                               "analysis": "stub accounts"})
        if "STUB_ACCOUNTS_WAVE" in prompt:
            return json.dumps(item(account="wave"))
        return json.dumps(move if "STUB_ACCOUNTS" in prompt else items[0])
    if '\\"transactions\\"' in prompt or "multiple" in prompt.lower():
        body = {"transactions": [
            {"type": "expense", "main_category": "Food & Drinks", "sub_category": "Lunch", "date": today,
             "description": "lunch", "amount": 4.5, "currency": "usd", "confidence": 0.9},
            {"type": "outflow", "main_category": "Transport", "sub_category": "Taxi Ride", "date": today,
             "description": "grab ride", "amount": 3, "currency": "usd", "confidence": 0.8},
            {"type": "outflow", "main_category": "Shopping", "sub_category": "Clothes", "date": today,
             "description": "unreadable", "amount": 0, "currency": "usd", "confidence": 0.3}],
            "total_count": 3, "overall_confidence": 0.7, "analysis": "3 items"}
    else:
        body = {"type": "expense", "main_category": "Food & Drinks", "sub_category": "Coffee", "date": today,
                "description": "coffee", "amount": 2.5, "currency": "usd", "confidence": 0.9, "reasoning": "fake"}
    return json.dumps(body)


def _fake_translation(prompt):
    """FAKE_REPLY_MM plus the figures of the text it was asked to translate, as a faithful translator keeps them (the
    server rejects a translation that lost one: insights_service.translation_problem)."""
    import re
    asked = prompt.split("Translate this to Myanmar", 1)[1]
    asked = re.sub(r"\\u[0-9a-fA-F]{4}", " ", asked)  # escaped characters (the system prompt's Myanmar) aren't figures
    figures = list(dict.fromkeys(re.findall(r"\d[\d,]*(?:\.\d+)?", asked)))
    return FAKE_REPLY_MM + (f"\n{' '.join(figures)}" if figures else "")


def _answer_text(kind, prompt, wants_json):
    if kind == "empty":
        return ""
    if kind == "bad_json":
        return "not json"
    if kind == "off_topic":
        return OFF_TOPIC_TEXT
    if kind == "no_transactions" and wants_json:
        return json.dumps({"transactions": [], "total_count": 0, "overall_confidence": 0.5,
                           "analysis": "No transactions found in the text"})
    if wants_json:
        text = _canned_json(prompt)
    elif "Translate this to Myanmar" in prompt:
        text = _fake_translation(prompt)
    else:
        text = FAKE_REPLY
    if kind == "length_once":  # cut off at the output limit
        return text[:max(1, len(text) // 2)]
    return text


def _stream_parts(text):
    return FAKE_STREAM_PARTS if text == FAKE_REPLY else (text,)


def _field(obj, name):
    """obj[name] for a dict, obj.name for an SDK config object."""
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


# ---- OpenAI ----
class _FakeCompletions:
    async def create(self, *a, stream=False, **k):
        LAST_KWARGS["openai"] = dict(k, stream=stream)
        kind = _begin("openai", "chat.completions.create", k.get("model"), streaming=stream, stream=stream)
        if "max_tokens" in k:  # like OpenAI's reasoning models: only max_completion_tokens is accepted
            raise _unsupported_max_tokens()
        # like CompletionUsage: cached tokens are part of prompt_tokens
        usage = _ns(prompt_tokens=FAKE_USAGE[0], completion_tokens=FAKE_USAGE[1], total_tokens=FAKE_USAGE[2],
                    prompt_tokens_details=_ns(cached_tokens=0, audio_tokens=0))
        # json_object (plain JSON mode) or json_schema (strict structured output, the app's schemas)
        wants_json = (k.get("response_format") or {}).get("type") in ("json_object", "json_schema")
        text = _answer_text(kind, json.dumps(k.get("messages", [])), wants_json)
        finish = "length" if kind == "length_once" else "stop"
        served = k.get("model")  # the real API names the model (often a dated snapshot) on the response and every chunk
        if not stream:
            return _ns(choices=[_ns(message=_ns(content=text), finish_reason=finish)], usage=usage, model=served)

        async def gen():
            delay = _stream_delay(kind)
            parts = _stream_parts(text)
            for i, part in enumerate(parts):
                if delay:
                    await asyncio.sleep(delay)
                last_finish = "length" if kind == "length_once" and i == len(parts) - 1 else None
                yield _ns(choices=[_ns(delta=_ns(content=part), finish_reason=last_finish)], usage=None, model=served)
                if kind == "fail_mid_stream":
                    raise FakeAPIError(503, None, "The service is unavailable")
            yield _ns(choices=[], usage=usage, model=served)
        return gen()


FAKE_AUDIO_SECONDS = 4.5  # the length a fake transcription reports


def _transcription_usage(model):
    """Like openai.types.audio.Transcription.usage: whisper-1 reports the duration, the gpt-4o*-transcribe models
    report token usage (no duration). OpenAI's guide shows no usage at all for gpt-transcribe."""
    if str(model or "").lower().startswith("gpt-transcribe"):
        return None
    if "transcribe" in str(model or "").lower():
        return _ns(type="tokens", input_tokens=60, output_tokens=4, total_tokens=64,
                   input_token_details=_ns(audio_tokens=60, text_tokens=0))
    return _ns(type="duration", seconds=FAKE_AUDIO_SECONDS)


class _FakeTranscriptions:
    async def create(self, *a, **k):
        LAST_KWARGS["openai"] = dict(k)
        kind = _begin("openai", "audio.transcriptions.create", k.get("model"))
        return _ns(text={"empty": "", "bad_json": "not json"}.get(kind, "fake transcript"),
                   usage=_transcription_usage(k.get("model")))


class FakeAsyncOpenAI:
    def __init__(self, *a, **k):
        self.init_kwargs = dict(k)  # checks read the timeout / retry settings the client was built with
        self.chat = _ns(completions=_FakeCompletions())
        self.audio = _ns(transcriptions=_FakeTranscriptions())
        self.embeddings = _Raiser("openai.embeddings")
        self.responses = _Raiser("openai.responses")


openai.AsyncOpenAI = FakeAsyncOpenAI if FAKE_AI else StubAsyncOpenAI
openai.OpenAI = StubAsyncOpenAI


# ---- Gemini (google.genai) ----
FAKE_GEMINI_AUDIO_TOKENS = 8  # of the FAKE_USAGE[0] prompt tokens of a fake transcription, the audio part


def _gemini_response(text, finish_reason="STOP", model=None, audio=False):
    """Like GenerateContentResponse: model_version names the model; usage_metadata.prompt_tokens_details breaks the
    prompt down by modality (an audio request: AUDIO plus the TEXT instruction)."""
    details = [_ns(modality="TEXT", token_count=FAKE_USAGE[0])]
    if audio:
        details = [_ns(modality="AUDIO", token_count=FAKE_GEMINI_AUDIO_TOKENS),
                   _ns(modality="TEXT", token_count=FAKE_USAGE[0] - FAKE_GEMINI_AUDIO_TOKENS)]
    return _ns(text=text, candidates=[_ns(finish_reason=finish_reason)], model_version=model,
               usage_metadata=_ns(prompt_token_count=FAKE_USAGE[0], candidates_token_count=FAKE_USAGE[1],
                                  cached_content_token_count=None, prompt_tokens_details=details))


def _gemini_wants_json(config):
    return config is not None and _field(config, "response_mime_type") == "application/json"


def _gemini_has_audio(contents):
    return isinstance(contents, list) and any(
        str(getattr(getattr(p, "inline_data", None), "mime_type", "") or "").startswith("audio/") for p in contents)


class _FakeGeminiModels:
    async def generate_content(self, *, model=None, contents=None, config=None, **k):
        LAST_KWARGS["gemini"] = dict(k, model=model, contents=contents, config=config)
        kind = _begin("gemini", "aio.models.generate_content", model)
        wants_json = _gemini_wants_json(config)
        if _gemini_has_audio(contents):  # a transcription request answers like OpenAI's audio.transcriptions
            return _gemini_response({"empty": "", "bad_json": "not json"}.get(kind, "fake transcript"), model=model,
                                    audio=True)
        text = _answer_text(kind, json.dumps([contents, str(config)], default=str), wants_json)
        return _gemini_response(text, "MAX_TOKENS" if kind == "length_once" else "STOP", model=model)

    async def generate_content_stream(self, *, model=None, contents=None, config=None, **k):
        LAST_KWARGS["gemini"] = dict(k, model=model, contents=contents, config=config)
        kind = _begin("gemini", "aio.models.generate_content_stream", model, streaming=True)
        wants_json = _gemini_wants_json(config)
        text = _answer_text(kind, json.dumps([contents, str(config)], default=str), wants_json)
        parts = _stream_parts(text)

        async def gen():
            delay = _stream_delay(kind)
            for i, part in enumerate(parts):
                if delay:
                    await asyncio.sleep(delay)
                last = i == len(parts) - 1
                end = "MAX_TOKENS" if kind == "length_once" else "STOP"
                chunk = _gemini_response(part, finish_reason=end if last else None, model=model)
                if not last:
                    chunk.usage_metadata = None
                yield chunk
                if kind == "fail_mid_stream":
                    raise FakeAPIError(503, None, "The service is unavailable")
        return gen()


class FakeGenaiClient:
    def __init__(self, *a, **k):
        self.init_kwargs = dict(k)
        self.aio = _ns(models=_FakeGeminiModels())
        self.models = _Raiser("gemini.models")
        self.files = _Raiser("gemini.files")


try:
    from google import genai

    class StubGenaiClient:
        def __init__(self, *a, **k):
            self.models = _Raiser("gemini.models")
            self.aio = _Raiser("gemini.aio")
            self.files = _Raiser("gemini.files")

    genai.Client = FakeGenaiClient if FAKE_AI else StubGenaiClient
except Exception:
    pass


# ---- Claude (anthropic) ----
import anthropic  # noqa: E402

REAL_ASYNC_ANTHROPIC = anthropic.AsyncAnthropic  # for checks that run the real SDK against canned HTTP answers

CLAUDE_REQUESTS = []  # the keyword arguments of every fake Claude request, oldest first


def clear_claude_requests():
    CLAUDE_REQUESTS.clear()


STUB_LOOKUPS = "STUB_LOOKUPS "


def _lookup_round(kind, k):
    """The content blocks this request answers with when the test asked for look-ups (see the module's docstring), or
    None for the normal answer. The last STUB_LOOKUPS counts: a chat's earlier questions come before the new one."""
    if not k.get("tools") or (k.get("tool_choice") or {}).get("type") == "none" \
            or kind not in (None, "slow", "fail_mid_stream"):
        return None
    messages = k["messages"]
    content = messages[0]["content"]
    asked = content if isinstance(content, str) else "\n".join(b.get("text", "") for b in content)
    if STUB_LOOKUPS not in asked:
        return None
    rounds, _ = json.JSONDecoder().raw_decode(asked.rsplit(STUB_LOOKUPS, 1)[1])
    n = sum(m["role"] == "assistant" for m in messages)
    if n >= len(rounds):
        return None
    return [_ns(type="text", text=item["text"]) if "text" in item
            else _ns(type="tool_use", id=f"toolu_fake_{n}_{i}", name=item["name"], input=item["input"])
            for i, item in enumerate(rounds[n])]


def _claude_message(text, stop_reason, model, content=None, tokens_out=FAKE_USAGE[1]):
    if content is None:
        content = [_ns(type="text", text=text)] if text else []
    return _ns(id="msg_fake", type="message", role="assistant", model=model, content=content, stop_reason=stop_reason,
               usage=_ns(input_tokens=FAKE_USAGE[0], output_tokens=tokens_out, cache_read_input_tokens=0,
                         cache_creation_input_tokens=0))


def _claude_answer(kind, k):
    """(text, stop_reason) a Claude call answers with."""
    # Structured output is requested through output_format or output_config={"format": ...}.
    wants_json = bool(k.get("output_format")) or "format" in (k.get("output_config") or {})
    prompt = json.dumps([k.get("system"), k.get("messages", [])], default=str)
    if kind == "refusal":
        return "", "refusal"
    return _answer_text(kind, prompt, wants_json), "max_tokens" if kind == "length_once" else "end_turn"


def _claude_has_image(k):
    """True when a Claude request carries an image content block (recorded in the outbox for tests)."""
    return any(isinstance(b, dict) and b.get("type") == "image"
               for m in k.get("messages") or [] if isinstance(m.get("content"), list) for b in m["content"])


class _FakeClaudeStream:
    """Async context manager like anthropic's message stream: async text_stream, its events (message_start, then "text"
    ones only) by iterating the stream itself, current_message_snapshot (what has come so far: the input tokens are
    known from message_start on, the output tokens only at the end), plus get_final_message()."""

    def __init__(self, kind, k, error=None):
        self._kind = kind
        self._error = error
        self._model = k.get("model")
        self._text, self._stop = _claude_answer(kind, k)
        self._parts = _stream_parts(self._text) if self._text else ()
        self._blocks = _lookup_round(kind, k)
        if self._blocks is not None:
            self._parts = [b.text for b in self._blocks if b.type == "text"]
            self._stop = "tool_use" if any(b.type == "tool_use" for b in self._blocks) else "end_turn"

    async def __aenter__(self):
        if self._error:  # like the real SDK, the request (and so its failure) happens on entering
            raise self._error
        return self

    async def __aexit__(self, *exc):
        return False

    @property
    def text_stream(self):
        async def gen():
            delay = _stream_delay(self._kind)
            for part in self._parts:
                if delay:
                    await asyncio.sleep(delay)
                yield part
                if self._kind == "fail_mid_stream":
                    raise FakeAPIError(503, None, "The service is unavailable")
        return gen()

    async def __aiter__(self):
        self.current_message_snapshot = _claude_message("", None, self._model, tokens_out=1)
        yield _ns(type="message_start", message=self.current_message_snapshot)
        text = ""
        async for part in self.text_stream:
            text += part
            self.current_message_snapshot = _claude_message(text, None, self._model, tokens_out=1)
            yield _ns(type="text", text=part)
        self.current_message_snapshot = await self.get_final_message()

    async def get_final_message(self):
        return _claude_message(self._text, self._stop, self._model, self._blocks)


class _FakeClaudeMessages:
    async def create(self, **k):
        LAST_KWARGS["claude"] = dict(k)
        CLAUDE_REQUESTS.append(dict(k))
        kind = _begin("claude", "beta.messages.create", k.get("model"), has_image=_claude_has_image(k))
        text, stop = _claude_answer(kind, k)
        return _claude_message(text, stop, k.get("model"))

    def stream(self, **k):
        LAST_KWARGS["claude"] = dict(k)
        CLAUDE_REQUESTS.append(dict(k))
        try:
            kind = _begin("claude", "beta.messages.stream", k.get("model"), streaming=True)
        except Exception as e:  # noqa: BLE001
            return _FakeClaudeStream(None, k, error=e)
        return _FakeClaudeStream(kind, k)


class FakeAsyncAnthropic:
    def __init__(self, *a, **k):
        self.init_kwargs = dict(k)
        self.beta = _ns(messages=_FakeClaudeMessages())
        self.messages = _Raiser("claude.messages")


class StubAsyncAnthropic:
    def __init__(self, *a, **k):
        self.beta = _Raiser("claude.beta")
        self.messages = _Raiser("claude.messages")


anthropic.AsyncAnthropic = FakeAsyncAnthropic if FAKE_AI else StubAsyncAnthropic
anthropic.Anthropic = StubAsyncAnthropic

try:
    import langchain_openai

    class _StubEmb:
        def __init__(self, *a, **k):
            pass

        @staticmethod
        def _vec(text):
            import hashlib
            h = hashlib.sha256(str(text).encode()).digest()
            return [b / 255.0 for b in h]

        def embed_documents(self, texts, *a, **k):
            if not FAKE_AI:
                record("ai_call", target="langchain.embed_documents")
                raise AIStubError("embeddings stubbed")
            return [self._vec(t) for t in texts]

        def embed_query(self, text, *a, **k):
            if not FAKE_AI:
                raise AIStubError("embeddings stubbed")
            return self._vec(text)

        async def aembed_documents(self, texts, *a, **k):
            return self.embed_documents(texts)

        async def aembed_query(self, text, *a, **k):
            return self.embed_query(text)

    langchain_openai.OpenAIEmbeddings = _StubEmb
    langchain_openai.ChatOpenAI = StubAsyncOpenAI
except Exception:
    pass

# ---- 3. SMTP ----
import smtplib


def _checks_certificate(context):
    import ssl as _ssl
    return (isinstance(context, _ssl.SSLContext) and context.verify_mode == _ssl.CERT_REQUIRED
            and context.check_hostname)


class StubSMTP:
    """Records each message sent as an `smtp` outbox line: `args` (To, Subject and the body) plus how it was sent --
    host, port, ssl, starttls, login_user, password_set, timeout and tls_verify (an SSL context that checks the
    certificate and host name was given to SMTP_SSL or starttls). The password itself is never recorded."""
    SSL = False

    def __init__(self, host="", port=0, *a, **k):
        self._host, self._port, self._timeout = host, port, k.get("timeout")
        self._starttls, self._login_user, self._password_set = False, None, False
        self._tls_verify = self.SSL and _checks_certificate(k.get("context"))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, *a, **k):
        self._starttls = True
        self._tls_verify = _checks_certificate(k.get("context"))
        return (220, b"ok")

    def login(self, user, password, *a, **k):
        self._login_user, self._password_set = user, bool(password)
        return (235, b"ok")

    def __getattr__(self, name):
        def f(*a, **k):
            if name in ("send_message", "sendmail"):
                parts = []
                for x in a:
                    if hasattr(x, "get_body"):
                        body = x.get_body(preferencelist=("plain", "html"))
                        parts.append(f"To: {x['To']} Subject: {x['Subject']} " + (body.get_content() if body else ""))
                    else:
                        parts.append(str(x)[:20000])
                record("smtp", method=name, args=parts, host=self._host, port=self._port, ssl=self.SSL,
                       starttls=self._starttls, login_user=self._login_user, password_set=self._password_set,
                       timeout=self._timeout, tls_verify=self._tls_verify)
            return (250, b"ok")
        return f


class StubSMTP_SSL(StubSMTP):
    SSL = True


smtplib.SMTP = StubSMTP
smtplib.SMTP_SSL = StubSMTP_SSL

# ---- 4. Firebase messaging ----
try:
    from firebase_admin import messaging

    def _send(msg, *a, **k):
        record("fcm_send", token=getattr(msg, "token", None),
               title=getattr(getattr(msg, "notification", None), "title", None))
        return "stub-message-id"

    class _BatchResp:
        def __init__(self, n):
            self.success_count = n
            self.failure_count = 0
            self.responses = []

    def _send_multi(msg, *a, **k):
        toks = getattr(msg, "tokens", []) or []
        record("fcm_multicast", n=len(toks))
        return _BatchResp(len(toks))

    def _send_each(msgs, *a, **k):
        for m in msgs:
            _send(m)
        return _BatchResp(len(msgs))

    messaging.send = _send
    messaging.send_each = _send_each
    messaging.send_each_for_multicast = _send_multi
    messaging.send_multicast = _send_multi
except Exception:
    pass

if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

# ---- 5. Telegram alerts ----
# Every message is recorded as {"kind": "telegram", "chat_id", "text"} (never the token). set_telegram_failure(True)
# makes the recorder raise an error whose text holds the token, as an HTTP error naming the address would, so a test
# can check the token is scrubbed; the flag is a file, so it also steers a separately running server.
TELEGRAM_FAIL = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".data", "telegram_fail.json")
import telegram_alerts  # noqa: E402 - standard library only, safe to import this early

REAL_TELEGRAM_POST = telegram_alerts._post  # for in-process checks against a local fake server, never Telegram
telegram_alerts.API_BASE = "http://127.0.0.1:9"  # belt and braces: a dead local port


def _telegram_failing():
    try:
        with open(TELEGRAM_FAIL, encoding="utf-8") as f:
            return bool(json.load(f).get("on"))
    except (OSError, ValueError, AttributeError):
        return False


def _record_telegram(token, chat_id, text):
    if _telegram_failing():
        raise OSError(f"HTTP Error 401: Unauthorized for {telegram_alerts.API_BASE}/bot{token}/sendMessage")
    record("telegram", chat_id=chat_id, text=text)


telegram_alerts._post = _record_telegram


def set_telegram_failure(on: bool) -> None:
    """While on, every Telegram send fails with an error whose text holds the token (in this process and the stub's)."""
    _write_json_atomic(TELEGRAM_FAIL, {"on": bool(on)})


def clear_telegram_failure() -> None:
    try:
        os.remove(TELEGRAM_FAIL)
    except FileNotFoundError:
        pass


def patch_loaded_modules():
    """Patch names that backend modules imported by value (from x import y)."""
    import firebase_service

    def fake_init():
        record("firebase_init")

    # A token starting with "dead-" is one Firebase reports as unregistered: the fakes return it in "unregistered".
    def _result(tokens):
        dead = [t for t in tokens if str(t).startswith("dead-")]
        return {"success": len(tokens) - len(dead), "failure": len(dead), "unregistered": dead}

    def fake_send_push(*a, **k):
        """send_push(tokens, title, body, data): one fcm_send line per token (title None: a data-only message)."""
        names = ("tokens", "title", "body", "data")
        args = dict(zip(names, a)) | k
        tokens = list(args.get("tokens") or [])
        for token in tokens:
            record("fcm_send", token=token, fcm_token=token, title=args.get("title"), body=args.get("body"),
                   data=args.get("data"))
        return _result(tokens)

    def fake_send_multi(*a, **k):
        tokens = list(k.get("fcm_tokens", a[0] if a else []) or [])
        record("fcm_multicast", n=len(tokens), title=k.get("title", a[1] if len(a) > 1 else None), tokens=tokens)
        return _result(tokens)

    async def _hold_for_key(key):
        """Holds here when the pause is armed for `key` (after letting `skip` matching calls pass), until it is released."""
        control = _read_pause()
        if not key or control.get("state") != "armed" or control.get("entry_id") != key:
            return
        if control.get("skip"):
            _write_json_atomic(PAUSE_CONTROL, {**control, "skip": control["skip"] - 1})
            return
        _write_json_atomic(PAUSE_CONTROL, {**control, "state": "paused"})
        waited = 0.0
        while _read_pause().get("state") == "paused" and waited < PAUSE_MAX_S:
            await asyncio.sleep(0.05)
            waited += 0.05

    # The pause point: transaction_routes calls it as moves.payer_move (through its `family_payments` alias of the
    # module), so wrapping the attribute on the module is seen by its lookup at call time.
    import moves
    if not getattr(moves.payer_move, "_e2e_pause", False):
        real_payer_move = moves.payer_move

        async def paused_payer_move(book, entry):
            result = await real_payer_move(book, entry)
            await _hold_for_key(entry.get("_id"))
            return result

        paused_payer_move._e2e_pause = True
        moves.payer_move = paused_payer_move

    # The same hold for the account checks an entry write makes before its lock (create, batch create, edit): the next
    # call of accounts.entries.for_create / for_update that names the armed id (arm_pause(account_id)) holds after its
    # check passed. The routes call them as entry_accounts.for_create / for_update, so wrapping the module attribute works.
    # A hold is by key and the pause file is shared, so the re-check under the lock can be held too: with
    # arm_pause(account_id, skip=1) the first call (before the lock) passes and the second (the re-check) holds.
    from accounts import entries as entry_accounts

    if not getattr(entry_accounts.for_create, "_e2e_pause", False):
        real_for_create, real_for_update = entry_accounts.for_create, entry_accounts.for_update

        async def paused_for_create(book, account_id, currency, own_account=False):
            result = await real_for_create(book, account_id, currency, own_account)
            await _hold_for_key(account_id)
            return result

        async def paused_for_update(book, entry, account_id, currency):
            result = await real_for_update(book, entry, account_id, currency)
            await _hold_for_key(account_id)
            return result

        paused_for_create._e2e_pause = paused_for_update._e2e_pause = True
        entry_accounts.for_create, entry_accounts.for_update = paused_for_create, paused_for_update

    # More holds, each after the check named: the set-balance route's account read (accounts.service._reachable, keyed by
    # the account id), a repeat's copy after its account check (recurring_transaction_service._repeat_account, keyed by the
    # repeat id) and a paid repeat's copy after repeat_payer read the payer's account (keyed by the repeat id).
    from accounts import service as account_service
    import recurring_transaction_service as repeat_service

    if not getattr(account_service._reachable, "_e2e_pause", False):
        real_reachable = account_service._reachable

        async def paused_reachable(user, account_id):
            result = await real_reachable(user, account_id)
            await _hold_for_key(account_id)
            return result

        paused_reachable._e2e_pause = True
        account_service._reachable = paused_reachable

    # The ownership check of archive / restore / delete (keyed by the account id): held after it passed, before the lock.
    if not getattr(account_service._own, "_e2e_pause", False):
        real_own = account_service._own

        async def paused_own(user, account_id):
            result = await real_own(user, account_id)
            await _hold_for_key(account_id)
            return result

        paused_own._e2e_pause = True
        account_service._own = paused_own

    if not getattr(repeat_service._repeat_account, "_e2e_pause", False):
        real_repeat_account, real_repeat_payer = repeat_service._repeat_account, moves.repeat_payer

        async def paused_repeat_account(repeat):
            result = await real_repeat_account(repeat)
            await _hold_for_key(repeat.get("_id"))
            return result

        async def paused_repeat_payer(repeat):
            result = await real_repeat_payer(repeat)
            await _hold_for_key(repeat.get("_id"))
            return result

        paused_repeat_account._e2e_pause = paused_repeat_payer._e2e_pause = True
        repeat_service._repeat_account, moves.repeat_payer = paused_repeat_account, paused_repeat_payer

    for mod in list(sys.modules.values()):
        f = getattr(mod, "__file__", "") or ""
        if not f.startswith(BACKEND):
            continue
        for name, fn in (("initialize_firebase", fake_init), ("send_push", fake_send_push),
                         ("send_fcm_to_multiple", fake_send_multi)):
            if hasattr(mod, name):
                setattr(mod, name, fn)


async def run_local_job(job_id, subject_id):
    """Run the local-time job `job_id` (local_jobs.LOCAL_JOBS) for one person or book now, on the subject's today in its
    zone, without claiming the day: what the 15-minute tick does for that subject, on demand. Returns the handler's
    result."""
    import local_jobs
    from tz_utils import local_today
    from user_zones import book_zone, person_zone
    patch_loaded_modules()
    job = next(j for j in local_jobs.LOCAL_JOBS if j.id == job_id)
    tz = await (person_zone(subject_id) if job.subject == "person" else book_zone(subject_id))
    return await job.handler(subject_id, local_today(tz), tz)


# ---- the calendar ----
# From AUDIO_RETIRED_FROM the OpenAI client asks gpt-transcribe where a setting still names whisper-1. The tests of the
# older models must mean the same on any day, so here that day never comes; test_ai_providers checks the switch itself.
def _keep_older_audio_models():
    from ai_providers import features
    global AUDIO_RETIRED_FROM
    AUDIO_RETIRED_FROM = features.OPENAI_AUDIO_RETIRED_FROM
    features.OPENAI_AUDIO_RETIRED_FROM = AUDIO_RETIRED_FROM.replace(year=9999)


AUDIO_RETIRED_FROM = None
_keep_older_audio_models()
