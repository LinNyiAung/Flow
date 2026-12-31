"""Plain data types shared by the AI provider package."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Target:
    """One provider and one model, e.g. Target("claude", "claude-sonnet-5-6")."""
    provider: str
    model: str


@dataclass(frozen=True)
class FeatureSetting:
    """The resolved setting for one feature: a main target plus its backups."""
    main: Target
    backups: tuple[Target, ...] | None   # None = default backups, () = "no backups"
    source: str                          # "panel" | "server" | "default"


@dataclass(frozen=True)
class ToolSpec:
    """A look-up the model may ask for. `schema` is the JSON schema of its input (an object)."""
    name: str
    description: str
    schema: dict


@dataclass(frozen=True)
class LookupCall:
    """One look-up the model asked for."""
    name: str
    input: dict


@dataclass
class Lookups:
    """What the model may look up while it answers. `run` gets a look-up's name and input and returns its answer and
    whether that answer is an error the model should correct."""
    specs: tuple[ToolSpec, ...]
    run: Callable[[str, dict], Awaitable[tuple[str, bool]]]
    max_rounds: int = 4   # after this many rounds of look-ups the model has to answer
    max_calls: int = 6    # look-ups in one round; the rest get an error
    # The prompt without look-ups to send when the provider refuses the request because of them (see runner.run_stream).
    # Its failure is ours: it must not raise what reads like a provider's error.
    instead: "Callable[[], Awaitable[Prompt]] | None" = None


@dataclass
class Prompt:
    system: str
    user: str
    image: bytes | None = None
    image_mime: str | None = None
    json_schema: dict | None = None
    max_tokens: int = 2000
    temperature: float | None = None   # sent to OpenAI and Gemini when set; never sent to Claude
    lookups: Lookups | None = None     # only for stream() of a client with supports_lookups; ignored everywhere else
    cache_system: bool = False         # mark the system prompt for caching (Claude only)


@dataclass
class Completion:
    """One answer and what it cost. Only the first four fields are required; the rest feed the cost estimate.

    input_tokens is every input token the provider billed: OpenAI's prompt_tokens and Gemini's prompt_token_count
    (both already include their cached tokens), Claude's input_tokens + cache reads + cache writes (Claude reports
    those separately). cached_input_tokens, cache_write_tokens and audio_input_tokens are parts of that total.
    """
    text: str
    input_tokens: int
    output_tokens: int
    finish: str   # "stop" | "length" | "filtered" | "refusal"
    audio_seconds: float | None = None   # length of the transcribed audio, when the provider reports it
    served_model: str | None = None      # the model the provider says answered (may differ from the one requested)
    cached_input_tokens: int = 0         # input tokens billed at the cached rate (Claude: cache reads)
    cache_write_tokens: int = 0          # Claude cache creation tokens
    audio_input_tokens: int = 0          # input tokens that were audio (priced at the audio input rate)
    estimated: bool = False              # tokens or duration estimated (len // 4 ...) rather than reported
    # An answer made of several provider requests (the translation's cut-off retry): each request, recorded as its
    # own usage row (so each is priced on its own, long-prompt rates included). The totals above are their sums.
    requests: tuple["Completion", ...] = ()
    outcome: str | None = None           # for one of `requests`: "rejected" when its text was not used


@dataclass(frozen=True)
class LookupRound:
    """Yielded by a stream just before it runs a round of look-ups: the ones it runs, and what the provider request
    that asked for them used (text "")."""
    calls: tuple[LookupCall, ...]
    spent: Completion


@dataclass
class RequestInProgress:
    """How the runner knows what a request with look-ups has used when it is cut short. The client sets `used` once the
    provider has started to answer; it gives the usage so far (text ""). The runner clears it at each LookupRound."""
    used: Callable[[], Completion] | None = None
