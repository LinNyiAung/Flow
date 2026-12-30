"""The PDF report's text: currency signs outside the built-in font, and long names inside their cells.
No server and no database: the PDFs are built from made-up reports.

  signs -- the baht sign (and a sign an admin adds) is drawn with a font that has it; the other amounts stay in Helvetica;
           a sign no font has is replaced by the currency's code.
  names -- long category and goal names wrap inside their cells and keep all their text; markup and new lines are safe.
  myanmar -- Myanmar names (a category, a goal, an account, the person) are drawn with the Myanmar font, joined and
             stacked, and a long one breaks only between syllables, also from many threads at once.
"""
import base64
import os
import re
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import dotenv

dotenv.load_dotenv = lambda *a, **k: False  # the real .env is never read (stubenv would load every AI library, too)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))
import currency_list  # noqa: E402
from pdf_generator import generate_financial_report_pdf  # noqa: E402
from reportlab.pdfbase.pdfmetrics import stringWidth  # noqa: E402
from report_models import AccountBreakdown, CategoryBreakdown, FinancialReport, GoalProgress  # noqa: E402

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


def _account(name, kind="mobile_wallet"):
    return AccountBreakdown(account_id=name, name=name, kind=kind, archived=False, income=1, spending=1, moved_in=0,
                            moved_out=0, paid_for_family=0, end_balance=5, income_count=1, spending_count=1)


def _pdf(currency, categories=("Food > Lunch",), goals=("Trip",), user="Someone", accounts=(), days=1, end=WHEN):
    report = FinancialReport(
        period="month", start_date=WHEN, end_date=end, total_inflow=300, total_outflow=1234.5, net_balance=-934.5,
        inflow_by_category=[_category(n) for n in categories], outflow_by_category=[_category(n) for n in categories],
        goals=[_goal(n, currency) for n in goals], total_allocated_to_goals=0, total_transactions=4, inflow_count=2,
        outflow_count=2, average_daily_inflow=10, average_daily_outflow=20, days_counted=days, currency=currency, generated_at=WHEN,
        by_account=[_account(n) for n in accounts])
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
        for m in re.finditer(rb"1 0 0 1 (-?[\d.]+) -?[\d.]+ Tm|/(\S+) ([\d.]+) Tf|\(((?:\\.|[^\\()])*)\)\s*Tj|\[((?:\((?:\\.|[^\\()])*\)|[^\](])*)\]\s*TJ",
                             text, re.S):
            if m[1] is not None:
                x = float(m[1])
            elif m[2] is not None:
                font, size = m[2].decode(), float(m[3])
            else:
                raw = m[4] if m[4] is not None else b"".join(re.findall(rb"\(((?:\\.|[^\\()])*)\)", m[5]))
                raw = re.sub(rb"\\([0-7]{3})", lambda k: bytes([int(k[1], 8)]), raw)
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


def averages():
    month_end = WHEN + timedelta(days=30, hours=23)
    for days, end, heading in ((31, month_end, "Daily Averages"), (1, WHEN, "Daily Averages"),
                               (12, month_end, "Daily Averages (12 days so far)"),
                               (1, month_end, "Daily Averages (1 day so far)")):
        drawn = _drawn(_pdf("usd", days=days, end=end))
        check(heading in [d[3].strip() for d in drawn], f"averages: {days} days counted: '{heading}'",
              [d[3] for d in drawn if "Average" in d[3]])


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


def myanmar():
    import pdf_text
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import shapeStr

    def glyphs(text):
        """What a text looks like once its letters are joined, as the drawn characters."""
        return str(shapeStr(text, "ReportMyanmar", 9))

    check(pdfmetrics.getFont("ReportMyanmar").shapable, "myanmar: the shaping library is installed")
    food, wallet, person, goal = "အစားအသောက်", "ကေဘီဇက်", "မောင်မောင်", "ကြွေးမြီ"
    drawn = _drawn(_pdf("mmk", (f"{food} > KBZ{wallet}",), (goal,), user=person, accounts=(wallet, "ဝေ့ပေး", "Cash")))
    mine = [d[3] for d in drawn if d[0].endswith("NotoSansMyanmar") or "Myanmar" in d[0]]
    text = "".join(mine)
    check(all(glyphs(w) in text for w in (food, wallet, person, goal, "ဝေ့ပေး")),
          "myanmar: a category, a goal, an account and the person are drawn with the Myanmar font, joined", drawn)
    check(glyphs(goal) != goal, "myanmar: joining changes what is drawn (the check above means something)")
    check(not any(d[0].startswith(("Zapf", "Symbol")) or "\u25a0" in d[3] for d in drawn),
          "myanmar: no black boxes", drawn)
    check("Mobile wallet" not in _text(drawn), "myanmar: an account is no longer printed as its kind", drawn)
    check(any(d[3].endswith("KBZ") and d[0] == "Helvetica" for d in drawn),
          "myanmar: Latin letters beside Myanmar ones stay in the built-in font", drawn)
    drawn = _text(_drawn(_pdf("mmk", accounts=("\u4f60\u597d", "\u4e2d\u6587", "Cash"))))
    check("Mobile wallet 1" in drawn and "Mobile wallet 2" in drawn,
          "myanmar: an account name no font can print is still printed as its kind", drawn)

    long = "မိသားစုအတွက်ဆိုင်ကယ်အသစ်ဝယ်ရန်စုဆောင်းငွေနှင့်ပညာရေးစရိတ်သင်္ဘောခသတ္တဝါကျွန်ုပ်"
    want = ["မိ", "သား", "စု", "အ", "တွက်", "ဆိုင်", "ကယ်", "အ", "သစ်", "ဝယ်", "ရန်", "စု", "ဆောင်း", "ငွေ", "နှင့်", "ပ", "ညာ",
            "ရေး", "စ", "ရိတ်", "သင်္ဘော", "ခ", "သတ္တ", "ဝါ", "ကျွန်ုပ်"]
    check(pdf_text._SYLLABLE.split(long) == want, "myanmar: the syllables are found, also stacked letters and kinzi",
          pdf_text._SYLLABLE.split(long))
    lines = pdf_text.wrapped(long, "Helvetica", 9, CATEGORY_WIDTH)
    starts = {sum(map(len, want[:i])) for i in range(len(want))}
    check(len(lines) > 1 and "".join(lines) == long
          and all(sum(map(len, lines[:i])) in starts for i in range(len(lines)))
          and all(pdf_text._width(x, "Helvetica", 9) <= CATEGORY_WIDTH for x in lines),
          "myanmar: a long name breaks between syllables, no line wider than its column, nothing lost", lines)
    check(pdf_text.wrapped("စု\u200bငွေ", "Helvetica", 9, 500) == ["စုငွေ"] and pdf_text.printable("စု\u200bငွေ\u200d"),
          "myanmar: the invisible characters keyboards add are not drawn")

    def one(i):
        name = long[: 6 + 3 * (i % 20)]
        return name, _drawn(_pdf("mmk", (name,), user=person))
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(one, range(60)))
    wrong = [n for n, d in results if "".join(glyphs(x) for x in pdf_text.wrapped(n, "Helvetica", 9, CATEGORY_WIDTH))
             not in "".join(x[3] for x in d if "Myanmar" in x[0])]
    check(not wrong, "myanmar: 60 reports made by 8 threads at once all have the right letters", wrong)


SECTIONS = {"averages": averages, "signs": signs, "names": names, "myanmar": myanmar}

if __name__ == "__main__":
    for section in sys.argv[1:] or SECTIONS:
        SECTIONS[section]()
    print(f"{failures} failure(s)", flush=True)
    sys.exit(1 if failures else 0)
