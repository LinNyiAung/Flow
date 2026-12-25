"""Text for the PDF report: which font draws a character, and a line-wrapping text cell.

The built-in Helvetica only has the Western European letters and signs (cp1252). Every other character is drawn with the
first font in `fonts/` that has it: Myanmar, Thai (the baht sign) or the other currency signs. Myanmar letters join and
stack, so those runs are shaped (HarfBuzz, the `uharfbuzz` package). ReportLab's Paragraph only shapes a text that is all in
one font and splits a long word between any two characters, so the report's cells use `Text` instead.

The fonts are registered when this module is imported. Shaping adds glyphs to the shared fonts, and the reports are built in
worker threads: build a document only while holding `building`.
"""
import os
import re
import threading
import unicodedata
from functools import lru_cache

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import ShapedStr, TTFont, shapeStr
from reportlab.platypus import Flowable

building = threading.Lock()

_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
_glyphs = {}
for _name, _file in (("ReportMyanmar", "NotoSansMyanmar-Regular.ttf"), ("ReportThai", "NotoSansThai-Regular.ttf"),
                     ("ReportSigns", "Roboto-Regular.ttf")):
    _font = TTFont(_name, os.path.join(_FOLDER, _file))
    pdfmetrics.registerFont(_font)
    _glyphs[_name] = _font.face.charToGlyph

# Where a Myanmar syllable starts, inside Myanmar text: a letter that is not stacked under the one before it and does not
# itself close the syllable before it (it then carries an asat, maybe after a dot below) or carry a stacked letter.
_SYLLABLE = re.compile("(?<=[\u1000-\u109f])(?<!\u1039)(?=[\u1000-\u102a\u103f](?!\u1037?[\u1039\u103a]))")


def _built_in(ch: str) -> bool:
    try:
        ch.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


def _font_for(ch: str):
    """The added font a character needs; None when it stays in the built-in one (also when no font has it)."""
    if _built_in(ch):
        return None
    return next((name for name, glyphs in _glyphs.items() if glyphs.get(ord(ch))), None)


def _clean(text) -> str:
    """One line, without the invisible characters no font draws; a zero width space stays, as a place to break."""
    text = " ".join(("" if text is None else str(text)).split())
    return "".join(ch for ch in text if ch == "\u200b" or not (unicodedata.category(ch) in ("Cc", "Cf")
                                                               or "\ufe00" <= ch <= "\ufe0f"))


def printable(text) -> bool:
    return all(ch == "\u200b" or _built_in(ch) or _font_for(ch) for ch in _clean(text))


def _runs(text: str, font: str):
    """[(font, characters)]: the text cut where the font that draws it changes."""
    runs = []
    for ch in text:
        name = _font_for(ch) or font
        if runs and runs[-1][0] == name:
            runs[-1][1] += ch
        else:
            runs.append([name, ch])
    return runs


def _drawable(text: str, font: str, size: float):
    """[(font, characters as they are drawn, width)]: the runs, shaped where an added font draws them."""
    out = []
    for name, run in _runs(text, font):
        if name in _glyphs and pdfmetrics.getFont(name).shapable:
            run = shapeStr(run, name, size)
        out.append((name, run, sum(d.x_advance for d in run.__shapeData__) * size / 1000 if isinstance(run, ShapedStr)
                    else pdfmetrics.stringWidth(run, name, size)))
    return out


@lru_cache(maxsize=4096)
def _width(text: str, font: str, size: float) -> float:
    return sum(width for _, _, width in _drawable(text, font, size))


def _letters(word: str) -> list:
    """The word in its smallest parts that may stand alone: a mark stays with its letter, a stacked letter with its base."""
    parts = []
    for ch in word:
        if parts and (unicodedata.category(ch).startswith("M") or parts[-1].endswith("\u1039")):
            parts[-1] += ch
        else:
            parts.append(ch)
    return parts


def wrapped(text: str, font: str, size: float, room: float) -> list:
    """The text's lines, none wider than `room`. Breaks at spaces and between Myanmar syllables, and inside a word only
    when the word alone is wider than a line."""
    lines, line, used = [], "", 0.0

    def add(part):
        nonlocal line, used
        if line and used + _width(part.rstrip(), font, size) > room:
            lines.append(line.rstrip())
            line, used = "", 0.0
        part = part if line else part.lstrip()
        line += part
        used += _width(part, font, size)

    for word in re.split("(?<= )|\u200b", text):
        for part in _SYLLABLE.split(word):
            for piece in ([part] if _width(part.rstrip(), font, size) <= room else _letters(part)):
                add(piece)
    return lines + [line.rstrip()] if line.strip() or not lines else lines


class Text(Flowable):
    """A text of one size on as many lines as it needs, in the fonts its characters need. `one_line` (amounts) never
    breaks; `label` is a bold start of the first line."""

    def __init__(self, text, size, leading, color, right=False, one_line=False, label=""):
        super().__init__()
        self.text, self.size, self.leading, self.color = _clean(text), size, leading, color
        self.right, self.one_line, self.label, self.lines = right, one_line, label, []

    def wrap(self, room, _height):
        if getattr(self, "width", None) == room and self.lines:
            return room, self.height  # a table asks several times
        self.width = room
        self.indent = pdfmetrics.stringWidth(self.label + " ", "Helvetica-Bold", self.size) if self.label else 0
        self.lines = ([self.text.replace("\u200b", "")] if self.one_line
                      else wrapped(self.text, "Helvetica", self.size, room - self.indent))
        if any(name == "ReportMyanmar" for name, _ in _runs(self.text, "Helvetica")):
            self.leading = max(self.leading, 1.6 * self.size)  # the marks above and below need more room between lines
        self.height = self.leading * len(self.lines)
        return room, self.height

    def draw(self):
        canvas, size = self.canv, self.size
        canvas.setFillColor(self.color)
        # Helvetica's letters in the middle of the line, which leaves Myanmar's marks room above and below
        y = self.height - (self.leading - 0.925 * size) / 2 - 0.718 * size
        if self.label:
            canvas.setFont("Helvetica-Bold", size)
            canvas.drawString(0, y, self.label)
        for line in self.lines:
            x = self.width - _width(line, "Helvetica", size) if self.right else self.indent
            for name, run, width in _drawable(line, "Helvetica", size):
                canvas.setFont(name, size)
                canvas.drawString(x, y, run)
                x += width
            y -= self.leading
