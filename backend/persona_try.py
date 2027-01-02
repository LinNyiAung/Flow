"""Try it, for the admin panel's Ko Toe Pwar tab: run a draft personality and Myanmar style on a made-up sample book.

Nothing here reads a real person's data or saves anything. The sample contexts below are fixed text shaped like the real
chat and weekly-report contexts (same headings), so a draft is judged on what the AI will really be given. Usage is
recorded with no user and no book (run(..., unowned=True)).
"""
from chat_name import MARKER, NameFiller
from ai_chatbot import CHAT_MAX_TOKENS, CHAT_TEMPERATURES, financial_chatbot
from ai_providers import runner as _runner
from ai_providers.types import Prompt
from insights_service import (
    INSIGHT_MAX_TOKENS, INSIGHT_TEMPERATURE, _build_weekly_system_prompt, _checked_translation,
    _feature_prompt_call, _translation_call, _whole_report,
)
from tz_utils import local_now
from zoneinfo import ZoneInfo

_ZONE = ZoneInfo("Asia/Yangon")

_SAMPLE_NAME = "Sample"
SAMPLE_CHAT_CONTEXT = f"""User Profile:
    Name: {MARKER} (the app puts the real name there)
    Default Currency: MMK
    Language: English
    Book: Personal

    Quick Overview:
    💰 BALANCES BY CURRENCY:

MMK:
  Total Balance: Ks1,555,000.00
  💎 Allocated to Goals: Ks600,000.00
  ✨ Available Balance: Ks955,000.00
  📊 Food budget (monthly): Ks262,500.00 of Ks300,000.00 spent (87%)
  📈 Income (all time): Ks2,400,000.00
  📉 Expenses (all time): Ks845,000.00

📅 THIS MONTH:
  MMK: Income Ks1,200,000.00, Expenses Ks845,000.00

🎯 GOALS BY CURRENCY:
  MMK: 1 active, 0 achieved

📊 RUNNING BUDGETS BY CURRENCY (each listed above; they can overlap, so never add them up):
  MMK: 1 running budget(s)

    ╔══════════════════════════════════════════════════╗
                        FINANCIAL DATA
    ╚══════════════════════════════════════════════════╝

    MMK Goals:
      - New phone: Ks600,000.00 / Ks1,500,000.00 (40.0%)

    MMK Budgets:
      ⚠️ Food (monthly):
         Total: Ks262,500.00 / Ks300,000.00 (87.5%)

    MMK Spending by category this month:
      - Food: Ks262,500.00
      - Transport: Ks180,000.00
      - Rent: Ks300,000.00
      - Other: Ks102,500.00
"""

SAMPLE_WEEKLY_CONTEXT = """USER: Sample
DEFAULT CURRENCY: MMK

REPORT PERIOD (last week): the Monday-to-Sunday week before today

=== LAST WEEK'S FINANCIAL ACTIVITY ===

Total Transactions: 14

MMK:
  Income: Ks1,200,000.00
  Expenses: Ks845,000.00
  Net: Ks355,000.00
  Transactions: 14

  Top Spending Categories:
    - Rent: Ks300,000.00
    - Food: Ks262,500.00
    - Transport: Ks180,000.00


=== WEEK BEFORE LAST COMPARISON ===

MMK:
  Income: Ks1,200,000.00 → Ks1,200,000.00 (the same as the week before)
  Expenses: Ks910,000.00 → Ks845,000.00 (down 7.1% from the week before)


=== FINANCIAL GOALS STATUS ===

MMK Goals:
  - New phone: Ks600,000.00 / Ks1,500,000.00 (40.0%)


=== BUDGETS DURING LAST WEEK ===

MMK Budgets:
  ⚠️ Food (monthly):
     Total: Ks262,500.00 / Ks300,000.00 (87.5%)


Generate a comprehensive weekly financial insight report based on the above data."""


def _today() -> str:
    return local_now(_ZONE).strftime("%A, %B %d, %Y")


async def try_chat(question: str, personality: str, myanmar: str) -> str:
    """One chat answer to `question` about the sample book, with the draft texts in the system prompt."""
    today = _today()
    system = financial_chatbot._build_system_prompt(today, "normal", False, personality=personality, myanmar=myanmar)
    user = (f"{SAMPLE_CHAT_CONTEXT}\n    Today: {today}\n\n"
            "    ╔══════════════════════════════════════════════════╗\n"
            "                        USER QUESTION\n"
            "    ╚══════════════════════════════════════════════════╝\n\n"
            f"    {question}\n\n"
            "    Please provide an accurate, helpful answer based on the financial data above. Remember to write "
            "amounts with their currency sign, and consider budgets, goals, and spending together!")
    prompt = Prompt(system=system, user=user, max_tokens=CHAT_MAX_TOKENS, temperature=CHAT_TEMPERATURES["normal"])
    result = await _runner.run("chat", user_id=None, unowned=True, call=_runner.default_call(prompt, "chat"),
                               parse=lambda c: c.text)
    name = NameFiller(_SAMPLE_NAME)
    return name.feed(result.value) + name.finish()


async def try_report(personality: str, myanmar: str) -> dict:
    """A weekly report of the sample week in English with the draft personality, then its Myanmar translation with the
    draft Myanmar style (reports are English first, as in the real flow)."""
    system = _build_weekly_system_prompt(personality)
    user = f"TODAY: {_today()}\n\n{SAMPLE_WEEKLY_CONTEXT}"
    english = (await _runner.run(
        "insight_weekly", user_id=None, unowned=True, parse=_whole_report,
        call=_feature_prompt_call("insight_weekly", system, user, INSIGHT_MAX_TOKENS["insight_weekly"],
                                  INSIGHT_TEMPERATURE))).value
    translated = await _runner.run(
        "insight_translation", user_id=None, unowned=True, call=_translation_call(english, myanmar),
        parse=_checked_translation(english))
    return {"english": english, "myanmar": translated.value}
