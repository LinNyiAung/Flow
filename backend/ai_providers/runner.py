"""Run one AI feature call through its chain of providers: fall back, cool off, track usage, record status.

run() makes one request (with a feature-specific `call`) and returns a RunResult. run_stream() streams text
chunks and ends with one RunResult; it can move to the next provider only until the first non-empty chunk
has been yielded, after which any error propagates to the caller.

Usage rows: one per billed answer: "used" for the answer returned, "rejected" for a billed answer that was unusable
(the next target was then tried), "cancelled" for a stream cut short after text went out. Attempts that failed with
an error (HTTP error, timeout) were not billed and record nothing. An answer with look-ups has one row per provider
request that started, also when it is cut short before any text went out.
"""
import asyncio
import contextvars
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import aclosing
from dataclasses import dataclass, replace
from typing import Generic, TypeVar

from ai_usage_models import AIProviderType
from ai_usage_service import track_ai_usage

from . import health
from .clients.base import ProviderClient, get_client, request_timeout
from .errors import AllProvidersFailed, ProviderFailure, UnusableAnswer, classify, redact
from .features import CLAUDE_EFFORT, FEATURES
from .settings import chain
from .types import Completion, LookupRound, Prompt, RequestInProgress, Target

T = TypeVar("T")
logger = logging.getLogger(__name__)

# What run_stream() sends: one prompt for every target, or a function that makes the prompt for the target tried.
PromptFor = Prompt | Callable[[Target], Awaitable[Prompt]]
PromptMaker = Callable[[], Awaitable[Prompt]]

BACKGROUND_ATTEMPTS = 3       # background jobs retry a rate-limited target before moving on
BACKGROUND_BACKOFF = 5        # seconds; doubled each retry (5, 10)


@dataclass
class RunResult(Generic[T]):
    value: T
    target: Target
    fallback_from: str | None   # the first provider that failed before this one answered
    completion: Completion


def _configured(provider: str) -> bool:
    return get_client(provider).configured()


def _targets(feature: str) -> Iterator[Target]:
    """The feature's chain without cooling targets; if every target is cooling, the whole chain in order.

    A target whose provider has no API key never counts as available: otherwise an unconfigured main would be
    the only "available" target and a cooling backup would be skipped instead of tried. Unconfigured targets are
    still yielded in their place, so the caller records them as not_configured (and as fallback_from).
    Availability is checked again as each target comes up (R11): a provider-wide failure earlier in this
    request (billing, auth...) skips the later targets of that provider. Not when everything was cooling.
    """
    targets = chain(feature, configured=_configured)
    available = [t for t in targets if _configured(t.provider) and health.is_available(t)]
    if not available:
        yield from targets
        return
    for t in targets:
        if not _configured(t.provider) or health.is_available(t):
            yield t


def _with_second_tries(targets: Iterator[Target], again: list[PromptMaker]) -> Iterator[tuple[Target, PromptMaker | None]]:
    """The targets, each followed by itself when its first try left in `again` what makes the prompt for a second one."""
    for t in targets:
        yield t, None
        if again:
            yield t, again.pop()


def _effort(feature: str, t: Target) -> str | None:
    return CLAUDE_EFFORT.get(feature) if t.provider == "claude" else None


def default_call(prompt: Prompt, feature: str) -> Callable[[ProviderClient, Target], Awaitable[Completion]]:
    """A `call` for run() that sends `prompt` with client.complete (plus the feature's effort on Claude, and the
    feature's per-request timeout: 300 s for the insight jobs, 60 s otherwise)."""
    async def call(client: ProviderClient, t: Target) -> Completion:
        return await client.complete(t.model, prompt, effort=_effort(feature, t), timeout=request_timeout(feature))
    return call


def _not_configured(t: Target) -> ProviderFailure:
    return ProviderFailure(t.provider, t.model, "not_configured", "no API key")


def _unusable(t: Target, e: UnusableAnswer) -> ProviderFailure:
    reason = str(e)
    return ProviderFailure(t.provider, t.model, "refusal" if reason == "refusal" else "unusable",
                           redact(reason or "unusable answer"))


def _check_answer(c: Completion, allow_empty: bool = False) -> None:
    """Raise UnusableAnswer for a refusal, a filtered answer or an empty one (an empty "stop" answer is fine with allow_empty)."""
    if c.finish == "refusal":
        raise UnusableAnswer("refusal")
    if c.finish == "filtered":
        raise UnusableAnswer("filtered")
    if not (c.text or "").strip() and not (allow_empty and c.finish == "stop"):
        raise UnusableAnswer("empty")


async def _record_failure(f: ProviderFailure) -> None:
    health.mark_failure(f)
    await health.persist_failure(f)


def _fallback_from(failures: list[ProviderFailure]) -> str | None:
    return failures[0].provider if failures else None


def _billed(c: Completion | None) -> bool:
    return c is not None and (c.input_tokens > 0 or c.output_tokens > 0 or c.audio_seconds is not None
                              or any(_billed(r) for r in c.requests))


def _combined(requests: list[Completion], text: str = "") -> Completion | None:
    """One Completion for the provider requests an answer took, oldest first: their summed usage, the last one's
    finish and model. A single request stays as it is; None without any."""
    if not requests:
        return None
    last = requests[-1]
    if len(requests) == 1:
        return replace(last, text=text)
    return Completion(text, sum(r.input_tokens for r in requests), sum(r.output_tokens for r in requests), last.finish,
                      served_model=last.served_model,
                      cached_input_tokens=sum(r.cached_input_tokens for r in requests),
                      cache_write_tokens=sum(r.cache_write_tokens for r in requests),
                      estimated=any(r.estimated for r in requests), requests=tuple(requests))


def _rows(c: Completion, outcome: str) -> list[tuple[Completion, str]]:
    """The usage rows of an answer: one per provider request. An answer made of several requests (c.requests, e.g.
    the translation's cut-off retry) gives one row per request: when the answer is used, each request keeps its own
    outcome (a request whose text was not used is "rejected"); otherwise every request gets `outcome`."""
    if not c.requests:
        return [(c, outcome)]
    return [(r, (r.outcome or outcome) if outcome == "used" else outcome) for r in c.requests if _billed(r)]


async def _track(feature: str, user_id: str | None, book_id: str | None, t: Target, c: Completion,
                 fallback_from: str | None, outcome: str, unowned: bool = False) -> None:
    """The usage rows for this answer, recorded on the person (user_id) or a family book (book_id); nothing without
    either, unless `unowned` (the admin panel's Try it): then with both NULL.

    `fallback_from` marks a backup's answer, and the backups' answers are counted by it (sql.ai_usage.backup_answer_counts):
    of an answer's requests only the last one that wasn't rejected carries it, the one that gave the answer. Rejected
    ones aren't counted and keep it."""
    if not (user_id or book_id or unowned):
        return
    rows = _rows(c, outcome)
    answered = max((i for i, (_, o) in enumerate(rows) if o != "rejected"), default=None)
    for i, (r, row_outcome) in enumerate(rows):
        await track_ai_usage(user_id, FEATURES[feature].usage_type, AIProviderType(t.provider), t.model,
                             r.input_tokens, r.output_tokens, r.input_tokens + r.output_tokens,
                             fallback_from=fallback_from if i == answered or row_outcome == "rejected" else None,
                             audio_seconds=r.audio_seconds,
                             audio_input_tokens=r.audio_input_tokens, cached_input_tokens=r.cached_input_tokens,
                             cache_write_tokens=r.cache_write_tokens, served_model=r.served_model,
                             cost_estimated=r.estimated, outcome=row_outcome, book_id=book_id, unowned=unowned)


# Usage writes run as tasks so a cancelled request still completes them (the caller awaits them shielded, or, on the
# GeneratorExit / CancelledError path, not at all). The set keeps a strong reference until each task is done (the
# event loop keeps only weak ones).
_usage_writes: set[asyncio.Task] = set()


def pending_usage_writes() -> list[asyncio.Task]:
    """The usage writes still running (tests await them)."""
    return list(_usage_writes)


def _spawn_write(coro) -> asyncio.Task:
    """Run a usage write as its own task, in a fresh context: it uses its own connection, never the caller's
    transaction() (which may be gone by the time a cancelled caller's write runs)."""
    task = asyncio.get_running_loop().create_task(coro, context=contextvars.Context())
    _usage_writes.add(task)
    task.add_done_callback(_usage_writes.discard)
    return task


async def _record(feature: str, user_id: str | None, book_id: str | None, t: Target, c: Completion,
                  fallback_from: str | None, outcome: str, unowned: bool = False) -> None:
    """Write the usage rows of this answer. If the caller is cancelled meanwhile the write still completes (shielded
    task), so a billed answer is recorded exactly once."""
    if user_id or book_id or unowned:
        await asyncio.shield(_spawn_write(_track(feature, user_id, book_id, t, c, fallback_from, outcome, unowned)))


async def _rejected(feature: str, user_id: str | None, book_id: str | None, t: Target, c: Completion | None,
                    failures: list[ProviderFailure], unowned: bool = False) -> None:
    """An answer that was billed but not used (refused, filtered, empty, unparseable): record what it cost, with
    the fallback_from of that attempt. No row when the answer carries no usage. Health is not touched."""
    if _billed(c):
        await _record(feature, user_id, book_id, t, c, _fallback_from(failures), "rejected", unowned)


def _billed_before_error(e: BaseException) -> Completion | None:
    """What a `call` was billed for before it failed with this error (it sets `billed_usage`; see errors.py)."""
    c = getattr(e, "billed_usage", None)
    return c if isinstance(c, Completion) else None


def _cut_short(prompt: Prompt, text: str, final: Completion | None) -> Completion:
    """The usage of a stream without look-ups that was cut short after `text` went out: the provider's when it already
    reported it, else estimated: the prompt's characters // 4 in, the characters yielded // 4 out."""
    if _billed(final) and not final.estimated:
        return final
    return Completion(text, (len(prompt.system) + len(prompt.user)) // 4, len(text) // 4, "stop",
                      served_model=final.served_model if final else None, estimated=True)


def _record_cancelled(feature: str, user_id: str | None, book_id: str | None, t: Target, requests: list[Completion],
                      failures: list[ProviderFailure]) -> None:
    """A stream that ended early (closed by its consumer, cancelled, or a provider error after text went out): the
    provider billed these requests, so schedule one usage row for each (outcome "cancelled"); none, nothing to do.
    Never awaits: this runs on the GeneratorExit / CancelledError path."""
    c = _combined(requests)
    if c is None or not (user_id or book_id):
        return
    try:
        _spawn_write(_track(feature, user_id, book_id, t, c, _fallback_from(failures), "cancelled"))
    except RuntimeError:  # no running loop (a generator finalised after the loop closed)
        logger.warning(f"Could not record the usage of a stream cut short ({t.provider}/{t.model})")


async def _succeeded(feature: str, user_id: str | None, book_id: str | None, t: Target, c: Completion,
                     failures: list[ProviderFailure], unowned: bool = False) -> str | None:
    """Clear the target's cool-off, record the usage and the success; returns fallback_from. Both writes run as
    shielded tasks: a request cancelled from here on (a client that leaves as the answer completes) still records
    the usage, once, and still saves the provider's last success."""
    health.mark_success(t)
    fallback_from = _fallback_from(failures)
    persist = _spawn_write(health.persist_success(t))
    await _record(feature, user_id, book_id, t, c, fallback_from, "used", unowned)
    await asyncio.shield(persist)
    return fallback_from


async def run(feature: str, *, user_id: str | None, book_id: str | None = None,
              call: Callable[[ProviderClient, Target], Awaitable[Completion]],
              parse: Callable[[Completion], T] = lambda c: c,
              background: bool = False, allow_empty: bool = False, unowned: bool = False) -> RunResult[T]:
    """Try each target of the feature's chain until one gives a usable answer.

    Provider failures (see errors.classify) cool the target off and move on; an UnusableAnswer (refusal,
    empty, filtered, or raised by `parse`) moves on without a cool-off; any other error is about the request
    itself and propagates at once. With background=True a rate-limited target is retried twice (5 s, 10 s)
    before moving on. With allow_empty=True an empty answer that finished normally is a valid answer (silence
    transcribes to ""); it is still tracked as usage. Raises AllProvidersFailed when every target failed.

    Whose usage it is: `user_id`, the person, or `book_id`, a family book (its insights, their translations and its
    AI-made budgets); at most one is set, and with neither nothing is recorded. `unowned=True` (the admin panel's
    Try it, which has no user and no book) records the usage with both NULL instead.
    """
    failures: list[ProviderFailure] = []
    for t in _targets(feature):
        client = get_client(t.provider)
        if not client.configured():
            failures.append(_not_configured(t))
            continue
        attempts = BACKGROUND_ATTEMPTS if background else 1
        for attempt in range(attempts):
            c = None
            try:
                c = await call(client, t)
                _check_answer(c, allow_empty)
                value = parse(c)  # may raise UnusableAnswer
            except UnusableAnswer as e:
                # billed even though unusable: the answer itself, or what a `call` passed with its UnusableAnswer
                await _rejected(feature, user_id, book_id, t, c if c is not None else e.completion, failures, unowned)
                failures.append(_unusable(t, e))
                break
            except Exception as e:
                # requests a `call` was billed for before this error (e.g. translation chunks): record them
                await _rejected(feature, user_id, book_id, t, _billed_before_error(e), failures, unowned)
                f = classify(e, t.provider, t.model)
                if f is None:
                    raise  # request-level: no fallback, no health change
                if background and f.kind == "rate_limit" and attempt < attempts - 1:
                    await asyncio.sleep(2 ** attempt * BACKGROUND_BACKOFF)
                    continue
                await _record_failure(f)
                failures.append(f)
                break
            else:
                fallback_from = await _succeeded(feature, user_id, book_id, t, c, failures, unowned)
                return RunResult(value, t, fallback_from, c)
    raise AllProvidersFailed(failures)


async def run_stream(feature: str, *, user_id: str | None, prompt: PromptFor,
                     book_id: str | None = None) -> AsyncIterator[str | LookupRound | RunResult[str]]:
    """Yield text chunks, then one RunResult whose value is the full text.

    `prompt` can be a function: it is asked for the prompt of each target tried, and its failure counts as that
    target's failure. With Prompt.lookups the client's LookupRounds are passed on as they come (they are not text: the
    next target can still be tried after them), and the result's completion has the sums of all its requests.

    Same chain and rules as run(), but the next target is tried only while nothing has been yielded:
    once the first non-empty chunk is out, any error propagates. A refusal or an empty answer before
    the first chunk counts as unusable and moves on (its usage is recorded as "rejected").
    A request with look-ups that fails before any text with an error of the request itself (the provider may refuse the
    tools) doesn't end the answer: the same target is asked once more, with Lookups.instead when that is given.
    A stream that ends early after text went out (closed by the consumer, cancelled, or a provider error)
    still records one usage row ("cancelled"; see _cut_short). With look-ups, every request that started has its row,
    text or not: "cancelled" when the consumer left or text went out, "rejected" when the next target is tried.
    `user_id` / `book_id`: as for run().
    """
    failures: list[ProviderFailure] = []
    again: list[PromptMaker] = []
    for t, instead in _with_second_tries(_targets(feature), again):
        client = get_client(t.provider)
        if not client.configured():
            failures.append(_not_configured(t))
            continue
        parts: list[str] = []
        final: Completion | None = None
        rounds: list[Completion] = []    # the finished requests that asked for look-ups
        in_progress: RequestInProgress | None = None   # with look-ups: the request after them

        def cut_short() -> list[Completion]:
            """The requests to record when the stream breaks or its consumer leaves."""
            if in_progress is None:
                return [_cut_short(p, "".join(parts), final)] if parts else []
            last = final or (in_progress.used() if in_progress.used else None)
            return [*rounds, last] if last else rounds
        try:
            p = await instead() if instead else prompt if isinstance(prompt, Prompt) else await prompt(t)
            kwargs = {"effort": _effort(feature, t)}
            if p.lookups is not None and client.supports_lookups:
                in_progress = kwargs["in_progress"] = RequestInProgress()
            async with aclosing(client.stream(t.model, p, **kwargs)) as items:
                async for item in items:
                    if isinstance(item, Completion):
                        final = item
                    elif isinstance(item, LookupRound):
                        rounds.append(item.spent)
                        in_progress.used = None  # that request is done; the next one hasn't started
                        yield item
                    elif item:
                        parts.append(item)
                        yield item
            if not parts:
                _check_answer(final or Completion("", 0, 0, "stop"))
        except UnusableAnswer as e:
            if parts:
                _record_cancelled(feature, user_id, book_id, t, cut_short(), failures)
                raise  # never stitch text from two providers together
            await _rejected(feature, user_id, book_id, t, _combined([*rounds, final] if final else rounds), failures)
            failures.append(_unusable(t, e))
            continue
        except Exception as e:
            f = classify(e, t.provider, t.model)
            if parts:
                _record_cancelled(feature, user_id, book_id, t, cut_short(), failures)
                # Too late to switch providers, but a provider failure still counts towards cool-off and status.
                if f is not None:
                    await _record_failure(f)
                raise
            await _rejected(feature, user_id, book_id, t, _combined(cut_short()), failures)
            if f is None:
                if instead is None and in_progress is not None and p.lookups.instead is not None:
                    logger.error(f"{t.provider}/{t.model} failed with look-ups, asking again without them: "
                                 f"{type(e).__name__}: {redact(str(e))}")
                    again.append(p.lookups.instead)
                    continue  # asked out there, not here: this error must not be in the chain of the next one
                raise
            await _record_failure(f)
            failures.append(f)
            continue
        except BaseException:
            # The consumer closed the stream (GeneratorExit) or the request was cancelled (CancelledError): still
            # record what the provider billed (see cut_short).
            _record_cancelled(feature, user_id, book_id, t, cut_short(), failures)
            raise
        text = "".join(parts)
        c = _combined([*rounds, final or Completion("", 0, 0, "stop")], text)
        fallback_from = await _succeeded(feature, user_id, book_id, t, c, failures)
        yield RunResult(text, t, fallback_from, c)
        return
    raise AllProvidersFailed(failures)
