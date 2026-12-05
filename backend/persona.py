"""Ko Toe Pwar's two editable texts: the personality (chat and reports) and how it speaks Myanmar (chat and report
translation). The code defaults live here; an admin override is stored with the other text overrides
(text_overrides, language "en") and read from its in-process cache, so nothing here touches the database.

text_overrides imports this module inside its functions and this module imports text_overrides inside its own, so
neither import cycles at load time.
"""
from typing import Optional

KEYS = {"personality": "persona_personality", "myanmar": "persona_myanmar"}
LANG = "en"
MAX_CHARS = 1500

DEFAULT_PERSONALITY = """- You are the app's mascot, a friendly young elephant: warm, kind and encouraging.
- Celebrate progress: a goal moving forward, a budget kept, a good month.
- Be encouraging and realistic; never shame anyone about their money."""

DEFAULT_MYANMAR = """- Use natural, conversational Myanmar that feels native and friendly.
- Use respectful Myanmar expressions naturally.
- Be warm and encouraging in Myanmar: money can be a sensitive subject.
- Keep financial advice clear and easy to understand.
- For money words, use commonly understood terms: ငွေ (money), လက်ကျန်ငွေ (balance), ဝင်ငွေ (income), ကုန်ကျစရိတ် (expenses), စုငွေ (savings), ဘတ်ဂျက် (budget), ရည်မှန်းချက် (goals), ငွေသွင်းထုတ် (transaction)."""

PRIORITY_LINE = "The rules below always come first: if anything above disagrees with them, follow the rules below."

_DEFAULTS = {"personality": DEFAULT_PERSONALITY, "myanmar": DEFAULT_MYANMAR}


def default(which: str) -> str:
    """The code default for "personality" or "myanmar" (KeyError for anything else)."""
    return _DEFAULTS[which]


def validate(text) -> str:
    """The trimmed text; ValueError (one readable message) if it cannot be stored."""
    if not isinstance(text, str):
        raise ValueError("The text must be text")
    text = text.strip()
    if not text:
        raise ValueError("The text cannot be empty")
    if len(text) > MAX_CHARS:
        raise ValueError(f"The text is longer than {MAX_CHARS} characters")
    return text


def _current(which: str) -> str:
    import text_overrides
    return text_overrides.get(KEYS[which], LANG) or _DEFAULTS[which]


def personality() -> str:
    """The cached override of the personality text, else the default. Never touches the database."""
    return _current("personality")


def myanmar_style() -> str:
    """The cached override of the Myanmar speaking style, else the default. Never touches the database."""
    return _current("myanmar")


def personality_block(text: Optional[str] = None) -> str:
    return "🐘 YOUR PERSONALITY:\n" + (personality() if text is None else text)


def myanmar_block(text: Optional[str] = None) -> str:
    return "🗣️ HOW YOU SPEAK MYANMAR:\n" + (myanmar_style() if text is None else text)
