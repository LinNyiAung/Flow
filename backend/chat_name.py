"""The user's own name in a chat answer. The AI never spells it: small models write "Lin" in Myanmar letters, wrongly,
and put ဦး or ကို before it. It gets a marker instead, and the marker becomes the name, exactly as typed, on the way out.

Pure: no database, no network."""
import re
from typing import Optional

MARKER = "[NAME]"
# Titles a model puts straight before the name; the app doesn't know the person's gender or age.
_TITLES = ("ဦး", "ဒေါ်", "ကို", "မောင်", "မ", "Mr.", "Mr", "Mrs.", "Mrs", "Ms.", "Ms")
_TITLED = re.compile(rf"(?:(?<![^\s*_(]){'(?:' + '|'.join(re.escape(t) for t in _TITLES) + ')'}\s?)?{re.escape(MARKER)}",
                     re.IGNORECASE)
# What an unfinished marker, with or without a title, can look like at the end of a chunk.
_WHOLE = tuple(s.lower() for s in (MARKER, *(t + gap + MARKER for t in _TITLES for gap in ("", " "))))
_LONGEST = max(len(s) for s in _WHOLE)


def clean(name: Optional[str]) -> str:
    """The name on one line, "" when there is none."""
    return " ".join((name or "").split())


def hide(text: str, name: Optional[str]) -> str:
    """`text` with the name as the marker, where it stands as a name of its own ("Su" is not in "Sunday")."""
    name = clean(name)
    if not name or not text:
        return text
    return re.sub(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", MARKER, text)


class NameFiller:
    """Puts the name in the place of the marker in text that arrives in pieces. feed() gives what can be shown now: the
    end of a piece that may be the start of a marker (or of a title before one) waits for the next piece or finish()."""

    def __init__(self, name: Optional[str]):
        self._name = clean(name)
        self._held = ""
        self._before = ""  # the last character already given out: a title only counts at the start of a word

    def _waiting(self, text: str) -> int:
        """How many characters at the end may still become a marker."""
        low = text.lower()
        for n in range(min(len(low), _LONGEST - 1), 0, -1):
            if any(whole.startswith(low[-n:]) for whole in _WHOLE):
                return n
        return 0

    def _give(self, text: str) -> str:
        if not text:
            return ""
        filled = _TITLED.sub(lambda _: self._name, self._before + text)[len(self._before):]
        self._before = text[-1]
        return filled

    def feed(self, piece: str) -> str:
        text = self._held + piece
        keep = self._waiting(text)
        self._held = text[len(text) - keep:] if keep else ""
        return self._give(text[:len(text) - keep] if keep else text)

    def finish(self) -> str:
        text, self._held = self._held, ""
        return self._give(text)
