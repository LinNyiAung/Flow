"""The PDF report's text: currency signs outside the built-in font, and long names inside their cells.
No server and no database: the PDFs are built from made-up reports.

  signs -- the baht sign (and a sign an admin adds) is drawn with a font that has it; the other amounts stay in Helvetica;
           a sign no font has is replaced by the currency's code.
  names -- long category and goal names wrap inside their cells and keep all their text; markup and new lines are safe.
"""
import base64
import re
import sys
import zlib
from dataclasses import replace
from datetime import datetime, timezone

import stubenv  # noqa: F401  (before any backend module)

sys.path.insert(0, stubenv.BACKEND)
import currency_list  # noqa: E402
from pdf_generator import generate_financial_report_pdf  # noqa: E402
from reportlab.pdfbase.pdfmetrics import stringWidth  # noqa: E402
from report_models import CategoryBreakdown, FinancialReport, GoalProgress  # noqa: E402

failures = 0
WHEN = datetime(2025, 3, 31, tzinfo=timezone.utc)
CATEGORY_WIDTH, GOAL_WIDTH = 2 * 72 - 12, 1.8 * 72 - 12  # the columns less their padding


def check(ok, name, detail=""):
    global failures
    failures += not ok
    print(("[PASS] " if ok else "[BUG] ") + name + (f" -- {str(detail)[:900]}" if detail and not ok else ""), flush=True)


def _category(name, amount=300.0):
    return CategoryBreakdown(category=name, main_category=name.split(" > ")[0], amount=amount, percentage=50.0,
                             transaction_count=2)


def _goal(name, currency):
    return GoalProgress(goal_id="g", name=name, target_amount=1000, current_amount=250, progress_percentage=25,
                        status="active", currency=currency)


def _pdf(currency, categories=("Food > Lunch",), goals=("Trip",), user="Someone"):
    report = FinancialReport(
        period="month", start_date=WHEN, end_date=WHEN, total_inflow=300, total_outflow=1234.5, net_balance=-934.5,
        inflow_by_category=[_category(n) for n in categories], outflow_by_category=[_category(n) for n in categories],
        goals=[_goal(n, currency) for n in goals], total_allocated_to_goals=0, total_transactions=4, inflow_count=2,
        outflow_count=2, average_daily_inflow=10, average_daily_outflow=20, currency=currency, generated_at=WHEN)
    return generate_financial_report_pdf(report, user, timezone.utc).getvalue()


def _drawn(data):
    """[(font, size, x, text)] of every string drawn, the text of an embedded font read through its ToUnicode map."""
    objects = {int(n): body for n, body in re.findall(rb"(\d+) 0 obj(.*?)endobj", data, re.S)}

    def stream(body):
        m = re.search(rb"stream\r?\n(.*?)endstream", body, re.S)
        raw = m[1].strip()
        if b"/ASCII85Decode" in body:
            raw = base64.a85decode(raw, adobe=raw.startswith(b"<~")) if raw.startswith(b"<~") else \
                base64.a85decode(raw[:-2] if raw.endswith(b"~>") else raw)
        return zlib.decompress(raw) if b"/FlateDecode" in body else raw

    fonts, maps = {}, {}
    for body in objects.values():
        name, base = re.search(rb"/Name /(\S+)", body), re.search(rb"/BaseFont /(\S+)", body)
        if name and base:
            key = name[1].decode()
            fonts[key] = base[1].decode()
            to = re.search(rb"/ToUnicode (\d+) 0 R", body)
            if to:
                cmap, table = stream(objects[int(to[1])]).decode("latin-1"), {}
                for block in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.S):
                    for a, b in re.findall(r"<(\w+)>\s*<(\w+)>", block):
                        table[int(a, 16)] = bytes.fromhex(b).decode("utf-16-be")
                for block in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.S):
                    for a, _, items in re.findall(r"<(\w+)>\s*<(\w+)>\s*\[(.*?)\]", block, re.S):
                        for i, b in enumerate(re.findall(r"<(\w+)>", items)):
                            table[int(a, 16) + i] = bytes.fromhex(b).decode("utf-16-be")
                maps[key] = table
    out = []
    for body in objects.values():
        if b"stream" not in body or b"/Length1" in body:
            continue
        try:
            text = stream(body)
        except (ValueError, zlib.error):
            continue
        if b" Tf" not in text:
            continue
        font, size, x = "", 0.0, 0.0
        for m in re.finditer(rb"1 0 0 1 (-?[\d.]+) -?[\d.]+ Tm|/(\S+) ([\d.]+) Tf|\(((?:\\.|[^\\()])*)\)\s*Tj", text, re.S):
            if m[1] is not None:
                x = float(m[1])
            elif m[2] is not None:
                font, size = m[2].decode(), float(m[3])
            else:
                raw = re.sub(rb"\\([0-7]{3})", lambda k: bytes([int(k[1], 8)]), m[4])
                raw = re.sub(rb"\\(.)", rb"\1", raw)
                table = maps.get(font)
                s = "".join(table.get(b, "?") for b in raw) if table else raw.decode("cp1252")
                out.append((fonts.get(font, font), size, x, s))
    return out


def _text(drawn):
    return "".join(d[3] for d in drawn)


def _too_wide(drawn, words, width):
    """The drawn pieces of these names that are wider than their column."""
    return [d for d in drawn if d[0].startswith("Helvetica") and any(w in d[3] for w in words)
            and stringWidth(d[3], "Helvetica", d[1]) > width]


def _baht_sign(sign):
    currency_list._set(replace(i, symbol=sign) if i.code == "thb" else i for i in currency_list.all())


def signs():
    drawn = _drawn(_pdf("thb"))
    text = _text(drawn)
    signs_drawn = [d for d in drawn if "฿" in d[3]]
    check(len(signs_drawn) == 10 and not any(d[0].startswith("Helvetica") for d in signs_drawn),
          "signs: every baht amount has its sign, drawn with a font that has it", drawn)
    check(all(a in text for a in ("฿300.00 (THB)", "฿1,234.50 (THB)", "-฿934.50 (THB)", "฿1,000.00", "฿250.00")),
          "signs: the sign stands where the app puts it, also in a negative amount", text)
    check(all(d[3].strip("฿") == "" for d in signs_drawn), "signs: only the sign leaves Helvetica", signs_drawn)

    drawn = _drawn(_pdf("mmk"))
    check("-Ks935 (MMK)" in _text(drawn) and all(d[0].startswith("Helvetica") for d in drawn),
          "signs: a kyat report uses the built-in font alone", drawn)

    before = currency_list.get("thb")
    try:
        for sign in ("₫", "₹", "₭", "₩", "₱"):
            _baht_sign(sign)
            drawn = _drawn(_pdf("thb"))
            check(f"{sign}300.00 (THB)" in _text(drawn)
                  and not any(sign in d[3] and d[0].startswith("Helvetica") for d in drawn),
                  f"signs: {ascii(sign)}, which an admin can add, is drawn", drawn)
        _baht_sign("\u17db")
        text = _text(_drawn(_pdf("thb")))
        check("THB 1,000.00" in text and "300.00 (THB)" in text and "THB 300.00 (THB)" not in text
              and "\u17db" not in text and "-934.50 (THB)" in text,
              "signs: a sign no font has gives the currency's code instead", text)
    finally:
        _baht_sign(before.symbol)


def names():
    long = "Entertainment & Subscriptions > Streaming services and monthly memberships"
    solid = "W" * 60
    goal = "A new motorbike for the whole family before the rainy season"
    drawn = _drawn(_pdf("mmk", (long, solid, "A<b>&co > Line\nTwo", "ฟู้ด > x"), (goal, "G<i>&\nH")))
    text = _text(drawn)
    squeezed = text.replace(" ", "")
    check(squeezed.count(long.replace(" ", "")) == 2 and squeezed.count(goal.replace(" ", "")) == 1,
          "names: a long category or goal name keeps all its text", text)
    check(text.count(solid) == 2, "names: a long name without spaces keeps all its text", text)
    wide = (_too_wide(drawn, ("Entertainment", "Streaming", "memberships", "WWW"), CATEGORY_WIDTH)
            + _too_wide(drawn, ("motorbike", "family", "rainy"), GOAL_WIDTH))
    check(not wide, "names: no line of a name is wider than its column", wide)
    check(text.count("A<b>&co > Line Two") == 2 and "G<i>& H" in text,
          "names: markup is printed as text and a new line becomes a space", text)
    heads = {w: [(x, x + stringWidth(w, f, size)) for f, size, x, s in drawn if s == w] for w in ("Percentage", "Transactions")}
    check(len(heads["Transactions"]) == 2 and all(p[1] + 6 <= t[0] for p, t in zip(heads["Percentage"], heads["Transactions"])),
          "names: the Transactions heading stays inside its column", heads)
    drawn = _drawn(_pdf("mmk", ("Food > Lunch",), user="A<b>&co"))
    check("A<b>&co" in _text(drawn), "names: markup in the person's name is printed as text", _text(drawn))


SECTIONS = {"signs": signs, "names": names}

if __name__ == "__main__":
    for section in sys.argv[1:] or SECTIONS:
        SECTIONS[section]()
    print(f"{failures} failure(s)", flush=True)
    sys.exit(1 if failures else 0)
