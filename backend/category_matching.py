"""Snap AI-extracted category names onto the configured category list.

Pure helpers (no DB / network) so they can be unit-tested directly. The extraction
endpoints use them so that a near-miss category name from the model ("Food & Drinks",
"Lunch") becomes a valid category instead of making batch-create reject the batch.

Matching order (see snap_category):
1. Exact main category (case-insensitive) that is not a catch-all -> trusted; only the
   sub-category is resolved inside it (exact, keyword hint, fuzzy, word overlap, else the
   main's generic sub).
2. Otherwise the sub-category (and the given "main", which models often fill with a
   sub-category name such as "Salary" or "Subscriptions") is looked up across ALL main
   categories of the type before the main is fuzzy-matched: exact sub name, main-as-sub
   name, whole-word keyword hints, fuzzy/word-overlap sub match.
3. Fuzzy main category (generic names like "Income"/"Expenses"/"Other" never anchor here).
4. The type's catch-all ("Other Income" / "Other & Adjustments > Other Expenses").
"""
import difflib
import math
import re
from typing import Dict, List, Optional, Sequence, Tuple

from category_defaults import FALLBACK_KEYS
from category_index import CategoryIndex

_TYPE_ALIASES = {
    "inflow": "inflow", "income": "inflow", "credit": "inflow", "in": "inflow",
    "outflow": "outflow", "expense": "outflow", "expenses": "outflow", "debit": "outflow", "out": "outflow",
}

# Main-category names that carry no information: they must not anchor the match to the
# type's catch-all before the sub-category has been considered.
_GENERIC_MAINS = {
    "income", "incomes", "inflow", "inflows", "revenue", "earning", "earnings",
    "expense", "expenses", "outflow", "outflows", "spending", "spendings", "cost", "costs",
    "other", "others", "misc", "miscellaneous", "general", "uncategorized", "uncategorised",
    "unknown", "none", "n/a", "na", "null", "category", "transaction", "transactions",
    "payment", "payments", "purchase", "purchases", "bill", "bills",
    "other income", "other incomes", "other expense", "other expenses",
    "misc income", "misc expense", "misc expenses", "general expense", "general expenses",
}

# Keyword hints (sub-category inference). ASCII keywords match whole words/phrases only
# ("tea" does not match "steak", "train" does not match "training"); non-ASCII (Burmese)
# keywords match as substrings because Burmese text has no spaces between words.
# A hint only applies if its target sub-category (a key) is pickable for the transaction type, so the
# same keyword may appear for an inflow and an outflow target. Order matters: the first
# matching hint wins, so more specific phrases come first.
_SUB_HINTS: Sequence[Tuple[Tuple[str, ...], str]] = (
    # --- inflow ---
    (("tax refund", "tax return"), "inflow:refunds_reimbursements/tax_refund"),
    (("reimbursement", "reimbursed", "expense claim"), "inflow:refunds_reimbursements/expense_reimbursement"),
    (("cashback", "cash back", "reward", "rewards"), "inflow:refunds_reimbursements/cashback_rewards"),
    (("insurance claim", "insurance payout"), "inflow:refunds_reimbursements/insurance_claim"),
    (("refund", "refunds", "refunded", "money back"), "inflow:refunds_reimbursements/purchase_refund"),
    (("freelance", "freelancing", "freelancer", "upwork", "fiverr", "gig"), "inflow:self_employment_business/freelance_income"),
    (("salary", "salaries", "wage", "wages", "payroll", "paycheck", "paycheque", "pay day", "payday",
      "လစာ"), "inflow:employment_income/salary"),
    (("overtime", "ot pay"), "inflow:employment_income/overtime_pay"),
    (("bonus",), "inflow:employment_income/bonus"),
    (("commission",), "inflow:employment_income/commission"),
    (("pension",), "inflow:employment_income/pension"),
    (("side hustle", "side job", "part time", "part-time"), "inflow:self_employment_business/side_hustle"),
    (("royalty", "royalties"), "inflow:self_employment_business/royalties"),
    (("business income", "sales", "shop income"), "inflow:self_employment_business/business_income"),
    (("dividend", "dividends"), "inflow:investment_income/dividends"),
    (("interest",), "inflow:investment_income/interest_income"),
    (("rent received", "rental", "tenant"), "inflow:investment_income/rental_income"),
    (("crypto", "bitcoin"), "inflow:investment_income/crypto_gains"),
    (("gift", "gifts", "present", "red packet", "angpao", "လက်ဆောင်"), "inflow:gifts_support/gifts_received"),
    (("family support", "from mom", "from dad", "from parents", "allowance from"), "inflow:gifts_support/family_support"),
    (("allowance",), "inflow:employment_income/allowances"),
    (("lottery", "prize"), "inflow:other_income/prize_lottery"),
    # --- outflow: food ---
    (("bubble tea", "milk tea", "coffee", "tea", "cafe", "café", "latte", "snack", "snacks", "dessert",
      "ကော်ဖီ", "လက်ဖက်ရည်"), "outflow:food_daily_living/coffee_snacks"),
    (("burger", "pizza", "kfc", "mcdonald", "mcdonalds", "mcdonald's", "fast food", "fried chicken"), "outflow:food_daily_living/fast_food"),
    (("steak", "dinner", "lunch", "breakfast", "brunch", "meal", "meals", "restaurant", "restaurants",
      "grabfood", "grab food", "foodpanda", "food delivery", "eating out", "eat out", "dine", "dining", "buffet", "noodle", "noodles", "bbq", "hotpot",
      "ထမင်း", "စားသောက်ဆိုင်", "မုန့်ဟင်းခါး"), "outflow:food_daily_living/restaurants"),
    (("grocery", "groceries", "supermarket", "market", "vegetable", "vegetables", "fruit", "fruits",
      "ဈေး", "ဟင်းသီးဟင်းရွက်", "စားသုံးဆီ", "ဟင်းချက်ဆီ"), "outflow:food_daily_living/groceries"),
    (("beer", "wine", "liquor", "alcohol", "whisky", "whiskey", "ဘီယာ"), "outflow:food_daily_living/alcohol"),
    # --- outflow: transport ---
    (("fuel", "petrol", "gasoline", "diesel", "gas station", "refuel", "ဓာတ်ဆီ", "ဆီဖိုး"), "outflow:transportation/fuel"),
    (("grab", "taxi", "uber", "cab", "lyft", "ride hailing", "tuk tuk", "တက္ကစီ"), "outflow:transportation/taxi"),
    (("bus", "train", "metro", "subway", "mrt", "bts", "ferry", "ybs", "ဘတ်စ်ကား"), "outflow:transportation/public_transport"),
    (("parking",), "outflow:transportation/parking"),
    (("toll", "tolls", "expressway"), "outflow:transportation/toll_fees"),
    (("car repair", "car service", "oil change", "tyre", "tire", "mechanic"), "outflow:transportation/vehicle_maintenance"),
    # --- outflow: housing ---
    (("rent", "house rent", "room rent", "အိမ်လခ"), "outflow:housing_utilities/rent"),
    (("mortgage", "home loan"), "outflow:housing_utilities/mortgage"),
    (("electricity", "electric bill", "power bill", "electricity bill", "မီးဖိုး"), "outflow:housing_utilities/electricity"),
    (("water bill", "ရေဖိုး"), "outflow:housing_utilities/water"),
    (("internet", "wifi", "wi-fi", "broadband", "fiber", "fibre"), "outflow:housing_utilities/internet"),
    (("phone bill", "top up", "top-up", "topup", "phone credit", "mobile data", "ဖုန်းဘေလ်"), "outflow:housing_utilities/mobile_phone"),
    # --- outflow: entertainment ---
    (("netflix", "disney+", "disney plus", "hbo", "prime video", "viu", "movie", "movies", "cinema"),
     "outflow:entertainment_leisure/movies_streaming"),
    (("spotify", "youtube premium", "apple music", "icloud", "subscription", "subscriptions", "membership"),
     "outflow:entertainment_leisure/subscriptions"),
    (("game", "games", "gaming", "steam", "playstation", "xbox"), "outflow:entertainment_leisure/games"),
    (("concert", "concerts", "festival", "event ticket"), "outflow:entertainment_leisure/events_concerts"),
    # --- outflow: health / education / shopping / travel / finance ---
    (("gym", "fitness", "yoga"), "outflow:health_insurance/fitness_gym"),
    (("pharmacy", "medicine", "medicines", "drugstore"), "outflow:health_insurance/pharmacy"),
    (("doctor", "clinic", "hospital", "checkup", "check-up"), "outflow:health_insurance/doctor_visits"),
    (("dentist", "dental"), "outflow:health_insurance/dental"),
    (("tuition", "school fee", "school fees", "university fee"), "outflow:education_self_improvement/tuition_fees"),
    (("udemy", "coursera", "online course", "online courses"), "outflow:education_self_improvement/online_courses"),
    (("book", "books", "ebook"), "outflow:education_self_improvement/books"),
    (("clothes", "clothing", "shirt", "t-shirt", "dress", "jeans", "အဝတ်"), "outflow:shopping_lifestyle/clothing"),
    (("shoes", "sneakers", "footwear", "slippers"), "outflow:shopping_lifestyle/footwear"),
    (("laptop", "headphones", "gadget"), "outflow:shopping_lifestyle/electronics"),
    (("diaper", "diapers", "nappies", "baby", "babysitter", "nanny", "childcare", "daycare", "ကလေး"),
     "outflow:family_pets/kids_baby"),
    (("elderly care", "caregiver", "nursing home"), "outflow:family_pets/elderly_care"),
    (("pet", "pets", "pet food", "dog food", "cat food", "vet", "veterinary", "အိမ်မွေးတိရစ္ဆာန်"),
     "outflow:family_pets/pets"),
    (("flight", "flights", "airfare", "airline", "plane ticket"), "outflow:travel_vacation/flights"),
    (("hotel", "airbnb", "hostel", "accommodation"), "outflow:travel_vacation/accommodation"),
    (("bank fee", "bank fees", "bank charge", "service charge", "transfer fee"), "outflow:financial_expenses/bank_fees"),
    (("loan", "loan repayment", "installment", "instalment"), "outflow:financial_expenses/loan_repayment"),
    (("credit card",), "outflow:financial_expenses/credit_card_payment"),
    (("interest",), "outflow:financial_expenses/interest_paid"),
    (("tax", "taxes"), "outflow:financial_expenses/taxes"),
)

_MAIN_CUTOFF = 0.6
_SUB_CUTOFF = 0.6           # fuzzy sub match (inside a main, and across all mains)
_MAIN_AS_SUB_CUTOFF = 0.8   # stricter: the given "main" read as a sub-category name

# Words ignored by word-overlap matching (they appear in many category names).
_STOP_WORDS = {
    "other", "others", "income", "incomes", "expense", "expenses", "and", "from", "with",
    "for", "the", "misc", "miscellaneous", "general", "fees", "payment", "payments",
    "monthly", "weekly", "daily", "yearly", "annual",
}


def normalize_type(tx_type: Optional[str]) -> str:
    """Map model output like "expense"/"Income" onto inflow/outflow (default outflow)."""
    return _TYPE_ALIASES.get((tx_type or "").strip().lower(), "outflow")


def is_known_type(tx_type: Optional[str]) -> bool:
    """True when normalize_type recognised `tx_type` (False: it fell back to the outflow default)."""
    return isinstance(tx_type, str) and tx_type.strip().lower() in _TYPE_ALIASES


def _ci_lookup(value: str, options: Sequence[str]) -> Optional[str]:
    v = (value or "").strip().lower()
    if not v:
        return None
    for o in options:
        if o.lower() == v:
            return o
    return None


def _close(value: str, options: Sequence[str], cutoff: float) -> Optional[str]:
    if not value or not options:
        return None
    lowered = {o.lower(): o for o in options}
    hit = difflib.get_close_matches(value.strip().lower(), list(lowered), n=1, cutoff=cutoff)
    return lowered[hit[0]] if hit else None


def _stem(word: str) -> str:
    """Very light plural stemming so "gifts" ~ "gift", "refunds" ~ "refund"."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _words(value: str) -> set:
    cleaned = "".join(ch.lower() if ch.isalnum() else " " for ch in (value or ""))
    return {_stem(w) for w in cleaned.split() if len(w) >= 4 and w not in _STOP_WORDS}


def _word_overlap(value: str, options: Sequence[str]) -> Optional[str]:
    """Option sharing the most significant words with value (e.g. "Food" -> "Food & Daily Living")."""
    words = _words(value)
    if not words:
        return None
    best, best_score = None, 0
    for o in options:
        score = len(words & _words(o))
        if score > best_score:
            best, best_score = o, score
    return best


_KEYWORD_RE_CACHE: Dict[str, "re.Pattern"] = {}


def _keyword_in(keyword: str, text_lower: str) -> bool:
    """Whole-word/phrase match for ASCII keywords, substring match for non-ASCII ones."""
    if not keyword.isascii():
        return keyword in text_lower
    pattern = _KEYWORD_RE_CACHE.get(keyword)
    if pattern is None:
        pattern = re.compile(r"(?<![a-z0-9])" + re.escape(keyword) + r"(?![a-z0-9])")
        _KEYWORD_RE_CACHE[keyword] = pattern
    return pattern.search(text_lower) is not None


def _hint(text: str, available: Sequence[str], hint_names: Dict[str, str]) -> Optional[str]:
    """Sub-category suggested by a keyword hint in `text`, if that sub is in `available`. `hint_names` maps the hints'
    sub keys to the pickable subs' current names."""
    if not text or not available:
        return None
    low = text.strip().lower()
    for keywords, target in _SUB_HINTS:
        hit = _ci_lookup(hint_names.get(target, ""), available)
        if hit and any(_keyword_in(k, low) for k in keywords):
            return hit
    return None


def _sub_in_main(sub: str, subs: Sequence[str], hint_names: Dict[str, str]) -> Optional[str]:
    """Best sub-category inside one main category: exact, keyword hint, fuzzy, word overlap."""
    if not sub or not subs:
        return None
    return (
        _ci_lookup(sub, subs)
        or _hint(sub, subs, hint_names)
        or _close(sub, subs, _SUB_CUTOFF)
        or _word_overlap(sub, subs)
    )


def _generic_sub(subs: Sequence[str]) -> Optional[str]:
    """Catch-all sub of a main category ("Other ..."/"Miscellaneous"), else its first sub."""
    for s in subs:
        low = s.lower()
        if "other" in low or "misc" in low:
            return s
    return subs[0] if subs else None


def _is_generic_main(name: str) -> bool:
    low = " ".join((name or "").strip().lower().replace("&", " ").replace("/", " ").split())
    return not low or low in _GENERIC_MAINS


def snap_category(
    tx_type: str,
    main_category: Optional[str],
    sub_category: Optional[str],
    index: CategoryIndex,
) -> Tuple[str, str, bool]:
    """
    Return (main, sub, adjusted) where main/sub name a category a person can pick for this transaction type
    (`index.visible_tree`) and adjusted=True if they changed. The type's catch-all (FALLBACK_KEYS) is where nothing fits.
    If the type has no pickable categories (not configured), the input is returned unchanged.
    """
    main_in = (main_category or "").strip()
    sub_in = (sub_category or "").strip()
    tx_type = normalize_type(tx_type)
    categories = index.visible_tree(tx_type)
    if not categories:
        return main_in, sub_in, False
    hint_names = {c.key: c.name for m in index.tree(tx_type, include_hidden=False)
                  for c in index.subs_of(m.id) if c.key and index.selectable(c.id)}

    mains = list(categories)

    def result(m: str, s: str) -> Tuple[str, str, bool]:
        return m, s, (m != main_category or s != sub_category)

    def subs_of(m: str) -> List[str]:
        return list(categories.get(m) or [])

    # sub name -> its main (first main wins if a name is used twice)
    sub_owner: Dict[str, str] = {}
    for m in mains:
        for s in subs_of(m):
            sub_owner.setdefault(s, m)
    all_subs = list(sub_owner)

    fallback = index.by_key(FALLBACK_KEYS[tx_type])  # by key: it keeps working after the catch-all is renamed
    fb_main_name, fb_sub_name = index.main_of(fallback.id).name, fallback.name
    fb_main = _ci_lookup(fb_main_name, mains) or mains[-1]

    generic_main = _is_generic_main(main_in)
    exact_main = _ci_lookup(main_in, mains) if main_in else None

    # 1. A specific exact main is trusted: resolve the sub inside it only.
    if exact_main is not None and exact_main != fb_main and not generic_main:
        subs = subs_of(exact_main)
        if not subs:
            return result(exact_main, sub_in or exact_main)  # main without sub-categories accepts any sub
        return result(exact_main, _sub_in_main(sub_in, subs, hint_names) or _generic_sub(subs))

    # 2a. Sub-category name found under some main category -> infer the main from it.
    if sub_in:
        hit = _ci_lookup(sub_in, all_subs)
        if hit:
            return result(sub_owner[hit], hit)

    # 2b. The given "main" is really a sub-category name ("Salary", "Subscriptions").
    if main_in and exact_main is None and not generic_main:
        as_sub = _ci_lookup(main_in, all_subs) or _close(main_in, all_subs, _MAIN_AS_SUB_CUTOFF)
        if as_sub:
            owner = sub_owner[as_sub]
            inner = _ci_lookup(sub_in, subs_of(owner)) if sub_in else None
            return result(owner, inner or as_sub)

    # 2c. Whole-word keyword hints (sub first, then a non-generic main).
    for text in (sub_in, "" if generic_main else main_in):
        target = _hint(text, all_subs, hint_names)
        if target:
            return result(sub_owner[target], target)

    # 3. Fuzzy main (never for generic names); its subs are preferred for a fuzzy sub match.
    fuzzy_main = None
    if exact_main is None and main_in and not generic_main:
        fuzzy_main = _close(main_in, mains, _MAIN_CUTOFF) or _word_overlap(main_in, mains)

    if sub_in:
        if fuzzy_main and subs_of(fuzzy_main):
            fm_subs = subs_of(fuzzy_main)
            hit = _close(sub_in, fm_subs, _SUB_CUTOFF) or _word_overlap(sub_in, fm_subs)
            if hit:
                return result(fuzzy_main, hit)
        hit = _close(sub_in, all_subs, _SUB_CUTOFF) or _word_overlap(sub_in, all_subs)
        if hit:
            return result(sub_owner[hit], hit)

    if fuzzy_main is not None:
        subs = subs_of(fuzzy_main)
        if not subs:
            return result(fuzzy_main, sub_in or fuzzy_main)
        return result(fuzzy_main, _generic_sub(subs))

    # An exact but catch-all main ("Other Income") is used only now, after the sub failed.
    if exact_main is not None:
        subs = subs_of(exact_main)
        if not subs:
            return result(exact_main, sub_in or exact_main)
        return result(exact_main, _sub_in_main(sub_in, subs, hint_names) or _ci_lookup(fb_sub_name, subs) or _generic_sub(subs))

    # 4. Nothing matched: the type's catch-all category.
    fb_subs = subs_of(fb_main)
    if not fb_subs:
        return result(fb_main, fb_sub_name)
    return result(fb_main, _ci_lookup(fb_sub_name, fb_subs) or _generic_sub(fb_subs))


def parse_positive_amount(value) -> Tuple[Optional[float], bool]:
    """(amount, sign_flipped): abs() of a finite non-zero number, or (None, False) if unusable."""
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None, False
    if not math.isfinite(amount) or amount == 0:
        return None, False
    return abs(amount), amount < 0
