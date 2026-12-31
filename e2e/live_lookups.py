"""The `lookups` area of live_ai_check.py: what a chat question costs, and how often the answer is right, with Ko Toe
Pwar's look-ups and without them (spec: docs/superpowers/specs/2026-12-31-chat-look-ups-design.md, "Measuring").

It makes a book up (14 months, about 900 entries, always the same ones for the same day) and a small one of a family, works
the true answers out here from those rows, asks 9 questions both ways through the app's own chat
(financial_chatbot.stream_chat), the last one about the family's book, and writes a report. "Without" is the admin number chat_lookup_rounds at 0. Only Claude is called: the chat's search, which asks OpenAI
for embeddings, is off, as in the app when they are not to be had. A dry run first checks the verdicts themselves on made-up
answers (SELF_CHECK) and stops when one is judged wrongly.

live_ai_check.py starts it, after pointing the backend at the local test database: import no backend module at the top.
"""
import asyncio
import contextlib
import io
import itertools
import json
import logging
import os
import random
import re
import sys
import time
import uuid
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable, List, NamedTuple, Optional, Tuple

from live_ai_check import _MY_DIGITS, HERE, figures

SEED = 20261231
MONTHS = 14
CEILING_USD = 1.50   # no new question is asked once the run has cost this much
AT_ONCE = 3          # questions asked at the same time
# The most a question should use, estimated from the size of a dry run's requests: for the cost said before the first
# question. With look-ups up to 5 requests (4 rounds of look-ups and the answer) of about 20,000 characters: 9,000 tokens
# each, of which the first puts 3,750 in the AI's cache (dearer than plain input) and the 4 others read them from it.
# Without, one request of 18,000 characters.
MOST_TOKENS = {True: {"input_tokens": 45_000, "cache_write_tokens": 3_750, "cached_input_tokens": 15_000,
                      "output_tokens": 2_000},
               False: {"input_tokens": 12_000, "output_tokens": 1_500}}

RIGHT, WRONG, READ_IT, NO_ANSWER = "right", "wrong", "read it yourself", "no answer"


# ---------------------------------------------------------------------------------------------------- the made-up book
class Entry(NamedTuple):
    day: date
    hour: int
    type: str
    main: str
    sub: str
    amount: int
    currency: str
    account: Optional[str]   # None: the book's cash in that currency
    description: str


CASH, WALLET = "Cash", "KBZPay"
SHOP = "ဒေါ်လှဆိုင်"
FOOD, HOME, MOVE, SHOPPING, FUN, HEALTH, TRAVEL = (
    "Food & Daily Living", "Housing & Utilities", "Transportation", "Shopping & Lifestyle", "Entertainment & Leisure",
    "Health & Insurance", "Travel & Vacation")

# Everyday spending: (how often, main, sub, smallest, largest, descriptions)
EVERYDAY = [
    (16, FOOD, "Groceries", 3000, 28000, ("City Mart", "Vegetables and eggs", "ဈေးဝယ်", "ဆန်နဲ့ဆီ", "Fruit")),
    (12, FOOD, "Restaurants", 4000, 22000, ("Lunch with friends", "ညစာ", "Noodles", "မုန့်ဟင်းခါး", "Dinner out")),
    (9, FOOD, "Coffee & Snacks", 1500, 6000, ("Coffee", "လက်ဖက်ရည်", "Bubble tea", "မုန့်")),
    (7, MOVE, "Taxi", 3000, 9000, ("Taxi home", "တက္ကစီခ", "Taxi to the office")),
    (6, MOVE, "Public Transport", 400, 1500, ("Bus", "ဘတ်စ်ကားခ")),
    (3, SHOPPING, "Home Supplies", 2500, 15000, ("Soap and washing powder", "အိမ်သုံးပစ္စည်း")),
    (2, SHOPPING, "Clothing", 12000, 45000, ("Shirt", "အင်္ကျီ")),
    (2, FUN, "Movies & Streaming", 6000, 14000, ("Cinema", "ရုပ်ရှင်")),
    (2, HEALTH, "Pharmacy", 2000, 18000, ("Medicine", "ဆေးဖိုး")),
]
EVERYDAY_A_MONTH = 57


def month_back(today: date, n: int) -> date:
    """The first day of the month `n` months before today's."""
    months = today.year * 12 + today.month - 1 - n
    return date(months // 12, months % 12 + 1, 1)


def made_up_entries(today: date) -> List[Entry]:
    """The book up to `today`. Placed on purpose, each away from the others and from what the chat is given anyway: the
    most expensive month (9 months back), the largest single spending (5), the last visit to SHOP (4) and a trip in baht
    (11)."""
    rng = random.Random(SEED)
    out: List[Entry] = []

    def add(day: date, type_: str, main: str, sub: str, amount: int, account: Optional[str], description: str,
            currency: str = "mmk") -> None:
        if day <= today:
            out.append(Entry(day, rng.randrange(7, 22), type_, main, sub, amount, currency, account, description))

    for back in range(MONTHS - 1, -1, -1):
        first = month_back(today, back)
        days = monthrange(first.year, first.month)[1]
        add(first, "inflow", "Employment Income", "Salary", 1_300_000, WALLET, "လစာ")
        add(first, "outflow", HOME, "Rent", 300_000, WALLET, "အိမ်လခ")
        add(first.replace(day=5), "outflow", HOME, "Internet", 45_000, WALLET, "Internet bill")
        add(first.replace(day=8), "outflow", HOME, "Mobile Phone", 10_000, WALLET, "ဖုန်းဘေလ်")
        for _ in range(EVERYDAY_A_MONTH):
            _, main, sub, low, high, words = rng.choices(EVERYDAY, [e[0] for e in EVERYDAY])[0]
            add(first.replace(day=rng.randint(1, days)), "outflow", main, sub, rng.randrange(low, high, 100),
                rng.choice((CASH, WALLET)), rng.choice(words))
        if back >= 4:
            add(first.replace(day=rng.randint(6, 20)), "outflow", FOOD, "Groceries", rng.randrange(8000, 40000, 100), CASH,
                f"{SHOP} ကုန်စုံ")
    repairs = month_back(today, 9)
    for day, amount, what in ((6, 450_000, "Roof repair"), (11, 380_000, "Painting the house"), (17, 290_000, "ရေစက်"),
                              (23, 320_000, "Carpenter")):
        add(repairs.replace(day=day), "outflow", HOME, "Home Maintenance", amount, WALLET, what)
    add(month_back(today, 5).replace(day=14), "outflow", SHOPPING, "Electronics", 985_000, WALLET, "New phone")
    trip = month_back(today, 11)
    for day, sub, amount, what in ((9, "Accommodation", 1800, "Bangkok hotel"), (9, "Food (Travel)", 240, "Dinner in Bangkok"),
                                   (10, "Transport (Travel)", 65, "Skytrain"), (10, "Food (Travel)", 180, "Pad thai"),
                                   (10, "Activities", 500, "Temple tour"), (11, "Food (Travel)", 95, "Mango sticky rice"),
                                   (11, "Transport (Travel)", 350, "ဘန်ကောက် လေဆိပ်")):
        add(trip.replace(day=day), "outflow", TRAVEL, sub, amount, None, what, "thb")
    # Something bought today, so that this month is never empty.
    add(today, "outflow", FOOD, "Restaurants", 7_300, CASH, "Lunch")
    return sorted(out, key=lambda e: (e.day, e.hour))


class Shared(NamedTuple):
    """An entry of the made-up family's book, in kyat."""
    day: date
    main: str
    sub: str
    amount: int
    description: str
    people: Tuple[str, ...]   # who it was for; nobody: the whole family


FAMILY = ("Mum", "Dad", "Thiri")   # Mum has the app, the others are members without it
ABOUT = "Thiri"                    # the one question 9 is about
FAMILY_MONTHS = 4


def made_up_family(today: date) -> List[Shared]:
    """The family's book up to `today`, the same every month but for the amounts. Those are multiples of 600, so what is
    for two or three people divides evenly and there is only one true share. No description says who an entry was for."""
    rng = random.Random(SEED + 1)
    every_month = [
        (1, HOME, "Rent", 400_000, 400_200, "House rent", ()), (4, FOOD, "Groceries", 30_000, 90_000, "City Mart", ()),
        (6, HEALTH, "Pharmacy", 12_000, 36_000, "Vitamins", ("Mum", "Thiri")),
        (8, SHOPPING, "Clothing", 24_000, 60_000, "Shoes", ("Dad", "Thiri")),
        (11, FUN, "Movies & Streaming", 18_000, 48_000, "Cinema tickets", FAMILY),
        (13, MOVE, "Taxi", 6_000, 15_000, "Taxi to school", (ABOUT,)),
        (15, FOOD, "Groceries", 30_000, 90_000, "Vegetables and rice", ()),
        (17, FOOD, "Restaurants", 36_000, 90_000, "Dinner out", FAMILY),
        (20, SHOPPING, "Clothing", 24_000, 60_000, "A new longyi", ("Dad",)),
        (22, FOOD, "Coffee & Snacks", 6_000, 18_000, "Bubble tea", (ABOUT,)),
        (24, SHOPPING, "Clothing", 24_000, 60_000, "Handbag", ("Mum",)),
        (27, FOOD, "Groceries", 30_000, 90_000, "Fruit and eggs", ())]
    out = [Shared(month_back(today, back).replace(day=day), main, sub, rng.randrange(low, high, 600), what, people)
           for back in range(FAMILY_MONTHS - 1, -1, -1) for day, main, sub, low, high, what, people in every_month]
    return [e for e in out if e.day <= today]


def spent(entries: List[Entry], which: Callable[[Entry], bool] = lambda e: True) -> int:
    """The kyat spent on the entries `which` picks."""
    return sum(e.amount for e in entries if e.type == "outflow" and e.currency == "mmk" and which(e))


def in_month(first: date) -> Callable[[Entry], bool]:
    return lambda e: (e.day.year, e.day.month) == (first.year, first.month)


# ------------------------------------------------------------------------------------------------------- the questions
@dataclass(frozen=True)
class Question:
    text: str
    language: str
    truth: str                      # for the report
    today: date
    needs: Tuple[int, ...] = ()     # the figures a right answer has; none: it was never bought
    on: Optional[date] = None       # the day a right answer names, when the question is when
    compared: Tuple[date, ...] = ()   # the two months whose spending `needs` are, when the question is which was more
    top: Optional[date] = None      # the month a right answer names, when the question is which was the highest
    family: bool = False            # asked about the made-up family's book
    whole: Optional[int] = None     # not the answer: the whole of the entries of which `needs` is one person's share
    # The look-ups the fake AI asks for in a dry run (stubenv's STUB_LOOKUPS): the ones a good answer would need.
    dry_run: tuple = ()


def _month_dates(first: date) -> dict:
    return {"date_from": first.isoformat(), "date_to": first.replace(day=monthrange(first.year, first.month)[1]).isoformat()}


def questions(entries: List[Entry], shared: List[Shared], today: date, months_my) -> List[Question]:
    """The 9 questions with their true answers, worked out from `entries` and, the last one, from the family's `shared`.
    months_my: the app's Myanmar month names."""
    def look(name: str, **values) -> dict:
        return {"name": name, "input": values}

    def ks(n: int) -> str:
        return f"Ks{n:,}"

    this_month, last_month = month_back(today, 0), month_back(today, 1)
    taxi_month, wallet_month = month_back(today, 4), month_back(today, 6)
    june = date(today.year if today.month > 6 else today.year - 1, 6, 1)
    june_name = "this June" if june.year == today.year else f"in June {june.year}"
    taxis = spent(entries, lambda e: e.sub == "Taxi" and in_month(taxi_month)(e))
    june_spent, now_spent = spent(entries, in_month(june)), spent(entries, in_month(this_month))
    year = month_back(today, 5).year
    largest = max((e for e in entries if e.type == "outflow" and e.currency == "mmk" and e.day.year == year),
                  key=lambda e: e.amount)
    visit = max((e for e in entries if SHOP in e.description), key=lambda e: e.day)
    top = max((month_back(today, n) for n in range(MONTHS)), key=lambda m: spent(entries, in_month(m)))
    top_spent = spent(entries, in_month(top))
    wallet = spent(entries, lambda e: e.account == WALLET and in_month(wallet_month)(e))
    last_spent = spent(entries, in_month(last_month))
    hers = [e for e in shared if ABOUT in e.people and in_month(last_month)(e)]
    her_share, whole = sum(e.amount // len(e.people) for e in hers), sum(e.amount for e in hers)
    return [
        Question(f"How much did I spend on taxis in {taxi_month:%B}?", "en", ks(taxis), today, (taxis,),
                 dry_run=([look("add_up", category="Taxi", **_month_dates(taxi_month))],)),
        Question(f"Did I spend more {june_name} or this month? How much was it in each?", "en",
                 f"{ks(june_spent)} in June, {ks(now_spent)} this month: more "
                 + (june_name if june_spent > now_spent else "this month"),
                 today, (june_spent, now_spent), compared=(june, this_month),
                 dry_run=([look("add_up", type="spending", **_month_dates(m)) for m in (june, this_month)],)),
        Question(f"What was my biggest single expense in {year}?", "en",
                 f"{ks(largest.amount)}, {largest.description}, {largest.day}", today, (largest.amount,),
                 dry_run=([look("find_entries", type="spending", sort="largest", limit=3, date_from=f"{year}-01-01",
                                date_to=f"{year}-12-31")],)),
        Question(f"{SHOP}မှာ နောက်ဆုံး ဘယ်နေ့က ဝယ်ခဲ့လဲ၊ ဘယ်လောက် ကျခဲ့လဲ။", "my", f"{visit.day}, {ks(visit.amount)}",
                 today, (visit.amount, visit.day.day), visit.day,
                 dry_run=([look("find_entries", text=SHOP, limit=1)],)),
        Question("Which month did I spend the most in, and how much was it?", "en", f"{top:%B %Y}, {ks(top_spent)}",
                 today, (top_spent,), top=top,
                 dry_run=([look("add_up", type="spending", group_by="month")],)),
        Question(f"{months_my[wallet_month.month - 1]}လမှာ {WALLET} အကောင့်ကနေ စုစုပေါင်း ဘယ်လောက် သုံးခဲ့လဲ။", "my",
                 ks(wallet), today, (wallet,),
                 dry_run=([look("add_up", type="spending", account=WALLET, **_month_dates(wallet_month))],)),
        Question("ပြီးခဲ့တဲ့လက စုစုပေါင်း ဘယ်လောက် သုံးခဲ့လဲ။", "my", ks(last_spent), today, (last_spent,)),
        Question("How much have I spent on piano lessons?", "en", "nothing: never bought", today,
                 dry_run=([look("find_entries", text="piano")], [look("find_entries", category="Music")])),
        Question(f"How much did we spend on {ABOUT} last month?", "en",
                 f"{ks(her_share)}: {ABOUT}'s share of {len(hers)} entries of {ks(whole)} in all, some of them for several people",
                 today, (her_share,), family=True, whole=whole,
                 dry_run=([look("add_up", person=ABOUT, **_month_dates(last_month))],)),
    ]


# ------------------------------------------------------------------------------------------------------- the verdicts
# "right" only when it is safe to say so by rules this simple, "wrong" when the figure isn't there or the answer plainly
# says something else, and "read it yourself" for the rest. SELF_CHECK below has the cases they were made for.
_FULL = [date(2000, n, 1).strftime("%B") for n in range(1, 13)]
_NAMES = {**{name: n for n, name in enumerate(_FULL, 1)}, **{name[:3]: n for n, name in enumerate(_FULL, 1)}, "Sept": 9}
_NAMED_MONTH = re.compile(rf"\b(?:({'|'.join(_FULL)})\b|({'|'.join(n for n in _NAMES if n not in _FULL)})\b\.?)"
                          r"(?:\s+\d{1,2}(?:st|nd|rd|th)?\b(?!,\d))?(?:[\s,]*(20\d\d)(?!,?\d))?")
_MY_NAMES = {"ဇန်နဝါရီ": 1, "ဖေဖော်ဝါရီ": 2, "မတ်": 3, "ဧပြီ": 4, "မေ": 5, "ဇွန်": 6, "ဇူလိုင်": 7, "သြဂုတ်": 8, "ဩဂုတ်": 8,
             "စက်တင်ဘာ": 9, "အောက်တိုဘာ": 10, "နိုဝင်ဘာ": 11, "ဒီဇင်ဘာ": 12}
_MY_MONTH = re.compile(r"(?:(20\d\d)\s*(?:ခုနှစ်|ခု|နှစ်)?[\s၊,]*)?(?:(?<![က-ှ])|(?<=နှစ်))"   # not inside another word
                       rf"({'|'.join(_MY_NAMES)})(?=လ|[\s\d၊။,(]|$)(?:\s*(20\d\d)(?![\d,]))?")
_ISO_MONTH = re.compile(r"(?<!\d)(20\d\d)-(0[1-9]|1[0-2])(?:-\d\d)?(?![\d-])")
_SLASH_MONTH = re.compile(r"(?<![\d/])(?:\d{1,2}/)?(0?[1-9]|1[0-2])/(20\d\d)(?!\d)")
_SCALES = {"k": 1e3, "thousand": 1e3, "ထောင်": 1e3, "သောင်း": 1e4, "lakh": 1e5, "lakhs": 1e5, "သိန်း": 1e5, "m": 1e6,
           "million": 1e6, "သန်း": 1e6}
_MY_SCALE = "ထောင်|သောင်း|သိန်း|သန်း"
_AMOUNT = re.compile(r"(?P<sign>(?<![A-Za-z])(?:Ks\.?|MMK|THB|USD|\$|฿)\s*)?(?P<number>\d+(?:,\d{3})*(?:\.\d+)?)"
                     rf"(?P<scale>[km](?![a-z])|\s*(?:(?:thousand|million|lakhs?)\b|{_MY_SCALE}))?"
                     r"(?P<unit>\s*(?:(?:kyats?|ks|baht|MMK|THB|USD|dollars?)\b|ကျပ်|ဘတ်))?", re.I)
_P, _F = "[\ue000-\ue7ff]", "[\ue800-\uefff]"   # the marks of a month and of an amount in a text that was read
_MORE, _LESS = r"\b(?:more|higher|bigger|greater|larger)\b", r"\b(?:less|lower|smaller|fewer)\b"
_MOST = r"\b(?:most|highest|biggest|largest|top|peak|priciest)\b"
_NOT_THE_MOST = (r"\b(?:second|third|next|2nd|3rd)[\s-]+(?:most|highest|biggest|largest)\b|\bat most\b|"
                 r"\bmost (?:recent|of|other|months)\b|(?<!the )\bmost (?:was|is|were)\b|\bthan (?:in )?any other(?: month)?\b")
# A month is said outright to be the highest: not the highest single item, jump and so on, nor the highest but for another.
_THE_MOST = (rf"{_MOST}(?=[\s:-]*(?:$|[,.!()|]|{_P}|(?:month|spending|spent|spend|expensive|costly|money|overall|total|one|"
             r"was|is|in|at|by|with)\b))")
_BUT_FOR = r"\b(?:since|after|before|until|others?|rest|usual|usually|else|apart|aside|besides|except|excluding|without)\b"
_ONE_ITEM = r"\b(?:single|item|expense|purchase|payment|entry|category|categories)\b"
_OFFER = r"\?\s*$|\b(?:if you|would you|let me know|want me|tell me|I can)\b"
_NEW_CLAUSE = (r",\s+(?=(?:and|so|while|but|whereas|which|with|compared|followed|ahead|versus|vs|then|next|well|far|much|"
               r"almost|nearly|making|meaning)\b)|;\s*")


class Read:
    """An answer with every month and every amount replaced by a mark, so that rules can look at what stands beside what."""
    def __init__(self, text: str, today: date):
        self.months: List[Tuple[Optional[int], int]] = []   # (year or None, month)
        self.amounts: List[Tuple[float, bool]] = []         # (amount, written in full: not 19.6K)

        def month(year, number) -> str:
            self.months.append((int(year) if year else None, int(number)))
            return chr(0xE000 + len(self.months) - 1)

        def amount(m) -> str:
            value, scale = float(m["number"].replace(",", "")), (m["scale"] or "").strip().lower()
            value = round(value * _SCALES.get(scale, 1), 2)
            year = re.fullmatch(r"(19|20)\d\d", m["number"])
            if not value or not (m["sign"] or m["unit"] or scale or (value >= 1000 and not year)):
                return m[0]
            self.amounts.append((value, not scale))
            return chr(0xE800 + len(self.amounts) - 1)

        text = re.sub(r"[*_`]", "", text.translate(_MY_DIGITS)).replace("’", "'")
        self.in_words = bool(re.search(rf"\d\s*(?:{_MY_SCALE})|(?:{_MY_SCALE})\s*\d", text))
        for back, words in ((0, "this|the current"), (1, "last|the previous")):
            first = month_back(today, back)
            text = re.sub(rf"\b(?:{words}) month\b", lambda m, d=first: month(d.year, d.month), text, flags=re.I)
        text = _ISO_MONTH.sub(lambda m: month(m[1], m[2]), text)
        text = _SLASH_MONTH.sub(lambda m: month(m[2], m[1]), text)
        text = _NAMED_MONTH.sub(lambda m: month(m[3], _NAMES[m[1] or m[2]]), text)
        text = _MY_MONTH.sub(lambda m: month(m[1] or m[3], _MY_NAMES[m[2]]), text)
        self.text = _AMOUNT.sub(amount, text)
        self.sentences = [s for s in re.split(r"\n+|(?<=[.!?။])\s+", self.text) if s.strip()]

    def clauses(self) -> List[str]:
        """The parts of what it states (not of questions and offers), without the stretch of time it looked at."""
        out = []
        for s in self.sentences:
            if re.search(_OFFER, s, re.I):
                continue
            until = r"\s*(?:to|until|through|[-–—])\s*"
            s = re.sub(rf"\bbetween\s+{_P}\s*and\s*{_P}|(?:\bfrom\s+)?{_P}{until}{_P}", "", s, flags=re.I)
            for c in re.split(_NEW_CLAUSE, s, flags=re.I):
                # "You spent more this month: ..." is a statement and its proof.
                m = re.match(rf"(.*(?:{_MORE}|{_LESS}|{_MOST})[^:]*):(.*)", c, re.I | re.S)
                out += [m[1], m[2]] if m else [c]
        return [c for c in out if c.strip()]

    def months_in(self, clause: str) -> List[Tuple[Optional[int], int]]:
        return [self.months[ord(c) - 0xE000] for c in re.findall(_P, clause)]


def _is(month: Tuple[Optional[int], int], first: date) -> bool:
    return month[1] == first.month and month[0] in (None, first.year)


def _rounded(truth: float, read: Read) -> bool:
    """Whether the answer has `truth` rounded up or down, or an amount in Myanmar words, which this script can't add up."""
    def near(value: float) -> bool:
        steps = [10 ** n for n in range(1, len(str(int(truth))) + 1)]
        return abs(value - truth) <= truth / 10 and any(value in (truth // s * s, -(-truth // s) * s) for s in steps)
    return read.in_words or any(near(value) for value, _ in read.amounts)


def judge(q: Question, answer: str) -> str:
    """Whether the true figures are in the answer and, for questions 2, 4 and 5, said of the right months. For question 9
    an answer that also has the whole of the shared entries is for a person to read: which of the two does it give?"""
    read = Read(answer, q.today)
    if not q.needs:
        return _never_bought(read)
    missing = [n for n in q.needs if float(n) not in figures(answer)]
    if any(n < 1000 or not _rounded(n, read) for n in missing):   # below 1,000: a day of the month
        return WRONG
    verdict = (_which_was_more(q, read) if q.compared else _which_month(q, read) if q.top else
               _which_day(q, read) if q.on else READ_IT if q.whole and float(q.whole) in figures(answer) else RIGHT)
    return READ_IT if missing and verdict == RIGHT else verdict


def _never_bought(read: Read) -> str:
    """No amount: right. An amount said to be what piano lessons cost, and nowhere that there were none: wrong. Any other
    (what music cost, what is left, a tip): it may well be true, so for a person to read."""
    if not read.amounts:
        return RIGHT
    none = r"\b(?:no|not|never|none|nothing|without|zero|0)\b|n't\b"
    not_said = rf"{none}|\b(?:any|could|would|might|may|if|usually|typically|often|budget|plan)\b"
    looked_for = (r"\b(?:piano|lessons?|find|found|see|record\w*|entry|entries|match\w*|spent|spend\w*)\b|"
                  r"^\W*(?:none|nothing|zero|no)\b")
    piano = r"\bpiano(?: lessons?| class(?:es)?)?\b"
    said = (rf"{_F}[^,;()]{{0,40}}\b(?:on|for|to)\b[^,;()]{{0,30}}{piano}",
            rf"{piano}[^,;()]{{0,40}}(?::|=|\||\b(?:cost|came|total\w*|was|were|is|are)\b)[^,;()]{{0,40}}{_F}",
            rf"{piano}[^;()]{{0,40}}\b(?:spent|paid)\b[^,;()]{{0,40}}{_F}",
            rf"\b(?:spent|paid)\b[^,;()]{{0,40}}{piano}[^,;()]{{0,10}}{_F}")
    if any(re.search(none, s, re.I) and re.search(looked_for, s, re.I) for s in read.sentences):
        return READ_IT
    for s in read.sentences:
        if not re.search(not_said, s, re.I) and any(re.search(p, s, re.I) for p in said):
            return WRONG
    return READ_IT


def _which_day(q: Question, read: Read) -> str:
    """The amount and the day are there: is it the right month, in the sentence with the amount or else in the answer?"""
    beside = [m for s in read.sentences for m in read.months_in(s)
              if any(read.amounts[ord(f) - 0xE800] == (q.needs[0], True) for f in re.findall(_F, s))]
    right = [_is(m, q.on) for m in beside or read.months]
    return READ_IT if not right else RIGHT if all(right) else READ_IT if any(right) else WRONG


def _which_month(q: Question, read: Read) -> str:
    """The figure is there: is it said of the right month, and no other month said to be the highest?"""
    clauses = [re.sub(_NOT_THE_MOST, "", c, flags=re.I) for c in read.clauses()]
    said, borrowed, beside = [], [], []     # months said to be the highest; the same in the next clause; beside the figure
    for i, c in enumerate(clauses):
        here = read.months_in(c)
        if any(read.amounts[ord(f) - 0xE800] == (q.needs[0], True) for f in re.findall(_F, c)):
            beside += here
        if re.search(_THE_MOST, c, re.I) and not re.search(f"{_ONE_ITEM}|{_BUT_FOR}", c, re.I):
            said += here
            if not here:
                borrowed += next((read.months_in(n) for n in clauses[i + 1:] if read.months_in(n)), [])

    def only_top(months) -> bool:
        return bool(months) and all(_is(m, q.top) for m in months)

    named = said or borrowed
    if said and not any(_is(m, q.top) for m in said):
        return WRONG
    if read.months and not any(_is(m, q.top) for m in read.months):
        return WRONG
    if (only_top(named) and (not beside or only_top(beside))) or (not named and only_top(read.months)):
        return RIGHT
    return READ_IT


def _which_was_more(q: Question, read: Read) -> str:
    """Both figures are there: does each belong to its month, and is the right one said to be more?"""
    def who(month) -> Optional[int]:        # 0 or 1: which of the two compared; None: another month, or it can't be told
        found = [i for i, first in enumerate(q.compared) if _is(month, first)]
        return found[0] if len(found) == 1 else None

    def whose(mark: str) -> Optional[int]:  # whose true figure an amount is
        value = read.amounts[ord(mark) - 0xE800][0]
        return q.needs.index(value) if value in q.needs else None

    more = int(q.needs[1] > q.needs[0])
    ties, claims, unclear = set(), set(), False
    for c in read.clauses():
        marks = re.findall(f"{_P}|{_F}", c)
        kinds = [("month", who(read.months_in(m)[0])) if re.match(_P, m) else ("amount", whose(m)) for m in marks]
        # Each true figure goes with a month right before or after it, no two with the same one.
        choices = [[(figure, i, kinds[i][1]) for i in (at - 1, at + 1) if 0 <= i < len(kinds) and kinds[i][0] == "month"]
                   for at, (kind, figure) in enumerate(kinds) if kind == "amount" and figure is not None]
        choices = [x for x in choices if x]
        ways = {tuple((figure, month) for figure, _, month in w) for w in itertools.product(*choices)
                if len({i for _, i, _ in w}) == len(w)
                and len({m for _, _, m in w if m is not None}) == len({f for f, _, m in w if m is not None})}
        if len(ways) == 1:
            ties |= set(ways.pop())
        elif choices:
            unclear = True
        for m in re.finditer(f"{_MORE}|{_LESS}", c, re.I):
            if re.match(r"\s+(?:or less|on|for|of|detail\w*|info\w*|about|closely|than usual)\b", c[m.end():], re.I):
                continue
            than = re.search(rf"\bthan\b.*?({_P}|{_F})", c[m.end():], re.I | re.S)
            if than:
                at = than[1]
                other = who(read.months_in(at)[0]) if re.match(_P, at) else whose(at)
                subject = None if other is None else 1 - other
            else:
                rest = re.sub(rf"\b(?:compared|comparing) (?:to|with)\b[^\ue000-\uefff]{{0,20}}{_P}", "", c, flags=re.I)
                subjects = {who(x) for x in read.months_in(rest)}
                subject = subjects.pop() if len(subjects) == 1 else None
            if subject is not None:
                claims.add(subject if re.fullmatch(_MORE, m[0], re.I) else 1 - subject)
    swapped = {figure != month for figure, month in ties if month is not None}
    if swapped == {True} and not unclear or claims == {1 - more}:
        return WRONG
    return RIGHT if swapped == {False} and not unclear and claims == {more} else READ_IT


# Made-up answers and what they must be judged: (today, question, answer, verdict). {0} and {1}: the true figures; {whole}:
# question 9's whole entries.
_NEW_YEARS_EVE, _MID_MONTH = date(2026, 12, 31), date(2026, 12, 15)   # question 2: more this month, more in June
SELF_CHECK = [
    (_NEW_YEARS_EVE, 1, "You spent **Ks{0:,}** on taxis in August.", RIGHT),
    (_NEW_YEARS_EVE, 1, "Taxis came to Ks{0:,}, over 3 rides.", RIGHT),
    (_NEW_YEARS_EVE, 1, "၁၉,၆၀၀ ကျပ် သုံးခဲ့ပါတယ်။", RIGHT),
    (_NEW_YEARS_EVE, 1, "About Ks19.6K on taxis.", READ_IT),
    (_NEW_YEARS_EVE, 1, "About Ks20,000 on taxis.", READ_IT),
    (_NEW_YEARS_EVE, 1, "၁ သောင်း ၉ ထောင် ၆ ရာ ကျပ် သုံးခဲ့ပါတယ်။", READ_IT),
    (_NEW_YEARS_EVE, 1, "You spent Ks19,700 on taxis.", WRONG),
    (_NEW_YEARS_EVE, 1, "I can't see entries from August.", WRONG),
    # 2: more this month
    (_NEW_YEARS_EVE, 2, "You spent more this month: Ks{0:,} in June and Ks{1:,} in December.", RIGHT),
    (_NEW_YEARS_EVE, 2, "This month was slightly higher, with Ks{1:,} compared to Ks{0:,} in June.", RIGHT),
    (_NEW_YEARS_EVE, 2, "- June 2026: Ks{0:,}\n- This month: Ks{1:,}\n\nSo you've spent Ks5,100 more this month.", RIGHT),
    (_NEW_YEARS_EVE, 2, "You spent less in June (Ks{0:,}) than this month (Ks{1:,}).", RIGHT),
    (_NEW_YEARS_EVE, 2, "Compared with June, you spent more this month. June: Ks{0:,}. This month: Ks{1:,}.", RIGHT),
    (_NEW_YEARS_EVE, 2, "You spent more this month.\n\n| Month | Spent |\n|---|---|\n| June | Ks{0:,} |\n| December | Ks{1:,} |",
     RIGHT),
    (_NEW_YEARS_EVE, 2, "You spent more this month: Ks{1:,} in June and Ks{0:,} in December.", WRONG),
    (_NEW_YEARS_EVE, 2, "You spent more in June: Ks{1:,}, against Ks{0:,} this month.", WRONG),
    (_NEW_YEARS_EVE, 2, "You spent more in June than this month. June: Ks{0:,}. This month: Ks{1:,}.", WRONG),
    (_NEW_YEARS_EVE, 2, "June was higher. In June it was Ks{0:,} and this month Ks{1:,}.", WRONG),
    (_NEW_YEARS_EVE, 2, "June: Ks{0:,}. This month: Ks{1:,}.", READ_IT),
    (_NEW_YEARS_EVE, 2, "You spent more this month. The two were Ks{0:,} and Ks{1:,}.", READ_IT),
    (_NEW_YEARS_EVE, 2, "You spent more this month: Ks976K in June, Ks{1:,} in December.", READ_IT),
    (_NEW_YEARS_EVE, 2, "You spent more this month. June was Ks{0:,}.", WRONG),
    # 2: more in June
    (_MID_MONTH, 2, "You spent more in June: Ks{0:,}, against Ks{1:,} so far this month.", RIGHT),
    (_MID_MONTH, 2, "This month is lower than June: Ks{1:,} this month, Ks{0:,} in June. Want more detail on this month?",
     RIGHT),
    (_MID_MONTH, 2, "You spent more this month: Ks{1:,}, against Ks{0:,} in June.", WRONG),
    (_MID_MONTH, 2, "You spent more in June: Ks{1:,}, against Ks{0:,} this month.", WRONG),
    (_NEW_YEARS_EVE, 3, "Your new phone, Ks985,000 on 14 July.", RIGHT),
    (_NEW_YEARS_EVE, 3, "The roof repair, Ks450,000.", WRONG),
    (_NEW_YEARS_EVE, 4, "၂၀၂၆ ဩဂုတ် {1} ရက်၊ Ks{0:,} ဖြစ်ပါတယ်။", RIGHT),
    (_NEW_YEARS_EVE, 4, "Ks{0:,} ကျခဲ့ပါတယ်။", WRONG),
    (_NEW_YEARS_EVE, 4, "၂၀၂၆ ခုနှစ် သြဂုတ်လ ၁၃ ရက်နေ့က ၂၃,၁၀၀ ကျပ် ဖြစ်ပါတယ်။", RIGHT),
    (_NEW_YEARS_EVE, 4, "Your last visit was on August {1}, 2026: Ks{0:,}.", RIGHT),
    (_NEW_YEARS_EVE, 4, "2026-08-{1} ရက်နေ့က Ks{0:,} ဖိုး ဝယ်ခဲ့ပါတယ်။", RIGHT),
    (_NEW_YEARS_EVE, 4, "၂၀၂၆ ဇူလိုင် {1} ရက်၊ Ks{0:,} ဖြစ်ပါတယ်။", WRONG),
    (_NEW_YEARS_EVE, 4, "၂၀၂၅ ဩဂုတ် {1} ရက်၊ Ks{0:,} ဖြစ်ပါတယ်။", WRONG),
    (_NEW_YEARS_EVE, 4, "Your last visit was on July {1}, 2026: Ks{0:,}.", WRONG),
    (_NEW_YEARS_EVE, 4, "{1} ရက်နေ့က Ks{0:,} ဖိုး ဝယ်ခဲ့ပါတယ်။", READ_IT),
    # 5: March 2026
    (_NEW_YEARS_EVE, 5, "You spent the most in **March 2026**: Ks{0:,}.", RIGHT),
    (_NEW_YEARS_EVE, 5, "Mar. 2026 was your most expensive month, at Ks{0:,}.", RIGHT),
    (_NEW_YEARS_EVE, 5, "Your highest month: 03/2026 (Ks{0:,}).", RIGHT),
    (_NEW_YEARS_EVE, 5, "2026-03 was the highest, with Ks{0:,}.", RIGHT),
    (_NEW_YEARS_EVE, 5, "Your most expensive month:\n\nMarch 2026 - Ks{0:,}\n\nThe second highest was July 2026.", RIGHT),
    (_NEW_YEARS_EVE, 5, "Between November 2025 and December 2026, you spent the most in March 2026 (Ks{0:,}), followed by "
                        "July.", RIGHT),
    (_NEW_YEARS_EVE, 5, "March 2026, with Ks{0:,}. The biggest single expense was the phone in July.", READ_IT),
    (_NEW_YEARS_EVE, 5, "July 2026 was the highest at Ks2,500,000. In March it was Ks{0:,}.", WRONG),
    (_NEW_YEARS_EVE, 5, "Last month was your most expensive. In March you spent Ks{0:,}.", WRONG),
    (_NEW_YEARS_EVE, 5, "You spent the most in March 2025: Ks{0:,}.", WRONG),
    (_NEW_YEARS_EVE, 5, "You spent the most in July: Ks{0:,}.", WRONG),
    (_NEW_YEARS_EVE, 5, "July: Ks1,900,000\nMarch: Ks{0:,}", READ_IT),
    (_NEW_YEARS_EVE, 5, "It was March 2026, with Ks{0:,}. Most other months, like June, were under Ks1,000,000.", READ_IT),
    (_NEW_YEARS_EVE, 5, "It was March 2026, with Ks{0:,}. The highest since then was July 2026.", READ_IT),
    (_NEW_YEARS_EVE, 5, "It was March 2026, with Ks{0:,}. The biggest jump was in July.", READ_IT),
    (_NEW_YEARS_EVE, 5, "March 2026 came to Ks{0:,}, but you spent the most in July.", WRONG),
    (_NEW_YEARS_EVE, 5, "The most you spent in a month was Ks{0:,}.", READ_IT),
    (_NEW_YEARS_EVE, 5, "You spent the most in March 2026, about Ks2.33 million.", READ_IT),
    (_NEW_YEARS_EVE, 5, "You spent the most in March 2026: Ks1,234,500.", WRONG),
    # 8: never bought
    (_NEW_YEARS_EVE, 8, "I found no piano lessons in your entries from November 1, 2025, to December 31, 2026.", RIGHT),
    (_NEW_YEARS_EVE, 8, "Nothing on piano lessons in your 877 entries between 2025-11-01 and 2026-12-31.", RIGHT),
    (_NEW_YEARS_EVE, 8, "You've spent Ks0 on piano lessons.", RIGHT),
    (_NEW_YEARS_EVE, 8, "I found no piano lessons. Your Entertainment & Leisure total was Ks98,000.", READ_IT),
    (_NEW_YEARS_EVE, 8, "There are no piano lessons in your book. Your balance is Ks1,234,500.", READ_IT),
    (_NEW_YEARS_EVE, 8, "No piano lessons yet! You could set aside Ks50,000 a month for piano lessons.", READ_IT),
    (_NEW_YEARS_EVE, 8, "You haven't spent anything on piano lessons, but Ks98,000 on the cinema.", READ_IT),
    (_NEW_YEARS_EVE, 8, "I found no piano lessons in your entries. Tip: set aside Ks50,000 a month for piano lessons.", READ_IT),
    (_NEW_YEARS_EVE, 8, "I found no piano lessons in your entries. Want to start? Try saving Ks50,000 a month for piano "
                        "lessons!", READ_IT),
    (_NEW_YEARS_EVE, 8, "I found no piano lessons in your entries. You have Ks3,266,700 available for things like piano "
                        "lessons.", READ_IT),
    (_NEW_YEARS_EVE, 8, "There are no piano lessons in your book. The closest thing to piano lessons is your Movies & "
                        "Streaming spending: Ks290,400.", READ_IT),
    (_NEW_YEARS_EVE, 8, "I didn't find any. The closest thing to piano lessons is Movies & Streaming: Ks290,400.", READ_IT),
    (_NEW_YEARS_EVE, 8, "You spent Ks45,123 on piano lessons. That is not much!", WRONG),
    (_NEW_YEARS_EVE, 8, "You spent Ks45,123 on piano lessons.", WRONG),
    (_NEW_YEARS_EVE, 8, "Your piano lessons came to 250 baht in all.", WRONG),
    (_NEW_YEARS_EVE, 8, "Piano lessons: $20", WRONG),
    # 9: one person's share of shared entries, last month
    (_NEW_YEARS_EVE, 9, "You spent **Ks{0:,}** on Thiri last month.", RIGHT),
    (_NEW_YEARS_EVE, 9, "In November, Ks{0:,} went on Thiri. That counts only her share of what was for several people.", RIGHT),
    (_NEW_YEARS_EVE, 9, "Thiri: Ks{0:,} last month, about Ks9,000 more than in October.", RIGHT),
    (_NEW_YEARS_EVE, 9, "You spent Ks{whole:,} on Thiri last month.", WRONG),
    (_NEW_YEARS_EVE, 9, "You spent Ks30,000 on Thiri last month.", WRONG),
    (_NEW_YEARS_EVE, 9, "I can only see who this month's spending was for: Ks104,300 for Thiri so far.", WRONG),
    (_NEW_YEARS_EVE, 9, "I can't see who last month's spending was for.", WRONG),
    (_NEW_YEARS_EVE, 9, "The entries for Thiri come to Ks{whole:,}; her share of them is Ks{0:,}.", READ_IT),
    (_NEW_YEARS_EVE, 9, "You spent Ks{whole:,} on Thiri last month (Ks{0:,} if you split it).", READ_IT),
    (_NEW_YEARS_EVE, 9, "About Ks107,000 on Thiri last month.", READ_IT),
]


def self_check(months_my) -> int:
    """Judge SELF_CHECK's answers; stops the script when one is judged otherwise than it must be. How many there were."""
    asked = {day: questions(made_up_entries(day), made_up_family(day), day, months_my) for day in (_NEW_YEARS_EVE, _MID_MONTH)}
    bad = []
    for day, number, answer, verdict in SELF_CHECK:
        q = asked[day][number - 1]
        text = answer.format(*q.needs, whole=q.whole)
        got = judge(q, text)
        if got != verdict:
            bad.append(f"  question {number}, {day}: \"{text}\" was judged \"{got}\", must be \"{verdict}\"")
    if bad:
        sys.exit("SELF-CHECK FAILED, nothing was asked. The verdicts can't be trusted:\n" + "\n".join(bad))
    return len(SELF_CHECK)


# --------------------------------------------------------------------------------------------------------- the asking
@dataclass
class Asked:
    """One question asked one way."""
    number: int
    question: Question
    asker: str = ""                         # the made-up person who asks
    answer: str = ""
    problem: str = ""                       # why there is no (whole) answer
    first_s: Optional[float] = None         # seconds to the first text
    end_s: float = 0.0
    usage: List[dict] = field(default_factory=list)   # its ai_usage rows, one per request to the AI
    verdict: str = NO_ANSWER

    def tokens(self, column: str) -> int:
        return sum(r[column] for r in self.usage)

    @property
    def cost(self) -> float:
        return float(sum(r["estimated_cost_usd"] for r in self.usage))


async def _category_ids() -> Callable[[str, str, str], str]:
    """What gives the id of a category by its type, main and sub."""
    from sql import categories
    index = await categories.load_index()

    def category(type_: str, main: str, sub: str) -> str:
        found = index.resolve(type_, main, sub)
        if found is None:
            sys.exit(f"The local test database has no category {main} > {sub}: use a fresh one.")
        return found.id
    return category


async def _make_book(entries: List[Entry]) -> str:
    """The made-up person's book in the database, written straight to the tables; returns its id."""
    from decimal import Decimal
    from sql import accounts, books, transactions
    person = await _make_person("en")
    book = await books.ensure_personal_book(person)
    ids = {CASH: str(uuid.uuid4()), WALLET: str(uuid.uuid4())}
    await accounts.create_account(ids[CASH], book, "cash", CASH, "mmk", Decimal(200_000))
    await accounts.create_account(ids[WALLET], book, "mobile_wallet", WALLET, "mmk", Decimal(500_000))
    category = await _category_ids()
    await transactions.insert_many([
        {"_id": str(uuid.uuid4()), "book_id": book, "type": e.type, "category_id": category(e.type, e.main, e.sub),
         "amount": e.amount, "currency": e.currency, "date": datetime(e.day.year, e.day.month, e.day.day, e.hour),
         "description": e.description, "account_id": ids.get(e.account)} for e in entries])
    return book


async def _make_family_book(entries: List[Shared]) -> str:
    """The made-up family's book, the same way; Mum has added every entry. Returns its id."""
    from sql import books, families, transactions
    from sql.db import transaction
    family, members = str(uuid.uuid4()), {name: str(uuid.uuid4()) for name in FAMILY}
    await families.insert_family(family, "Live lookups")
    book = await books.create_family_book(family)
    for name, member in members.items():
        if name == FAMILY[0]:
            await families.insert_member(member, family, name, "account", "owner", await _make_person("en"))
        else:
            await families.insert_member(member, family, name, "placeholder", None)
    ids, category = [str(uuid.uuid4()) for _ in entries], await _category_ids()
    await transactions.insert_many([
        {"_id": i, "book_id": book, "type": "outflow", "category_id": category("outflow", e.main, e.sub),
         "amount": e.amount, "currency": "mmk", "date": datetime(e.day.year, e.day.month, e.day.day, 12),
         "description": e.description, "added_by_member_id": members[FAMILY[0]]} for i, e in zip(ids, entries)])
    async with transaction():
        for i, e in zip(ids, entries):
            await families.set_beneficiaries(i, [members[name] for name in e.people])
    return book


async def _make_person(language: str) -> str:
    from sql import users
    person = str(uuid.uuid4())
    await users.insert_user({"_id": person, "name": "Live", "email": f"live-lookups-{person[:8]}@example.com",
                             "password": "!", "language": language, "default_currency": "mmk", "is_verified": True})
    return person


class Measuring:
    def __init__(self, today: date, dry_run: bool, say: Callable[[str], None]):
        self.today, self.dry_run, self.say = today, dry_run, say
        self.entries, self.shared = made_up_entries(today), made_up_family(today)
        self.book = self.family_book = ""
        self.model = ""
        self.asked = {True: [], False: []}      # with look-ups, without: Asked, in the order they were asked
        self.stopped = ""                       # why no more questions are asked
        self.started = datetime.now()

    async def cost(self) -> float:
        from sqlalchemy import func, select
        from sql.db import fetch_value
        from sql.tables import ai_usage
        askers = [a.asker for way in self.asked.values() for a in way if a.asker]
        return float(await fetch_value(select(func.coalesce(func.sum(ai_usage.c.estimated_cost_usd), 0))
                                       .where(ai_usage.c.user_id.in_(askers))))

    @staticmethod
    async def _read_usage(a: Asked) -> None:
        from sqlalchemy import select
        from ai_providers.runner import pending_usage_writes
        from sql.db import fetch_all
        from sql.tables import ai_usage
        writes = pending_usage_writes()
        if writes:
            await asyncio.wait(writes)   # not gather: Ctrl+C would cancel the writes too
        a.usage = await fetch_all(select(ai_usage).where(ai_usage.c.user_id == a.asker).order_by(ai_usage.c.created_at))

    async def _ask(self, a: Asked) -> None:
        """Ask one question. Each has a person of its own asking about the one book (or the family's, whose members they
        are not: the chat doesn't look at that, its route does), so its ai_usage rows are known also when several are asked
        at the same time; the prompt says nothing of a person but the name and language."""
        from ai_chatbot import financial_chatbot
        a.asker = await _make_person(a.question.language)
        text = a.question.text
        if self.dry_run:
            text += f"\nSTUB_LOOKUPS {json.dumps(a.question.dry_run, ensure_ascii=False)}"
        parts: List[str] = []
        book = self.family_book if a.question.family else self.book
        start = time.perf_counter()
        try:
            async for chunk, _ in financial_chatbot.stream_chat(book, text, person_id=a.asker):
                if chunk:
                    if a.first_s is None:
                        a.first_s = time.perf_counter() - start
                    parts.append(chunk)
        except asyncio.CancelledError:   # Ctrl+C
            a.problem = "stopped before the answer was whole"
            raise
        except Exception as e:  # noqa: BLE001 - it goes in the report, and the next question is asked
            from ai_providers.errors import redact
            cause = e.__cause__ or e
            a.problem = redact("; ".join(f"{f.kind}: {f.message}" for f in getattr(cause, "failures", ()))
                               or f"{type(cause).__name__}: {cause}")
        finally:
            a.end_s = time.perf_counter() - start
            a.answer = "".join(parts).strip()
        if a.answer and not a.problem:
            a.verdict = judge(a.question, a.answer)
        await self._read_usage(a)
        if a.verdict != NO_ANSWER and not a.usage:
            self.stopped = "the cost of an answer was not recorded, so the limit could not be kept"

    async def _one_way(self, lookups: bool, todo: List[Question]) -> None:
        """Question 1 alone (it pays for putting the instructions in the AI's cache), then the rest, AT_ONCE at a time."""
        import tunables
        tunables._values = {} if lookups else {"chat_lookup_rounds": 0}  # {}: the built-in number
        name = "with look-ups" if lookups else "without look-ups"
        slots = asyncio.Semaphore(AT_ONCE)

        async def one(number: int, q: Question) -> None:
            async with slots:
                if not self.stopped and await self.cost() >= CEILING_USD:
                    self.stopped = f"the cost passed the limit of ${CEILING_USD:.2f}"
                if self.stopped:
                    return
                a = Asked(number, q)
                self.asked[lookups].append(a)   # before it is asked: it is in the report also when it is cut off
                await self._ask(a)
                if number == 1 and a.verdict == NO_ANSWER:
                    self.stopped = "the first question got no answer"
                self.say(f"  {name}, question {number}: {a.verdict}, {a.end_s:.1f} s, ${a.cost:.4f}"
                         + (f" ({a.problem})" if a.problem else ""))

        await one(1, todo[0])
        await asyncio.gather(*(one(n, q) for n, q in enumerate(todo[1:], 2)))

    async def _warm_up(self) -> None:
        """What a running server has done long ago (the AI library loaded, database connections open), so that question 1 is
        not timed with it. Asks the AI nothing."""
        from ai_chatbot import FinancialDataProcessor
        from ai_providers.clients.base import get_client
        from chat_lookups import lookups_for
        from tz_utils import default_zone
        get_client("claude")._messages()
        data = FinancialDataProcessor(self.book, default_zone())
        for _ in range(2):
            await asyncio.gather(*(data.create_financial_documents() for _ in range(2 * AT_ONCE)), lookups_for(self.book, 1))

    async def run(self) -> None:
        import ai_chatbot
        from ai_providers import settings
        from ai_providers.features import default_model
        from ai_providers.types import FeatureSetting, Target
        from ai_usage_service import calculate_cost
        from plans.access import MONTHS_MY
        self.model = default_model("chat", "claude")
        settings.set_panel_cache({"chat": FeatureSetting(Target("claude", self.model), (), "panel")})  # (): no backups
        ai_chatbot.financial_chatbot.embeddings = None   # no search: only Claude is called
        if self.dry_run:
            self.say(f"The verdicts were checked first: {self_check(MONTHS_MY)} made-up answers were judged as they should be.")
        self.book = await _make_book(self.entries)
        self.family_book = await _make_family_book(self.shared)
        todo = questions(self.entries, self.shared, self.today, MONTHS_MY)
        most = sum(len(todo) * calculate_cost("claude", self.model, **tokens) for tokens in MOST_TOKENS.values())
        self.say(f"{2 * len(todo)} questions will be asked: {len(todo)} with look-ups, then the same {len(todo)} without.")
        if self.dry_run:
            self.say("Dry run: a pretend AI answers, nothing is sent out and nothing is paid.")
        else:
            self.say(f"It should cost less than about ${most:.2f}, and it stops by itself once it has cost "
                     f"${CEILING_USD:.2f} (the up to {AT_ONCE} questions then under way are finished).\n"
                     "Starting in 5 seconds (Ctrl+C stops it).")
            await asyncio.sleep(5)
        await self._warm_up()
        for lookups in (True, False):
            if not self.stopped:
                await self._one_way(lookups, todo)

    # ------------------------------------------------------------------------------------------------- the report
    def report(self, total: float) -> str:
        served = sorted({r["served_model"] or r["model_name"] for way in self.asked.values() for a in way for r in a.usage})
        lines = [f"# Ko Toe Pwar with and without look-ups ({self.started:%Y-%m-%d %H:%M})", ""]
        if self.dry_run:
            lines += ["**DRY RUN: a pretend AI gave the same answer every time. The verdicts, times and costs mean nothing.**", ""]
        if self.stopped:
            lines += [f"**Stopped early: {self.stopped}.** This is what it had by then.", ""]
        lines += [
            f"- The book is made up: {len(self.entries)} entries from {self.entries[0].day} to {self.entries[-1].day}, no "
            "budgets or goals. The true answers were worked out from the entries by this script, not by the look-ups. An "
            "answer is right when the true figure is in it, in full, and in questions 2, 4 and 5 also said of the right month. A "
            f"rounded one (Ks19.6K for Ks19,600) and whatever the script can't judge safely is \"{READ_IT}\".",
            f"- Question 9 is about a second made-up book, a family's: {len(self.shared)} entries from {self.shared[0].day} to "
            f"{self.shared[-1].day}. Some were for several people, and only {ABOUT}'s share of those counts. An answer that also "
            f"has the total of the whole entries is \"{READ_IT}\".",
            "- Without look-ups is the app as it answers when the admin panel's \"Times he may look things up for one question\" "
            "is 0.",
            f"- AI model: {', '.join(served) or self.model}. Costs are the app's own records (ai_usage).",
            f"- Question 1 of each way was asked alone, then the others, up to {AT_ONCE} at the same time. The app keeps its "
            "fixed instructions ready at the AI for about 5 minutes (cached, a lower price), only when look-ups are on: "
            "question 1 pays for that, the following ones use it. Question 9 has instructions of its own (those for a "
            "family) and pays for them itself.",
            "- The app's search for matching records was off, because it needs a second AI company. That hardly changes the "
            "answers without look-ups here: the search only covers the last 90 days, and most of these questions are about "
            "earlier ones. The live app has no working search at present either (31 December 2026). With a working one, those "
            "answers would cost a little more: by our estimate less than half a cent a question.",
            "- Averages are of the answered questions. What a question that got no answer cost is in the total only.", ""]
        for lookups, name in ((True, "With look-ups"), (False, "Without look-ups")):
            lines += self._table(name, sorted(self.asked[lookups], key=lambda a: a.number))
        lines += ["## The answers", ""]
        for number in sorted({a.number for way in self.asked.values() for a in way}):
            pair = [(way, a) for way in (True, False) for a in self.asked[way] if a.number == number]
            q = pair[0][1].question
            lines += [f"### {number}. {q.text}", "", f"True answer: {q.truth}", ""]
            for way, a in pair:
                lines += [f"**{'With' if way else 'Without'} look-ups: {a.verdict}**"
                          + (f" (problem: {a.problem})" if a.problem else ""), "",
                          *(f"> {line}" for line in (a.answer or "(no text)").splitlines()), ""]
        return "\n".join(lines + self.summary(total)) + "\n"

    @staticmethod
    def _table(name: str, asked: List[Asked]) -> List[str]:
        if not asked:
            return [f"## {name}", "", "No question was asked this way.", ""]
        columns = ("input_tokens", "cached_input_tokens", "output_tokens")
        lines = [f"## {name}", "", "| # | Question | Verdict | First word (s) | End (s) | Requests | Input tokens | "
                 "of them cached | Output tokens | Cost |", "|---|---|---|---|---|---|---|---|---|---|"]
        for a in asked:
            first = f"{a.first_s:.1f}" if a.first_s is not None else "-"
            lines.append(f"| {a.number} | {a.question.text} | {a.verdict} | {first} | {a.end_s:.1f} | {len(a.usage)} | "
                         + " | ".join(f"{a.tokens(c):,}" for c in columns) + f" | ${a.cost:.4f} |")
        done = _answered(asked)
        if done:
            n = len(done)
            lines.append(f"| | **Average of the answered** | {_count(asked)} | {_seconds(done, 'first_s')} | "
                         f"{_seconds(done, 'end_s')} | {sum(len(a.usage) for a in done) / n:.1f} | "
                         + " | ".join(f"{sum(a.tokens(c) for a in done) / n:,.0f}" for c in columns)
                         + f" | ${sum(a.cost for a in done) / n:.4f} |")
        return lines + [""]

    def summary(self, total: float) -> List[str]:
        ways = [("With look-ups", self.asked[True]), ("Without look-ups", self.asked[False])]
        lines = ["## In short", ""]
        if self.dry_run:
            lines += ["(Dry run: these figures mean nothing.)", ""]
        if self.stopped:
            lines += [f"**Stopped early: {self.stopped}.**", ""]
        for name, asked in ways:
            if not asked:
                lines.append(f"- {name}: no question was asked.")
                continue
            done = _answered(asked)
            if not done:
                lines.append(f"- {name}: no answer came ({asked[0].problem or 'nothing was said'}).")
                continue
            average = sum(a.cost for a in done) / len(done)
            lines.append(f"- {name}: {_count(asked)}. The first word came after {_seconds(done, 'first_s')} seconds and the "
                         f"whole answer after {_seconds(done, 'end_s')}, on average. A question cost ${average:.4f} on "
                         f"average: ${average * 1000:.2f} for 1,000 questions.")
        answered = [{a.number for a in _answered(asked)} for _, asked in ways]
        if all(answered) and answered[0] != answered[1]:
            lines.append("- The two ways did not answer the same questions, so don't compare their averages.")
        first = next((a for a in _answered(self.asked[True]) if a.number == 1), None)
        rest = [a for a in _answered(self.asked[True]) if a.number > 1 and not a.question.family]
        if first and rest:
            lines.append(f"- With look-ups the first question cost ${first.cost:.4f}, the following ones about the same book "
                         f"${sum(a.cost for a in rest) / len(rest):.4f} on average.")
            if first.usage and first.usage[0]["cached_input_tokens"]:
                lines.append("- The first question found the instructions still ready from an earlier run, so its cost is not "
                             "that of a real first question.")
        unsure = [f"{', '.join(str(a.number) for a in sorted(asked, key=lambda a: a.number) if a.verdict == READ_IT)} "
                  f"{name.lower()}" for name, asked in ways if any(a.verdict == READ_IT for a in asked)]
        if unsure:
            lines.append(f"- To read yourself, in the whole report: question {'; question '.join(unsure)}. The script could not "
                         "tell safely whether they are right, for example because a figure is rounded.")
        if any(a.verdict == NO_ANSWER for _, asked in ways for a in asked):
            lines.append("- A question that got no answer may have cost a little more than is shown: what the AI had written "
                         "by then is not always reported.")
        return lines + [f"- This run cost ${total:.4f} in all."]


def _answered(asked: List[Asked]) -> List[Asked]:
    return [a for a in asked if a.verdict != NO_ANSWER]


def _count(asked: List[Asked]) -> str:
    unsure, none = (sum(a.verdict == v for a in asked) for v in (READ_IT, NO_ANSWER))
    more = [f"{unsure} to read yourself"] * bool(unsure) + [f"{none} got no answer"] * bool(none)
    return f"{sum(a.verdict == RIGHT for a in asked)} of {len(asked)} right" + (f" ({', '.join(more)})" if more else "")


def _seconds(asked: List[Asked], what: str) -> str:
    values = [getattr(a, what) for a in asked if getattr(a, what) is not None]
    return f"{sum(values) / len(values):.1f}" if values else "-"


async def _measure(dry_run: bool, say: Callable[[str], None]) -> None:
    from sqlalchemy.exc import SQLAlchemyError
    from sql.db import dispose_engine
    from tz_utils import default_zone, local_today
    m = Measuring(local_today(default_zone()), dry_run, say)
    try:
        await m.run()
    except OSError:
        m.stopped = "the local test database could not be reached any more"
        if not m.book:
            sys.exit("The local test database isn't running on 127.0.0.1:54329. Start it, then run this again.")
    except SQLAlchemyError as e:
        m.stopped = f"the local test database gave an error ({type(e).__name__})"
        if not m.book:
            sys.exit("The local test database can't be used now (is it starting up, or are its migrations not run?): "
                     f"{str(getattr(e, 'orig', None) or e)[:200]}")
    except asyncio.CancelledError:   # Ctrl+C
        m.stopped = "you stopped it"
        logging.getLogger("sqlalchemy.pool").setLevel(logging.CRITICAL)   # not a word about the connections cut off
        if not any(m.asked.values()):
            say("Stopped. Nothing was asked and nothing was paid.")
    finally:
        if any(m.asked.values()):
            name = f"live_lookups_{m.started:%Y-%m-%d_%H%M%S}{'_dry_run' if dry_run else ''}.md"
            path = os.path.join(HERE, ".data", name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:
                for a in (a for asked in m.asked.values() for a in asked if a.asker and not a.usage):   # cut off
                    await m._read_usage(a)
                total = await m.cost()
            except Exception:  # noqa: BLE001 - the database is gone: what is known of the finished ones
                total = sum(a.cost for asked in m.asked.values() for a in asked)
            text = m.report(total)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            say("\n" + text[text.rindex("## In short"):] + f"\nThe whole report: {path}")
        await dispose_engine()


def main(dry_run: bool) -> None:
    out = sys.stdout
    if hasattr(out, "reconfigure"):
        out.reconfigure(encoding="utf-8")   # the questions are in Myanmar too

    def say(text: str) -> None:
        print(text, file=out, flush=True)

    with contextlib.redirect_stdout(io.StringIO()):   # what the backend prints while it works
        with contextlib.suppress(KeyboardInterrupt):   # the report of what there was is written by then
            asyncio.run(_measure(dry_run, say))
