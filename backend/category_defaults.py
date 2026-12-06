"""The default category list: the content of the `categories` table on a fresh database.

Every seeded category has a permanent `key` (a fixed code word the code can rely on, never shown or edited) and every
main has an icon key (one of the app's existing category icons). Names are English; the seeder never overwrites
anything that already exists in the table.
"""
import re
from typing import Dict, List


def slug(name: str) -> str:
    """Lowercase ASCII words joined by "_" ("Food & Daily Living" -> "food_daily_living")."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


# (main name, icon key, [sub names]) in the list's order.
_INFLOW = [
    ("Employment Income", "work", ["Salary", "Overtime Pay", "Bonus", "Commission", "Allowances", "Pension"]),
    ("Self-Employment & Business", "work", ["Freelance Income", "Business Income", "Side Hustle", "Royalties"]),
    ("Investment Income", "trending_up",
     ["Dividends", "Interest Income", "Capital Gains", "Crypto Gains", "Rental Income"]),
    ("Gifts & Support", "card_giftcard", ["Gifts Received", "Family Support", "Wedding / Events", "Inheritance"]),
    ("Refunds & Reimbursements", "replay",
     ["Tax Refund", "Expense Reimbursement", "Purchase Refund", "Insurance Claim", "Cashback / Rewards"]),
    ("Other Income", "category", ["Asset Sale", "Prize / Lottery", "Other Income"]),
]
_OUTFLOW = [
    ("Food & Daily Living", "restaurant", ["Groceries", "Restaurants", "Fast Food", "Coffee & Snacks", "Alcohol"]),
    ("Housing & Utilities", "home",
     ["Rent", "Mortgage", "Electricity", "Water", "Gas", "Internet", "Mobile Phone", "Home Maintenance"]),
    ("Transportation", "bus",
     ["Fuel", "Public Transport", "Taxi", "Vehicle Maintenance", "Vehicle Insurance", "Parking", "Toll Fees"]),
    ("Shopping & Lifestyle", "shopping_bag",
     ["Clothing", "Footwear", "Accessories", "Electronics", "Home Supplies", "Furniture"]),
    ("Entertainment & Leisure", "movie",
     ["Movies & Streaming", "Games", "Music", "Events & Concerts", "Hobbies", "Subscriptions"]),
    ("Health & Insurance", "favorite",
     ["Doctor Visits", "Dental", "Pharmacy", "Health Insurance", "Mental Health", "Fitness & Gym"]),
    ("Education & Self-Improvement", "school",
     ["Tuition Fees", "Online Courses", "Books", "Professional Development", "Workshops", "Learning Subscriptions"]),
    ("Travel & Vacation", "flight",
     ["Flights", "Accommodation", "Transport (Travel)", "Food (Travel)", "Activities", "Travel Insurance"]),
    ("Financial Expenses", "account_balance",
     ["Bank Fees", "Loan Repayment", "Credit Card Payment", "Interest Paid", "Taxes", "Investment Fees"]),
    ("Business Expenses", "work",
     ["Software & Tools", "Marketing & Ads", "Office Supplies", "Hosting & Domains", "Business Travel",
      "Contractor Payments"]),
    ("Other & Adjustments", "category",
     ["Cash Withdrawal", "Currency Exchange Loss", "Correction / Adjustment", "Miscellaneous", "Emergency Expenses",
      "Other Expenses"]),
]


def _tree(type_: str, mains) -> List[dict]:
    return [{"name": name, "key": f"{type_}:{slug(name)}", "icon": icon,
             "subs": [{"name": s, "key": f"{type_}:{slug(name)}/{slug(s)}"} for s in subs]}
            for name, icon, subs in mains]


DEFAULT_TREE: Dict[str, List[dict]] = {"inflow": _tree("inflow", _INFLOW), "outflow": _tree("outflow", _OUTFLOW)}

# The "Other" catch-alls: where an entry goes when nothing else fits. Renamable, never hidden.
FALLBACK_KEYS = {"outflow": "outflow:other_adjustments/other_expenses", "inflow": "inflow:other_income/other_income"}

# The built-in family-transfer category ("Transfer" / "Family wallet"), one per type. Never in a picker or list.
TRANSFER_KEYS = {"inflow": "inflow:transfer/family_wallet", "outflow": "outflow:transfer/family_wallet"}
TRANSFER_MAIN_NAME, TRANSFER_SUB_NAME = "Transfer", "Family wallet"
TRANSFER_ICON = "category"

# Categories the code depends on: they can't be hidden.
PROTECTED_KEYS = frozenset(
    list(FALLBACK_KEYS.values()) + list(TRANSFER_KEYS.values())
    + [k.split("/")[0] for k in list(FALLBACK_KEYS.values()) + list(TRANSFER_KEYS.values())])
