"""The PDF report's fonts. The built-in Helvetica only has the Western European letters and signs (cp1252), so a
character outside them, such as the baht sign, is drawn with the first font in `fonts/` that has it.

The fonts are registered when this module is imported: the reports are built in worker threads.
"""
import os
from xml.sax.saxutils import escape

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
_glyphs = {}
for _name, _file in (("ReportThai", "NotoSansThai-Regular.ttf"), ("ReportSigns", "Roboto-Regular.ttf")):
    _font = TTFont(_name, os.path.join(_FOLDER, _file))
    pdfmetrics.registerFont(_font)
    _glyphs[_name] = _font.face.charToGlyph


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


def printable(text: str) -> bool:
    return all(_built_in(ch) or _font_for(ch) for ch in text)


def markup(text) -> str:
    """The text as Paragraph markup on one line: &, < and > escaped, and each run in a font that has its characters."""
    runs = []  # [font, characters]
    for ch in " ".join(("" if text is None else str(text)).split()):
        font = _font_for(ch)
        if runs and runs[-1][0] == font:
            runs[-1][1] += ch
        else:
            runs.append([font, ch])
    return "".join(f'<font name="{font}">{escape(run)}</font>' if font else escape(run) for font, run in runs)
