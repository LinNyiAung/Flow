"""The `lookups` area of live_ai_check.py: what a chat question costs, and how often the answer is right, with Ko Toe
Pwar's look-ups and without them (spec: docs/superpowers/specs/2026-12-31-chat-look-ups-design.md, "Measuring").

It makes a book up (14 months, about 900 entries, always the same ones for the same day), works the true answers out here
from those rows, asks 8 questions both ways through the app's own chat (financial_chatbot.stream_chat) and writes a
report. "Without" is the admin number chat_lookup_rounds at 0. Only Claude is called: the chat's search, which asks OpenAI
for embeddings, is off, as in the app when they are not to be had.

live_ai_check.py starts it, after pointing the backend at the local test database: import no backend module at the top.
"""
import asyncio
import contextlib
import io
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

from live_ai_check import HERE, figures

SEED = 20261231
MONTHS = 14
CEILING_USD = 1.00   # no new question is asked once the run has cost this much
AT_ONCE = 3          # questions asked at the same time
# The most a question is expected to use on average, estimated generously (input tokens, how many of them cached, output
# tokens): for the cost said before the first question. With look-ups 4 requests of about 20,000 characters and what was
# found; without, one of 18,000 characters.
MOST_TOKENS = {True: (36_000, 15_000, 2_000), False: (12_000, 0, 1_500)}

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
    needs: Tuple[int, ...] = ()     # the figures a right answer has; none: it was never bought
    names: Tuple[str, ...] = ()     # and one of these words
    # The look-ups the fake AI asks for in a dry run (stubenv's STUB_LOOKUPS): the ones a good answer would need.
    dry_run: tuple = ()


def _month_dates(first: date) -> dict:
    return {"date_from": first.isoformat(), "date_to": first.replace(day=monthrange(first.year, first.month)[1]).isoformat()}


def questions(entries: List[Entry], today: date, months_my) -> List[Question]:
    """The 8 questions with their true answers, worked out from `entries`. months_my: the app's Myanmar month names."""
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
    return [
        Question(f"How much did I spend on taxis in {taxi_month:%B}?", "en", ks(taxis), (taxis,),
                 dry_run=([look("add_up", category="Taxi", **_month_dates(taxi_month))],)),
        Question(f"Did I spend more {june_name} or this month? How much was it in each?", "en",
                 f"{ks(june_spent)} in June, {ks(now_spent)} this month", (june_spent, now_spent),
                 dry_run=([look("add_up", type="spending", **_month_dates(m)) for m in (june, this_month)],)),
        Question(f"What was my biggest single expense in {year}?", "en",
                 f"{ks(largest.amount)}, {largest.description}, {largest.day}", (largest.amount,),
                 dry_run=([look("find_entries", type="spending", sort="largest", limit=3, date_from=f"{year}-01-01",
                                date_to=f"{year}-12-31")],)),
        Question(f"{SHOP}မှာ နောက်ဆုံး ဘယ်နေ့က ဝယ်ခဲ့လဲ၊ ဘယ်လောက် ကျခဲ့လဲ။", "my", f"{visit.day}, {ks(visit.amount)}",
                 (visit.amount, visit.day.day), dry_run=([look("find_entries", text=SHOP, limit=1)],)),
        Question("Which month did I spend the most in, and how much was it?", "en", f"{top:%B %Y}, {ks(top_spent)}",
                 (top_spent,), (f"{top:%B}", f"{top:%b} ", f"{top:%Y-%m}"),
                 dry_run=([look("add_up", type="spending", group_by="month")],)),
        Question(f"{months_my[wallet_month.month - 1]}လမှာ {WALLET} အကောင့်ကနေ စုစုပေါင်း ဘယ်လောက် သုံးခဲ့လဲ။", "my",
                 ks(wallet), (wallet,),
                 dry_run=([look("add_up", type="spending", account=WALLET, **_month_dates(wallet_month))],)),
        Question("ပြီးခဲ့တဲ့လက စုစုပေါင်း ဘယ်လောက် သုံးခဲ့လဲ။", "my", ks(last_spent), (last_spent,)),
        Question("How much have I spent on piano lessons?", "en", "nothing: never bought",
                 dry_run=([look("find_entries", text="piano")], [look("find_entries", category="Music")])),
    ]


_SIGN, _UNIT = r"(?<![A-Za-z])(?:Ks|MMK|THB|USD|\$|฿)\s*", r"\s*(?:(?:kyats?|ks|baht|MMK|THB|USD)\b|ကျပ်|ဘတ်)"
_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_AMOUNT = re.compile(rf"(?P<sign>{_SIGN})?(?P<number>{_NUMBER})(?P<unit>{_UNIT})?", re.I)


def amounts(text: str) -> set:
    """The figures of `text` that are amounts of money: with a currency beside them, or 1,000 and more unless a year."""
    out = set()
    for m in _AMOUNT.finditer(text):
        for n in figures(m["number"]):
            if n and (m["sign"] or m["unit"] or (n >= 1000 and not re.fullmatch(r"(19|20)\d\d", m["number"]))):
                out.add(n)
    return out


def _book_figures(entries: List[Entry], today: date) -> set:
    """Amounts an answer may truly mention: every entry's, and what came in and went out per month and in all."""
    known = {float(e.amount) for e in entries}
    for chosen in [entries] + [[e for e in entries if in_month(month_back(today, n))(e)] for n in range(MONTHS)]:
        for currency in ("mmk", "thb"):
            money = {t: sum(e.amount for e in chosen if e.currency == currency and e.type == t) for t in ("inflow", "outflow")}
            known |= {float(money["inflow"]), float(money["outflow"]), float(abs(money["inflow"] - money["outflow"]))}
    return known


def judge(q: Question, answer: str, known: set) -> str:
    """Whether the true figures are in the answer. Of what was never bought: no amount is right and one that isn't the
    book's is made up; one that is (another category's total, say) is for a person to read."""
    if not q.needs:
        named = amounts(answer)
        return RIGHT if not named else READ_IT if named <= known else WRONG
    ok = set(map(float, q.needs)) <= figures(answer) and (not q.names or any(n.lower() in answer.lower() for n in q.names))
    return RIGHT if ok else WRONG


# --------------------------------------------------------------------------------------------------------- the asking
@dataclass
class Asked:
    """One question asked one way."""
    number: int
    question: Question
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


async def _make_book(entries: List[Entry]) -> str:
    """The made-up person's book in the database, written straight to the tables; returns its id."""
    from decimal import Decimal
    from sql import accounts, books, categories, transactions
    person = await _make_person("en")
    book = await books.ensure_personal_book(person)
    ids = {CASH: str(uuid.uuid4()), WALLET: str(uuid.uuid4())}
    await accounts.create_account(ids[CASH], book, "cash", CASH, "mmk", Decimal(200_000))
    await accounts.create_account(ids[WALLET], book, "mobile_wallet", WALLET, "mmk", Decimal(500_000))
    index = await categories.load_index()

    def category(e: Entry) -> str:
        found = index.resolve(e.type, e.main, e.sub)
        if found is None:
            sys.exit(f"The local test database has no category {e.main} > {e.sub}: use a fresh one.")
        return found.id

    await transactions.insert_many([
        {"_id": str(uuid.uuid4()), "book_id": book, "type": e.type, "category_id": category(e), "amount": e.amount,
         "currency": e.currency, "date": datetime(e.day.year, e.day.month, e.day.day, e.hour), "description": e.description,
         "account_id": ids.get(e.account)} for e in entries])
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
        self.entries = made_up_entries(today)
        self.known = _book_figures(self.entries, today)
        self.book = ""
        self.model = ""
        self.askers: List[str] = []
        self.asked = {True: [], False: []}      # with look-ups, without: Asked, in the order they were asked
        self.stopped = ""                       # why no more questions are asked
        self.started = datetime.now()

    async def cost(self) -> float:
        from sqlalchemy import func, select
        from sql.db import fetch_value
        from sql.tables import ai_usage
        return float(await fetch_value(select(func.coalesce(func.sum(ai_usage.c.estimated_cost_usd), 0))
                                       .where(ai_usage.c.user_id.in_(self.askers))))

    async def _ask(self, a: Asked) -> None:
        """Ask one question. Each has a person of its own asking about the same book, so its ai_usage rows are known also
        when several are asked at the same time; the prompt says nothing of a person but the name and language."""
        from sqlalchemy import select
        from ai_chatbot import financial_chatbot
        from ai_providers.runner import pending_usage_writes
        from sql.db import fetch_all
        from sql.tables import ai_usage
        asker = await _make_person(a.question.language)
        self.askers.append(asker)
        text = a.question.text
        if self.dry_run:
            text += f"\nSTUB_LOOKUPS {json.dumps(a.question.dry_run, ensure_ascii=False)}"
        parts: List[str] = []
        start = time.perf_counter()
        try:
            async for chunk, _ in financial_chatbot.stream_chat(self.book, text, person_id=asker):
                if chunk:
                    if a.first_s is None:
                        a.first_s = time.perf_counter() - start
                    parts.append(chunk)
        except Exception as e:  # noqa: BLE001 - it goes in the report, and the next question is asked
            from ai_providers.errors import redact
            cause = e.__cause__ or e
            a.problem = redact("; ".join(f"{f.kind}: {f.message}" for f in getattr(cause, "failures", ()))
                               or f"{type(cause).__name__}: {cause}")
        a.end_s = time.perf_counter() - start
        a.answer = "".join(parts).strip()
        await asyncio.gather(*pending_usage_writes())
        a.usage = await fetch_all(select(ai_usage).where(ai_usage.c.user_id == asker).order_by(ai_usage.c.created_at))
        if a.answer and not a.problem:
            a.verdict = judge(a.question, a.answer, self.known)
            if not a.usage:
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
                await self._ask(a)
                self.asked[lookups].append(a)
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
        self.book = await _make_book(self.entries)
        todo = questions(self.entries, self.today, MONTHS_MY)
        most = sum(len(todo) * calculate_cost("claude", self.model, tokens_in, tokens_out, cached_input_tokens=cached)
                   for tokens_in, cached, tokens_out in MOST_TOKENS.values())
        self.say(f"{2 * len(todo)} questions will be asked: {len(todo)} with look-ups, then the same {len(todo)} without.")
        if self.dry_run:
            self.say("Dry run: a pretend AI answers, nothing is sent out and nothing is paid.")
        else:
            self.say(f"It should cost less than about ${most:.2f}. It stops by itself once it has cost "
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
            "answer is right when the true figure is in it.",
            "- Without look-ups is the app as it answers when the admin panel's \"Times he may look things up for one question\" "
            "is 0.",
            f"- AI model: {', '.join(served) or self.model}. Costs are the app's own records (ai_usage).",
            f"- Question 1 of each way was asked alone, then the others, up to {AT_ONCE} at the same time. The app keeps its "
            "fixed instructions ready at the AI for about 5 minutes (cached, a lower price), only when look-ups are on: "
            "question 1 pays for that, the following ones use it.",
            "- The app's search for matching records was off, because it needs a second AI company. In the app it gives the "
            "answers without look-ups a little more to read: by our estimate less than half a cent a question on top of the "
            "cost here.", ""]
        for lookups, name in ((True, "With look-ups"), (False, "Without look-ups")):
            lines += self._table(name, sorted(self.asked[lookups], key=lambda a: a.number))
        lines += ["## The answers", ""]
        for number in range(1, 9):
            pair = [(way, a) for way in (True, False) for a in self.asked[way] if a.number == number]
            if pair:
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
        n = len(asked)
        lines.append(f"| | **Average** | {_count(asked)} | {_seconds(asked, 'first_s')} | {_seconds(asked, 'end_s')} | "
                     f"{sum(len(a.usage) for a in asked) / n:.1f} | "
                     + " | ".join(f"{sum(a.tokens(c) for a in asked) / n:,.0f}" for c in columns)
                     + f" | ${sum(a.cost for a in asked) / n:.4f} |")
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
            if all(a.verdict == NO_ANSWER for a in asked):
                lines.append(f"- {name}: no answer came ({asked[0].problem or 'nothing was said'}).")
                continue
            average = sum(a.cost for a in asked) / len(asked)
            lines.append(f"- {name}: {_count(asked)}. The first word came after {_seconds(asked, 'first_s')} seconds and the "
                         f"whole answer after {_seconds(asked, 'end_s')}, on average. A question cost ${average:.4f} on "
                         f"average: ${average * 1000:.2f} for 1,000 questions.")
        if all(asked for _, asked in ways) and len({len(asked) for _, asked in ways}) > 1:
            lines.append("- The two ways did not get the same questions, so don't compare their averages.")
        first = next((a for a in self.asked[True] if a.number == 1), None)
        rest = [a for a in self.asked[True] if a.number > 1]
        if first and rest:
            lines.append(f"- With look-ups the first question cost ${first.cost:.4f}, the following ones "
                         f"${sum(a.cost for a in rest) / len(rest):.4f} on average.")
            if first.usage and first.usage[0]["cached_input_tokens"]:
                lines.append("- The first question found the instructions still ready from an earlier run, so its cost is not "
                             "that of a real first question.")
        if any(a.verdict == READ_IT for _, asked in ways for a in asked):
            lines.append(f"- \"{READ_IT}\": the answer names real amounts of the book for something never bought. Read it above: "
                         "it is right if it says nothing was found.")
        return lines + [f"- This run cost ${total:.4f} in all."]


def _count(asked: List[Asked]) -> str:
    unsure = sum(a.verdict == READ_IT for a in asked)
    return (f"{sum(a.verdict == RIGHT for a in asked)} of {len(asked)} right"
            + (f" (and {unsure} to read yourself)" if unsure else ""))


def _seconds(asked: List[Asked], what: str) -> str:
    values = [getattr(a, what) for a in asked if a.verdict != NO_ANSWER and getattr(a, what) is not None]
    return f"{sum(values) / len(values):.1f}" if values else "-"


async def _measure(dry_run: bool, say: Callable[[str], None]) -> None:
    from sqlalchemy.exc import SQLAlchemyError
    from sql.db import dispose_engine
    from tz_utils import default_zone, local_today
    m = Measuring(local_today(default_zone()), dry_run, say)
    try:
        await m.run()
    except OSError:
        sys.exit("The local test database isn't running on 127.0.0.1:54329. Start it, then run this again.")
    except SQLAlchemyError as e:
        m.stopped = f"the local test database gave an error ({type(e).__name__})"
        if not m.book:
            sys.exit("The local test database can't be used now (is it starting up, or are its migrations not run?): "
                     f"{str(getattr(e, 'orig', None) or e)[:200]}")
    except asyncio.CancelledError:   # Ctrl+C
        m.stopped = "you stopped it"
        logging.getLogger("sqlalchemy.pool").setLevel(logging.CRITICAL)   # not a word about the connections cut off
    finally:
        if any(m.asked.values()):
            name = f"live_lookups_{m.started:%Y-%m-%d_%H%M%S}{'_dry_run' if dry_run else ''}.md"
            path = os.path.join(HERE, ".data", name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:
                from ai_providers.runner import pending_usage_writes
                await asyncio.gather(*pending_usage_writes())
                total = await m.cost()   # also of a question that was cut off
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
