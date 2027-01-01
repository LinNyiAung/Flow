"""The default category list: the content of the `categories` table on a fresh database.

Every seeded category has a permanent `key` (a fixed code word the code can rely on, never shown or edited) and every
main has an icon key (one of the app's existing category icons). Names are English, with a draft Myanmar name
(`name_my`, for a native speaker's review: docs/category-names-my-review.md); the seeder never overwrites anything that
already exists in the table.
"""
import re
from typing import Dict, List


def slug(name: str) -> str:
    """Lowercase ASCII words joined by "_" ("Food & Daily Living" -> "food_daily_living")."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


# The icon keys a main category can have: the app's category icons.
ICON_KEYS = ("restaurant", "home", "bus", "shopping_bag", "movie", "favorite", "school", "flight", "account_balance",
             "work", "trending_up", "card_giftcard", "replay", "family", "category")
DEFAULT_ICON = "category"

# (main name, main Myanmar name, icon key, [(sub name, sub Myanmar name)]) in the list's order.
_INFLOW = [
    ("Employment Income", "အလုပ်ဝင်ငွေ", "work", [
        ("Salary", "လစာ"),
        ("Overtime Pay", "အချိန်ပိုကြေး"),
        ("Bonus", "ဘောနပ်စ်"),
        ("Commission", "ကော်မရှင်"),
        ("Allowances", "ထောက်ပံ့ကြေး"),
        ("Pension", "ပင်စင်"),
    ]),
    ("Self-Employment & Business", "ကိုယ်ပိုင်အလုပ်နှင့် စီးပွားရေး", "work", [
        ("Freelance Income", "ဖရီးလန်း ဝင်ငွေ"),
        ("Business Income", "လုပ်ငန်း ဝင်ငွေ"),
        ("Side Hustle", "အပိုအလုပ်"),
        ("Royalties", "မူပိုင်ခ"),
    ]),
    ("Investment Income", "ရင်းနှီးမြှုပ်နှံမှု ဝင်ငွေ", "trending_up", [
        ("Dividends", "အမြတ်ဝေစု"),
        ("Interest Income", "အတိုး ဝင်ငွေ"),
        ("Capital Gains", "အရင်းအနှီး အမြတ်"),
        ("Crypto Gains", "ခရစ်ပ်တို အမြတ်"),
        ("Rental Income", "အငှား ဝင်ငွေ"),
    ]),
    ("Gifts & Support", "လက်ဆောင်နှင့် ထောက်ပံ့ငွေ", "card_giftcard", [
        ("Gifts Received", "ရရှိသော လက်ဆောင်"),
        ("Family Support", "မိသားစု ထောက်ပံ့ငွေ"),
        ("Wedding / Events", "မင်္ဂလာဆောင် / ပွဲများ"),
        ("Inheritance", "အမွေ"),
    ]),
    ("Refunds & Reimbursements", "ပြန်အမ်းငွေနှင့် ပြန်ရငွေ", "replay", [
        ("Tax Refund", "အခွန် ပြန်အမ်းငွေ"),
        ("Expense Reimbursement", "ကုန်ကျစရိတ် ပြန်ရငွေ"),
        ("Purchase Refund", "ဝယ်ယူမှု ပြန်အမ်းငွေ"),
        ("Insurance Claim", "အာမခံ လျော်ကြေး"),
        ("Cashback / Rewards", "ကက်ရှ်ဘက် / ဆုလာဘ်"),
    ]),
    ("Other Income", "အခြား ဝင်ငွေ", "category", [
        ("Asset Sale", "ပစ္စည်း ရောင်းရငွေ"),
        ("Prize / Lottery", "ဆုငွေ / ထီ"),
        ("Correction / Adjustment", "ပြင်ဆင်မှု / ချိန်ညှိမှု"),
        ("Other Income", "အခြား ဝင်ငွေ"),
    ]),
]
_OUTFLOW = [
    ("Food & Daily Living", "စားသောက်နှင့် နေ့စဉ်သုံး", "restaurant", [
        ("Groceries", "စားသောက်ကုန်"),
        ("Restaurants", "စားသောက်ဆိုင်"),
        ("Fast Food", "အမြန်စာ"),
        ("Coffee & Snacks", "ကော်ဖီနှင့် မုန့်"),
        ("Alcohol", "အရက်"),
    ]),
    ("Housing & Utilities", "အိမ်ရာနှင့် မီတာခများ", "home", [
        ("Rent", "အိမ်လခ"),
        ("Mortgage", "အိမ်ချေးငွေ"),
        ("Electricity", "မီးဖိုး"),
        ("Water", "ရေဖိုး"),
        ("Gas", "ဂက်စ်"),
        ("Internet", "အင်တာနက်"),
        ("Mobile Phone", "ဖုန်းဘေလ်"),
        ("Home Maintenance", "အိမ် ပြုပြင်ထိန်းသိမ်းစရိတ်"),
    ]),
    ("Transportation", "သွားလာရေး", "bus", [
        ("Fuel", "ဓာတ်ဆီ"),
        ("Public Transport", "အများသုံး ယာဉ်"),
        ("Taxi", "တက္ကစီ"),
        ("Vehicle Maintenance", "ယာဉ် ပြုပြင်ထိန်းသိမ်းစရိတ်"),
        ("Vehicle Insurance", "ယာဉ် အာမခံ"),
        ("Parking", "ကားရပ်ခ"),
        ("Toll Fees", "လမ်းကြေး"),
    ]),
    ("Shopping & Lifestyle", "ဈေးဝယ်နှင့် နေထိုင်မှု", "shopping_bag", [
        ("Clothing", "အဝတ်အထည်"),
        ("Footwear", "ဖိနပ်"),
        ("Accessories", "အသုံးအဆောင်"),
        ("Electronics", "အီလက်ထရောနစ်"),
        ("Home Supplies", "အိမ်သုံးပစ္စည်း"),
        ("Furniture", "ပရိဘောဂ"),
    ]),
    ("Entertainment & Leisure", "ဖျော်ဖြေရေးနှင့် အပန်းဖြေ", "movie", [
        ("Movies & Streaming", "ရုပ်ရှင်နှင့် စထရီးမင်း"),
        ("Games", "ဂိမ်း"),
        ("Music", "ဂီတ"),
        ("Events & Concerts", "ပွဲများနှင့် ဖျော်ဖြေပွဲ"),
        ("Hobbies", "ဝါသနာ"),
        ("Subscriptions", "လစဉ်ကြေး"),
    ]),
    ("Health & Insurance", "ကျန်းမာရေးနှင့် အာမခံ", "favorite", [
        ("Doctor Visits", "ဆရာဝန်ပြခ"),
        ("Dental", "သွားကုသခ"),
        ("Pharmacy", "ဆေးဝါး"),
        ("Health Insurance", "ကျန်းမာရေး အာမခံ"),
        ("Mental Health", "စိတ်ကျန်းမာရေး"),
        ("Fitness & Gym", "ကိုယ်လက်လေ့ကျင့်ခန်းနှင့် ဂျင်"),
    ]),
    ("Education & Self-Improvement", "ပညာရေးနှင့် ကိုယ်ရည်သွေး", "school", [
        ("Tuition Fees", "ကျောင်းလခ"),
        ("Online Courses", "အွန်လိုင်း သင်တန်း"),
        ("Books", "စာအုပ်"),
        ("Professional Development", "အလုပ်ကျွမ်းကျင်မှု မြှင့်တင်ရေး"),
        ("Workshops", "အလုပ်ရုံ ဆွေးနွေးပွဲ"),
        ("Learning Subscriptions", "သင်ယူမှု လစဉ်ကြေး"),
    ]),
    ("Family & Pets", "မိသားစုနှင့် အိမ်မွေးတိရစ္ဆာန်", "family", [
        ("Kids & Baby", "ကလေးအသုံးစရိတ်"),
        ("Elderly Care", "သက်ကြီးရွယ်အို စောင့်ရှောက်စရိတ်"),
        ("Pets", "အိမ်မွေးတိရစ္ဆာန်"),
    ]),
    ("Travel & Vacation", "ခရီးသွားနှင့် အားလပ်ရက်", "flight", [
        ("Flights", "လေယာဉ်လက်မှတ်"),
        ("Accommodation", "တည်းခိုခ"),
        ("Transport (Travel)", "ခရီးစဉ် သွားလာခ"),
        ("Food (Travel)", "ခရီးစဉ် စားသောက်စရိတ်"),
        ("Activities", "ခရီးစဉ် လှုပ်ရှားမှု"),
        ("Travel Insurance", "ခရီးသွား အာမခံ"),
    ]),
    ("Financial Expenses", "ငွေကြေးဆိုင်ရာ စရိတ်", "account_balance", [
        ("Bank Fees", "ဘဏ် ဝန်ဆောင်ခ"),
        ("Loan Repayment", "ချေးငွေ ပြန်ဆပ်ခြင်း"),
        ("Credit Card Payment", "ခရက်ဒစ်ကတ် ပေးချေမှု"),
        ("Interest Paid", "ပေးရသော အတိုး"),
        ("Taxes", "အခွန်"),
        ("Investment Fees", "ရင်းနှီးမြှုပ်နှံမှု ဝန်ဆောင်ခ"),
    ]),
    ("Business Expenses", "လုပ်ငန်း စရိတ်", "work", [
        ("Software & Tools", "ဆော့ဖ်ဝဲနှင့် ကိရိယာ"),
        ("Marketing & Ads", "ဈေးကွက်ရှာဖွေရေးနှင့် ကြော်ငြာ"),
        ("Office Supplies", "ရုံးသုံးပစ္စည်း"),
        ("Hosting & Domains", "ဟို့စ်တင်းနှင့် ဒိုမိန်း"),
        ("Business Travel", "လုပ်ငန်းခရီး"),
        ("Contractor Payments", "ကန်ထရိုက်တာ ပေးငွေ"),
    ]),
    ("Other & Adjustments", "အခြားနှင့် ချိန်ညှိမှု", "category", [
        ("Currency Exchange Loss", "ငွေလဲ ဆုံးရှုံးမှု"),
        ("Correction / Adjustment", "ပြင်ဆင်မှု / ချိန်ညှိမှု"),
        ("Miscellaneous", "အထွေထွေ"),
        ("Emergency Expenses", "အရေးပေါ် အသုံးစရိတ်"),
        ("Other Expenses", "အခြား အသုံးစရိတ်"),
    ]),
]


def _tree(type_: str, mains) -> List[dict]:
    return [{"name": name, "name_my": name_my, "key": f"{type_}:{slug(name)}", "icon": icon,
             "subs": [{"name": s, "name_my": s_my, "key": f"{type_}:{slug(name)}/{slug(s)}"} for s, s_my in subs]}
            for name, name_my, icon, subs in mains]


DEFAULT_TREE: Dict[str, List[dict]] = {"inflow": _tree("inflow", _INFLOW), "outflow": _tree("outflow", _OUTFLOW)}

# The "Other" catch-alls: where an entry goes when nothing else fits. Renamable, never hidden.
FALLBACK_KEYS = {"outflow": "outflow:other_adjustments/other_expenses", "inflow": "inflow:other_income/other_income"}

# The built-in family-transfer category ("Transfer" / "Family wallet"), one per type. Never in a picker or list.
TRANSFER_KEYS = {"inflow": "inflow:transfer/family_wallet", "outflow": "outflow:transfer/family_wallet"}
TRANSFER_MAIN_NAME, TRANSFER_SUB_NAME = "Transfer", "Family wallet"
TRANSFER_MAIN_NAME_MY, TRANSFER_SUB_NAME_MY = "ငွေလွှဲမှု", "မိသားစုပိုက်ဆံအိတ်"  # the app's own words for them
TRANSFER_ICON = "category"

# The built-in category of moves between a person's own accounts, under the same "Transfer" main, one per type.
# Never in a picker or list.
OWN_MOVE_KEYS = {"outflow": "outflow:transfer/own_accounts", "inflow": "inflow:transfer/own_accounts"}
OWN_MOVE_SUB_NAME, OWN_MOVE_SUB_NAME_MY = "Between my accounts", "ကိုယ်ပိုင်အကောင့်များအကြား"

# Every transfer sub: a row in one of them is a leg of a move, never income or spending.
ALL_TRANSFER_KEYS = set(TRANSFER_KEYS.values()) | set(OWN_MOVE_KEYS.values())

# Where a "Set real balance" correction goes: an outflow when the app shows too much, an inflow when too little.
CORRECTION_KEYS = {"outflow": "outflow:other_adjustments/correction_adjustment",
                   "inflow": "inflow:other_income/correction_adjustment"}

# Categories the code depends on: they can't be hidden.
PROTECTED_KEYS = frozenset(
    list(FALLBACK_KEYS.values()) + list(TRANSFER_KEYS.values())
    + [k.split("/")[0] for k in list(FALLBACK_KEYS.values()) + list(TRANSFER_KEYS.values())]
    + list(OWN_MOVE_KEYS.values()) + list(CORRECTION_KEYS.values()))
