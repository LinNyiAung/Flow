"""category names: draft Myanmar names for the seeded categories

Data only. Sets `name_my` on every seeded category (found by its permanent key) whose name_my is still NULL, so a
Myanmar name an admin has already set is never overwritten. The names are drafts for a native speaker's review
(docs/category-names-my-review.md); a fresh database gets the same drafts from the seeder (category_defaults.py).
Downgrade clears name_my only where it still equals the draft.

Revision ID: e7c1a9d3b5f8
Revises: d8a4f6c2b9e3
Create Date: 2026-12-08 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e7c1a9d3b5f8'
down_revision: Union[str, None] = 'd8a4f6c2b9e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# A frozen copy of the drafts (this migration must not import the application's defaults, which change): key -> name.
NAMES_MY = {
    "inflow:employment_income": "အလုပ်ဝင်ငွေ",
    "inflow:employment_income/salary": "လစာ",
    "inflow:employment_income/overtime_pay": "အချိန်ပိုကြေး",
    "inflow:employment_income/bonus": "ဘောနပ်စ်",
    "inflow:employment_income/commission": "ကော်မရှင်",
    "inflow:employment_income/allowances": "ထောက်ပံ့ကြေး",
    "inflow:employment_income/pension": "ပင်စင်",
    "inflow:self_employment_business": "ကိုယ်ပိုင်အလုပ်နှင့် စီးပွားရေး",
    "inflow:self_employment_business/freelance_income": "ဖရီးလန်း ဝင်ငွေ",
    "inflow:self_employment_business/business_income": "လုပ်ငန်း ဝင်ငွေ",
    "inflow:self_employment_business/side_hustle": "အပိုအလုပ်",
    "inflow:self_employment_business/royalties": "မူပိုင်ခ",
    "inflow:investment_income": "ရင်းနှီးမြှုပ်နှံမှု ဝင်ငွေ",
    "inflow:investment_income/dividends": "အမြတ်ဝေစု",
    "inflow:investment_income/interest_income": "အတိုး ဝင်ငွေ",
    "inflow:investment_income/capital_gains": "အရင်းအနှီး အမြတ်",
    "inflow:investment_income/crypto_gains": "ခရစ်ပ်တို အမြတ်",
    "inflow:investment_income/rental_income": "အငှား ဝင်ငွေ",
    "inflow:gifts_support": "လက်ဆောင်နှင့် ထောက်ပံ့ငွေ",
    "inflow:gifts_support/gifts_received": "ရရှိသော လက်ဆောင်",
    "inflow:gifts_support/family_support": "မိသားစု ထောက်ပံ့ငွေ",
    "inflow:gifts_support/wedding_events": "မင်္ဂလာဆောင် / ပွဲများ",
    "inflow:gifts_support/inheritance": "အမွေ",
    "inflow:refunds_reimbursements": "ပြန်အမ်းငွေနှင့် ပြန်ရငွေ",
    "inflow:refunds_reimbursements/tax_refund": "အခွန် ပြန်အမ်းငွေ",
    "inflow:refunds_reimbursements/expense_reimbursement": "ကုန်ကျစရိတ် ပြန်ရငွေ",
    "inflow:refunds_reimbursements/purchase_refund": "ဝယ်ယူမှု ပြန်အမ်းငွေ",
    "inflow:refunds_reimbursements/insurance_claim": "အာမခံ လျော်ကြေး",
    "inflow:refunds_reimbursements/cashback_rewards": "ကက်ရှ်ဘက် / ဆုလာဘ်",
    "inflow:other_income": "အခြား ဝင်ငွေ",
    "inflow:other_income/asset_sale": "ပစ္စည်း ရောင်းရငွေ",
    "inflow:other_income/prize_lottery": "ဆုငွေ / ထီ",
    "inflow:other_income/other_income": "အခြား ဝင်ငွေ",
    "inflow:transfer": "ငွေလွှဲမှု",
    "inflow:transfer/family_wallet": "မိသားစုပိုက်ဆံအိတ်",
    "outflow:food_daily_living": "စားသောက်နှင့် နေ့စဉ်သုံး",
    "outflow:food_daily_living/groceries": "စားသောက်ကုန်",
    "outflow:food_daily_living/restaurants": "စားသောက်ဆိုင်",
    "outflow:food_daily_living/fast_food": "အမြန်စာ",
    "outflow:food_daily_living/coffee_snacks": "ကော်ဖီနှင့် မုန့်",
    "outflow:food_daily_living/alcohol": "အရက်",
    "outflow:housing_utilities": "အိမ်ရာနှင့် မီတာခများ",
    "outflow:housing_utilities/rent": "အိမ်လခ",
    "outflow:housing_utilities/mortgage": "အိမ်ချေးငွေ",
    "outflow:housing_utilities/electricity": "မီးဖိုး",
    "outflow:housing_utilities/water": "ရေဖိုး",
    "outflow:housing_utilities/gas": "ဂက်စ်",
    "outflow:housing_utilities/internet": "အင်တာနက်",
    "outflow:housing_utilities/mobile_phone": "ဖုန်းဘေလ်",
    "outflow:housing_utilities/home_maintenance": "အိမ် ပြုပြင်ထိန်းသိမ်းစရိတ်",
    "outflow:transportation": "သွားလာရေး",
    "outflow:transportation/fuel": "ဓာတ်ဆီ",
    "outflow:transportation/public_transport": "အများသုံး ယာဉ်",
    "outflow:transportation/taxi": "တက္ကစီ",
    "outflow:transportation/vehicle_maintenance": "ယာဉ် ပြုပြင်ထိန်းသိမ်းစရိတ်",
    "outflow:transportation/vehicle_insurance": "ယာဉ် အာမခံ",
    "outflow:transportation/parking": "ကားရပ်ခ",
    "outflow:transportation/toll_fees": "လမ်းကြေး",
    "outflow:shopping_lifestyle": "ဈေးဝယ်နှင့် နေထိုင်မှု",
    "outflow:shopping_lifestyle/clothing": "အဝတ်အထည်",
    "outflow:shopping_lifestyle/footwear": "ဖိနပ်",
    "outflow:shopping_lifestyle/accessories": "အသုံးအဆောင်",
    "outflow:shopping_lifestyle/electronics": "အီလက်ထရောနစ်",
    "outflow:shopping_lifestyle/home_supplies": "အိမ်သုံးပစ္စည်း",
    "outflow:shopping_lifestyle/furniture": "ပရိဘောဂ",
    "outflow:entertainment_leisure": "ဖျော်ဖြေရေးနှင့် အပန်းဖြေ",
    "outflow:entertainment_leisure/movies_streaming": "ရုပ်ရှင်နှင့် စထရီးမင်း",
    "outflow:entertainment_leisure/games": "ဂိမ်း",
    "outflow:entertainment_leisure/music": "ဂီတ",
    "outflow:entertainment_leisure/events_concerts": "ပွဲများနှင့် ဖျော်ဖြေပွဲ",
    "outflow:entertainment_leisure/hobbies": "ဝါသနာ",
    "outflow:entertainment_leisure/subscriptions": "လစဉ်ကြေး",
    "outflow:health_insurance": "ကျန်းမာရေးနှင့် အာမခံ",
    "outflow:health_insurance/doctor_visits": "ဆရာဝန်ပြခ",
    "outflow:health_insurance/dental": "သွားကုသခ",
    "outflow:health_insurance/pharmacy": "ဆေးဝါး",
    "outflow:health_insurance/health_insurance": "ကျန်းမာရေး အာမခံ",
    "outflow:health_insurance/mental_health": "စိတ်ကျန်းမာရေး",
    "outflow:health_insurance/fitness_gym": "ကိုယ်လက်လေ့ကျင့်ခန်းနှင့် ဂျင်",
    "outflow:education_self_improvement": "ပညာရေးနှင့် ကိုယ်ရည်သွေး",
    "outflow:education_self_improvement/tuition_fees": "ကျောင်းလခ",
    "outflow:education_self_improvement/online_courses": "အွန်လိုင်း သင်တန်း",
    "outflow:education_self_improvement/books": "စာအုပ်",
    "outflow:education_self_improvement/professional_development": "အလုပ်ကျွမ်းကျင်မှု မြှင့်တင်ရေး",
    "outflow:education_self_improvement/workshops": "အလုပ်ရုံ ဆွေးနွေးပွဲ",
    "outflow:education_self_improvement/learning_subscriptions": "သင်ယူမှု လစဉ်ကြေး",
    "outflow:travel_vacation": "ခရီးသွားနှင့် အားလပ်ရက်",
    "outflow:travel_vacation/flights": "လေယာဉ်လက်မှတ်",
    "outflow:travel_vacation/accommodation": "တည်းခိုခ",
    "outflow:travel_vacation/transport_travel": "ခရီးစဉ် သွားလာခ",
    "outflow:travel_vacation/food_travel": "ခရီးစဉ် စားသောက်စရိတ်",
    "outflow:travel_vacation/activities": "ခရီးစဉ် လှုပ်ရှားမှု",
    "outflow:travel_vacation/travel_insurance": "ခရီးသွား အာမခံ",
    "outflow:financial_expenses": "ငွေကြေးဆိုင်ရာ စရိတ်",
    "outflow:financial_expenses/bank_fees": "ဘဏ် ဝန်ဆောင်ခ",
    "outflow:financial_expenses/loan_repayment": "ချေးငွေ ပြန်ဆပ်ခြင်း",
    "outflow:financial_expenses/credit_card_payment": "ခရက်ဒစ်ကတ် ပေးချေမှု",
    "outflow:financial_expenses/interest_paid": "ပေးရသော အတိုး",
    "outflow:financial_expenses/taxes": "အခွန်",
    "outflow:financial_expenses/investment_fees": "ရင်းနှီးမြှုပ်နှံမှု ဝန်ဆောင်ခ",
    "outflow:business_expenses": "လုပ်ငန်း စရိတ်",
    "outflow:business_expenses/software_tools": "ဆော့ဖ်ဝဲနှင့် ကိရိယာ",
    "outflow:business_expenses/marketing_ads": "ဈေးကွက်ရှာဖွေရေးနှင့် ကြော်ငြာ",
    "outflow:business_expenses/office_supplies": "ရုံးသုံးပစ္စည်း",
    "outflow:business_expenses/hosting_domains": "ဟို့စ်တင်းနှင့် ဒိုမိန်း",
    "outflow:business_expenses/business_travel": "လုပ်ငန်းခရီး",
    "outflow:business_expenses/contractor_payments": "ကန်ထရိုက်တာ ပေးငွေ",
    "outflow:other_adjustments": "အခြားနှင့် ချိန်ညှိမှု",
    "outflow:other_adjustments/cash_withdrawal": "ငွေသား ထုတ်ယူမှု",
    "outflow:other_adjustments/currency_exchange_loss": "ငွေလဲ ဆုံးရှုံးမှု",
    "outflow:other_adjustments/correction_adjustment": "ပြင်ဆင်မှု / ချိန်ညှိမှု",
    "outflow:other_adjustments/miscellaneous": "အထွေထွေ",
    "outflow:other_adjustments/emergency_expenses": "အရေးပေါ် အသုံးစရိတ်",
    "outflow:other_adjustments/other_expenses": "အခြား အသုံးစရိတ်",
    "outflow:transfer": "ငွေလွှဲမှု",
    "outflow:transfer/family_wallet": "မိသားစုပိုက်ဆံအိတ်",
}


def upgrade() -> None:
    conn = op.get_bind()
    for key, name_my in NAMES_MY.items():
        conn.execute(sa.text("UPDATE categories SET name_my = :name_my WHERE key = :key AND name_my IS NULL"),
                     {"key": key, "name_my": name_my})


def downgrade() -> None:
    conn = op.get_bind()
    for key, name_my in NAMES_MY.items():
        conn.execute(sa.text("UPDATE categories SET name_my = NULL WHERE key = :key AND name_my = :name_my"),
                     {"key": key, "name_my": name_my})
