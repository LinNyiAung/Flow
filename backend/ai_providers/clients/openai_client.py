"""OpenAI: chat completions (text, images, JSON mode, streaming) and speech to text.

SDK errors are deliberately not caught here: the runner classifies them.
"""
import base64
import io
import logging
import os
import wave
from typing import AsyncIterator

import openai

from ..features import current_audio_model, is_openai_audio_model
from ..types import Completion, Prompt
from .base import DEFAULT_TIMEOUT

logger = logging.getLogger(__name__)

_FINISH = {"length": "length", "content_filter": "filtered"}

# The SDK defaults are 600 s and 2 retries: a hung provider now costs about 60 s per attempt, with one retry.
# See base.py for what the timeout bounds.
TIMEOUT = DEFAULT_TIMEOUT  # seconds
MAX_RETRIES = 1


def map_finish(raw) -> str:
    return _FINISH.get(raw, "stop")


def _messages(prompt: Prompt) -> list[dict]:
    user: str | list = prompt.user
    if prompt.image:
        b64 = base64.b64encode(prompt.image).decode("ascii")
        mime = prompt.image_mime or "image/jpeg"
        user = [{"type": "text", "text": prompt.user},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]
    messages = [{"role": "system", "content": prompt.system}] if prompt.system else []
    return messages + [{"role": "user", "content": user}]


def _with_usage(text: str, finish: str, usage, served: str | None, prompt: Prompt) -> Completion:
    """A Completion from CompletionUsage: prompt_tokens (which include prompt_tokens_details.cached_tokens) and
    completion_tokens; len // 4 of the prompt text and the answer (marked estimated) when the response has none."""
    if usage is None:
        return Completion(text, (len(prompt.system) + len(prompt.user)) // 4, len(text) // 4, finish,
                          served_model=served, estimated=True)
    details = getattr(usage, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) if details is not None else 0
    return Completion(text, getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0,
                      finish, served_model=served, cached_input_tokens=cached if isinstance(cached, int) else 0)


def strict_compatible(schema) -> bool:
    """True when OpenAI's strict structured output can take `schema`: every object lists all its properties as
    required and sets additionalProperties false, all the way down (arrays' items included)."""
    if not isinstance(schema, dict):
        return True
    if schema.get("type") == "object":
        props = schema.get("properties") or {}
        if schema.get("additionalProperties") is not False or set(schema.get("required") or []) != set(props):
            return False
        return all(strict_compatible(p) for p in props.values())
    if schema.get("type") == "array":
        return strict_compatible(schema.get("items"))
    return True


# A verbose_json segment this likely to hold no speech is silence (OpenAI's own whisper uses 0.6).
NO_SPEECH_THRESHOLD = 0.6


def is_silence(response) -> bool:
    """True when a verbose_json transcription says every segment is probably silence (no_speech_prob >=
    NO_SPEECH_THRESHOLD): its text, if any, was made up. False without segments (other models, other formats)."""
    segments = getattr(response, "segments", None) or []
    probs = [getattr(s, "no_speech_prob", None) if not isinstance(s, dict) else s.get("no_speech_prob") for s in segments]
    probs = [p for p in probs if isinstance(p, (int, float))]
    return bool(probs) and all(p >= NO_SPEECH_THRESHOLD for p in probs)


def audio_seconds_of(response) -> float | None:
    """The transcribed audio's length from a transcription response: `usage` of type "duration" (whisper-1;
    openai.types.audio.Transcription.usage is UsageTokens | UsageDuration), else a verbose_json `duration`.
    None when the response carries neither (the gpt-4o*-transcribe models report token usage instead)."""
    usage = getattr(response, "usage", None)
    if usage is not None and getattr(usage, "type", None) == "duration":
        seconds = getattr(usage, "seconds", None)
        if isinstance(seconds, (int, float)):
            return float(seconds)
    duration = getattr(response, "duration", None)
    return float(duration) if isinstance(duration, (int, float)) else None


def transcription_tokens_of(response) -> tuple[int, int, int] | None:
    """(input, output, audio input) tokens from a transcription's `usage` of type "tokens" (UsageTokens:
    input_tokens, output_tokens, input_token_details.audio_tokens / text_tokens); None for any other usage. Without
    a breakdown the input counts as audio (the request sends the recording and no prompt)."""
    usage = getattr(response, "usage", None)
    if usage is None or getattr(usage, "type", None) != "tokens":
        return None
    tokens_in, tokens_out = getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)
    if not isinstance(tokens_in, int) or not isinstance(tokens_out, int):
        return None
    details = getattr(usage, "input_token_details", None)
    audio = getattr(details, "audio_tokens", None) if details is not None else None
    if not isinstance(audio, int):
        text_tokens = getattr(details, "text_tokens", None) if details is not None else None
        audio = tokens_in - text_tokens if isinstance(text_tokens, int) else tokens_in
    return tokens_in, tokens_out, max(0, min(audio, tokens_in))


def wav_seconds(audio: bytes) -> float | None:
    """The length of a PCM WAV recording, read from its header with the standard library; None for anything else
    (other containers need a decoder this backend does not have)."""
    if len(audio) < 12 or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        return None
    try:
        with wave.open(io.BytesIO(audio), "rb") as w:
            rate = w.getframerate()
            return w.getnframes() / rate if rate > 0 else None
    except (wave.Error, EOFError, ValueError):
        return None


def refuses_language(error: Exception) -> bool:
    """True when OpenAI turned a transcription down because of the language it was told: "The API rejects unsupported
    or incorrectly formatted language codes" (its speech-to-text guide), which doesn't list the codes."""
    return (getattr(error, "status_code", None) == 400
            and "language" in f"{getattr(error, 'param', None) or ''} {error}".lower())


def _silent_wav() -> bytes:
    """Half a second of silence: the smallest thing Whisper accepts for a ping."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 8000)
    return buf.getvalue()


class OpenAIClient:
    name = "openai"
    supports_lookups = False

    def __init__(self):
        self._sdk = None  # (api key, AsyncOpenAI); created lazily, rebuilt if the key changes

    def configured(self) -> bool:
        return bool(os.getenv("OPENAI_API_KEY"))

    def _client(self):
        key = os.getenv("OPENAI_API_KEY")
        if self._sdk is None or self._sdk[0] != key:
            self._sdk = (key, openai.AsyncOpenAI(api_key=key, timeout=TIMEOUT, max_retries=MAX_RETRIES))
        return self._sdk[1]

    def _kwargs(self, model: str, prompt: Prompt) -> dict:
        # max_completion_tokens, not the deprecated max_tokens: gpt-4o accepts both, reasoning models only this one.
        kwargs = {"model": model, "messages": _messages(prompt), "max_completion_tokens": prompt.max_tokens}
        if prompt.temperature is not None:
            kwargs["temperature"] = prompt.temperature
        if prompt.json_schema is not None:
            # Strict structured output: the answer must match the schema (verified live 2026-11-25 for the app's
            # entry, entry-list and budget schemas). A schema strict mode can't take is a request error with no
            # fallback, so one that doesn't qualify keeps the plain JSON mode.
            kwargs["response_format"] = (
                {"type": "json_schema", "json_schema": {"name": "answer", "schema": prompt.json_schema, "strict": True}}
                if strict_compatible(prompt.json_schema) else {"type": "json_object"})
        return kwargs

    async def complete(self, model: str, prompt: Prompt, *, effort: str | None = None,
                       timeout: int | None = None) -> Completion:
        kwargs = self._kwargs(model, prompt)
        if timeout is not None:
            kwargs["timeout"] = timeout  # seconds, this request only (the SDK's per-request override)
        r = await self._client().chat.completions.create(**kwargs)
        choice = r.choices[0] if r.choices else None
        text = (choice.message.content or "") if choice else ""
        return _with_usage(text, map_finish(choice.finish_reason if choice else None), getattr(r, "usage", None),
                           getattr(r, "model", None), prompt)

    async def stream(self, model: str, prompt: Prompt, *, effort: str | None = None) -> AsyncIterator[str | Completion]:
        resp = await self._client().chat.completions.create(
            **self._kwargs(model, prompt), stream=True, stream_options={"include_usage": True})
        finish, usage, served = None, None, None
        parts: list[str] = []
        async for chunk in resp:
            if getattr(chunk, "usage", None) is not None:
                usage = chunk.usage
            served = getattr(chunk, "model", None) or served  # every chunk names the model (ChatCompletionChunk.model)
            for choice in chunk.choices or []:
                if choice.finish_reason:
                    finish = choice.finish_reason
                text = getattr(choice.delta, "content", None)
                if text:
                    parts.append(text)
                    yield text
        done = _with_usage("".join(parts), map_finish(finish), usage, served, prompt)
        done.text = ""
        yield done

    async def transcribe(self, model: str, audio: bytes, filename: str, language: str | None) -> Completion:
        asked, model = model, current_audio_model(model)
        kwargs = {"model": model, "file": (filename, audio)}
        name = model.strip().lower()
        if language and name.startswith("gpt-transcribe"):
            kwargs["languages"] = [language]  # this model takes a list, and refuses both fields together
        elif language:
            kwargs["language"] = language  # omitted -> auto-detect
        if name.startswith("whisper"):
            # verbose_json: each segment's no_speech_prob, so a silent recording can be told from speech (whisper is
            # known to "hear" words in silence). The gpt-4o*-transcribe models don't offer it.
            kwargs["response_format"] = "verbose_json"
        try:
            r = await self._client().audio.transcriptions.create(**kwargs)
        except Exception as e:  # noqa: BLE001 - anything else goes on to the runner
            if "languages" not in kwargs or not refuses_language(e):
                raise
            # Better heard without the hint than not at all.
            logger.warning("OpenAI %s refuses the language %r: asked again without it", model, language)
            del kwargs["languages"]
            r = await self._client().audio.transcriptions.create(**kwargs)
        text = "" if is_silence(r) else (r.text or "")
        # Priced by the model that answered, also when a retired one was asked for.
        served = getattr(r, "model", None) or (model if model != asked else None)
        tokens = transcription_tokens_of(r)
        if tokens is not None:  # gpt-4o*-transcribe: billed by tokens, reported exactly
            tokens_in, tokens_out, audio_tokens = tokens
            return Completion(text, tokens_in, tokens_out, "stop", served_model=served, audio_input_tokens=audio_tokens)
        # whisper-1 and gpt-transcribe: billed per minute of audio. The token columns stay an estimate.
        seconds = audio_seconds_of(r)
        if seconds is None:
            seconds = wav_seconds(audio)
        estimate = len(text) // 4
        return Completion(text, estimate, estimate, "stop", audio_seconds=seconds, served_model=served,
                          estimated=seconds is None)

    async def ping(self, model: str) -> None:
        if is_openai_audio_model(model):
            await self.transcribe(model, _silent_wav(), "ping.wav", None)
            return
        await self._client().chat.completions.create(
            model=model, messages=[{"role": "user", "content": "ping"}], max_completion_tokens=16)
