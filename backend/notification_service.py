import asyncio
from datetime import date, datetime, UTC, timedelta, tzinfo
from typing import Any, Collection, Dict, List, Optional, Set, Tuple
import uuid
from firebase_service import send_push
from sql import budgets as budgets_db
from sql import devices as devices_db
from sql import families as families_db
from sql import transactions as transactions_db
from sql import goals as goals_db
from sql import notifications as notifications_db
from sql import notification_prefs as prefs_db
from sql import books as books_db
from sql import users as users_db
import currency_list
import tunables
from plans.access import format_day
from tz_utils import (
    as_calendar_date, as_wall_clock, days_until, goal_reminder_threshold, is_budget_ending_soon, local_midnight_utc,
    local_now,
)
from user_zones import person_zone

# The daily job only announces budgets whose start date is at most this many days ago
# (covers a missed run without spamming long-running legacy budgets on rollout).
BUDGET_NOW_ACTIVE_LOOKBACK_DAYS = 2

# Unusual spending (analyze_unusual_spending): the last 7 days against a usual week, the average of the weeks before them.
UNUSUAL_USUAL_WEEKS = 4
UNUSUAL_MIN_ENTRIES = 5  # expenses in those weeks, below which nothing is usual yet

# Payment reminders (_detect_recurring_payments_for_book): a payment that comes back monthly.
PAYMENT_DAYS = 90  # days of expenses read
PAYMENT_MIN_ENTRIES = 10  # expenses in them, below which no pattern is looked for
PAYMENT_EVERY = (28, 32)  # days between two payments, on average
PAYMENT_DUE_IN = (2, 4)  # days before the next one expected

# The jobs' questions for many people at once (nothing_... below) are asked before the runs they stand in for. A run that
# reads the clock itself starts at most this much later (it follows its batch's question).
RUN_WITHIN = timedelta(hours=1)

# Strong references to fire-and-forget tasks (FCM sends). The event loop only keeps weak
# references, so un-referenced tasks can be garbage-collected before they finish.
_background_tasks: set = set()


# NEW: Translation dictionaries
NOTIFICATION_TRANSLATIONS = {
    "en": {
        "goal_achieved_title": "Goal Achieved! 🥳",
        "goal_achieved_msg": "Congratulations! You've officially achieved your '{goal_name}' goal! Amazing work!",
        "goal_progress_title": "Goal Progress: {milestone}% {emoji}",
        "goal_progress_msg": "You're {milestone}% of the way to your '{goal_name}'! Keep up the great momentum!",
        "goal_milestone_title": "Milestone Reached! 🏆",
        "goal_milestone_msg": "Fantastic! You've just saved {amount} towards your '{goal_name}' goal. Celebrate this win!",
        "goal_approaching_title": "Goal Deadline Approaching 🗓️",
        "goal_approaching_msg_with_remaining": "Your '{goal_name}' target date is just {days} away! You have {remaining} remaining. You're doing great working towards it! 🗓️",
        "goal_approaching_msg_achieved": "Your '{goal_name}' target date is just {days} away! You've already reached your target amount! 🎯",
        "budget_threshold_title": "Budget Alert: 80% Spent 📊",
        "budget_threshold_msg": "You've spent 80% of your {label} budget in '{budget_name}'. Consider adjusting your spending.",
        "budget_exceeded_title": "Budget Exceeded! ⚠️",
        "budget_exceeded_msg": "You've exceeded your {label} budget in '{budget_name}'. Review your recent expenses.",
        "budget_ending_soon_title": "Budget Ending Soon 📅",
        "budget_ending_soon_msg": "Your '{budget_name}' budget period ends in {days}. Review your spending to see how you did!",
        "budget_ending_today_msg": "Your '{budget_name}' budget period ends today. Review your spending to see how you did!",
        "budget_now_active_title": "Budget Now Active! 🚀",
        "budget_now_active_msg": "Your '{budget_name}' budget is now active! Total budget: {amount}",
        "budget_started_title": "New Budget Started 🚀",
        "budget_started_msg": "Your '{budget_name}' budget has started. Total budget: {amount}",  # custom dates
        "budget_started_weekly_msg": "Your '{budget_name}' weekly budget has started. Total budget: {amount}",
        "budget_started_monthly_msg": "Your '{budget_name}' monthly budget has started. Total budget: {amount}",
        "budget_started_yearly_msg": "Your '{budget_name}' yearly budget has started. Total budget: {amount}",
        "budget_auto_created_title": "Budget Auto-Created 🔄",
        "budget_auto_created_msg_ai": "Your '{budget_name}' budget has ended. Ko Toe Pwar created a new budget for the next period, tuned to your spending.",
        "budget_auto_created_msg": "Your '{budget_name}' budget has ended. A new budget for the next period has been created based on your previous budget.",
        "large_transaction_title": "Large Transaction Alert 💰",
        "large_transaction_msg": "You had a large expense of {amount}{merchant} for {category}.",
        "unusual_spending_title": "Unusual Spending Detected 📊",
        "unusual_spending_msg": "Your spending on '{category}' is higher than usual this week ({this_week} vs usual {avg}). Would you like to review these transactions?",
        "daily_reminder_title": "Did you spend anything today?",
        "daily_reminder_msg": "Add it now, while you still remember.",
        "payment_reminder_title": "Upcoming Payment Reminder 📅",
        "payment_reminder_msg": "Your '{description}' payment of {amount} is due in {days} days.",
        "weekly_insights_title": "Weekly Insights Ready! 📊",
        "weekly_insights_msg": "Your weekly financial insights from Ko Toe Pwar are now available. Check them out to see your financial progress!",
        "monthly_insights_title": "Monthly Insights Ready! 📊",
        "monthly_insights_msg": "Your monthly financial insights from Ko Toe Pwar are now available. Check them out to see your monthly financial progress!",
        "custom_insight_ready_title": "Your custom insight is ready 📊",
        "custom_insight_ready_msg": "Your insight for {range} is ready. Tap to read it.",
        "custom_insight_failed_title": "Custom insight not created",
        "custom_insight_failed_msg": "We couldn't create your insight for {range}. It wasn't counted, so you can try again.",
        "custom_insight_refused_msg": "That isn't something I can answer from your finances, so no insight was created for {range}. It wasn't counted.",
        "custom_insight_range_msg": "Choose from 7 days to 12 months, ending today or earlier.",
        "custom_insight_instruction_msg": "Use one ready-made instruction or your own, of at most 300 characters.",
        "custom_insight_instruction_chars_msg": "Your instruction contains characters that can't be used. Please remove them and try again.",
        "custom_insight_no_data_msg": "There are no transactions in these dates, so there is nothing to report on.",
        "custom_insight_pending_msg": "Your previous custom insight is still being created. Please wait until it's ready.",
        "custom_insight_attempts_msg": "The limit of 5 custom insights that couldn't be created in 24 hours has been reached. Please try again later.",
        "custom_insight_not_ready_msg": "This custom insight isn't ready yet.",
        "subscription_expired_title": "Your {plan} Plan Has Ended",
        "subscription_expired_msg": "Your Toe Pwar {plan} plan ended on {date}, so you're back on the Free plan. Upgrade any time to get your AI allowances and {plan} features back.",
        "trial_ending_soon_title": "Your {plan} Trial Ends Soon",
        "trial_ending_soon_msg": "Your free Toe Pwar {plan} trial ends on {date}. Upgrade before then to keep your AI allowances and {plan} features.",
        "trial_ends_today_title": "Last Day of Your {plan} Trial",
        "trial_ends_today_msg": "Your free Toe Pwar {plan} trial ends within 24 hours, on {date}. Upgrade now to keep your AI allowances and {plan} features.",
        "plan_ending_soon_title": "Your {plan} Plan Ends Soon",
        "plan_ending_soon_msg": "Your Toe Pwar {plan} plan ends on {date}. Renew before then to keep your AI allowances and {plan} features.",
        "plan_ends_today_title": "Your {plan} Plan Ends Within 24 Hours",
        "plan_ends_today_msg": "Your Toe Pwar {plan} plan ends within 24 hours, on {date}. Renew now to keep your AI allowances and {plan} features.",
        "plan_activated_title": "Your {plan} Plan Is Active",
        "plan_activated_msg": "Your {plan} plan is now active.",
        "plan_activated_msg_until": "Your {plan} plan is now active. It runs until {date}.",
        "upgrade_request_declined_title": "Upgrade Request Closed",
        "upgrade_request_declined_msg": "Your request for {plan} was closed. {contact}",
        "upgrade_request_contact_default": "Contact us if you have questions.",
        "contact_email_label": "Email",
        "contact_viber_label": "Viber",
        "contact_telegram_label": "Telegram",
        "contact_facebook_label": "Facebook",
        "contact_messenger_label": "Messenger",
        "plan_paid_required_msg": "This feature is only available on the Plus and Pro plans.",
        # Plan limit responses (plans.access.PlanError). Feature names are used inside the messages.
        "plan_feature_chat": "AI chat",
        "plan_feature_chat_advanced": "Advanced chat",
        "plan_feature_insight_monthly": "monthly insights",
        "plan_feature_insight_weekly": "weekly insights",
        "plan_feature_insight_translation": "insight translation",
        "plan_feature_insight_custom": "custom insights",
        "plan_feature_entry": "AI entries (receipt, text and voice)",
        "plan_feature_budget_suggestion": "AI budget suggestions",
        "plan_feature_reports": "reports",
        "plan_feature_locked_msg": "Your plan doesn't include {feature}.",
        "plan_limit_reached_msg": "You've reached your limit for {feature}. It resets on {date}.",
        "plan_cost_cap_msg": "You've reached this month's AI limit; it resets on {date}.",
        "plan_upgrade_to_unlock": "Upgrade your plan to use it.",
        "plan_upgrade_for_more": "Upgrade your plan to get more.",
        "plan_upgrade_request_already": "You're already on the {plan} plan or a higher one.",
        # Ko Toe Pwar (the AI helper) couldn't answer: the chat's error frame and the budget ideas.
        "chat_unavailable_msg": "Ko Toe Pwar can't answer right now. Please try again in a moment.",
        "budget_ai_unavailable_msg": "Ko Toe Pwar can't suggest a budget right now. Please try again in a moment.",
        "budget_ai_rules_fallback_msg": "Ko Toe Pwar can't answer right now, so these suggestions use simple rules instead.",
        # The budget idea's explanation quoted an amount that isn't in the data or the idea: this replaces it.
        "budget_reasoning_plain_msg": "These amounts follow your own spending in each category, scaled to this budget's period.",
        "budget_first_guess_msg": "This is a first guess, because there are still very few entries to go on. It gets closer to your own spending as you add more.",
        "insight_translation_failed_msg": "The Myanmar translation isn't available right now, so this report is in English. Try again later.",
        "chat_no_data_msg": "I don't have any of your financial data yet. Add some transactions, goals or budgets first, and I can help!",
        "chat_cut_off_note": "(This answer was cut short. Ask me to continue, or ask a narrower question.)",
        "entry_ai_failed_msg": "Ko Toe Pwar couldn't read that just now. Please try again, or add the entry by hand.",
        # Family book: notifications, and the refusals of /api/family (families.service; keys family_<code>_msg).
        "family_invite_title": "Family invitation",
        "family_invite_msg": "{inviter} invited you to join the family '{family_name}'. Open Family to join or decline.",
        "family_invite_accepted_title": "New family member",
        "family_invite_accepted_msg": "{name} joined the family '{family_name}'.",
        "family_removed_title": "Removed from family",
        "family_removed_msg": "You were removed from the family '{family_name}'. Your personal book isn't affected.",
        "family_owner_title": "You're the family owner now",
        "family_owner_msg": "The owner of the family '{family_name}' deleted their account, so you're its owner now.",
        "family_owner_given_msg": "{name} handed the family '{family_name}' over to you, so you're its owner now.",
        "family_admin_title": "You're a family admin now",
        "family_admin_msg": "You can now manage the budgets, goals and members of the family '{family_name}'.",
        "family_member_left_title": "Someone left the family",
        "family_member_left_msg": "{name} left the family '{family_name}'. The entries they added stay in the family book.",
        "family_no_family_msg": "You're not in a family.",
        "family_already_in_family_msg": "You're already in a family. Leave it before joining another.",
        "family_not_allowed_msg": "You don't have permission to do this in the family.",
        "family_not_found_msg": "That member or invitation isn't in your family.",
        "family_family_full_msg": "The family already has as many members as it can have.",
        "family_placeholders_full_msg": "The family already has as many name-only members as it can have.",
        "family_plan_required_msg": "Creating a family needs the Plus or Pro plan.",
        "family_invite_invalid_msg": "This invitation can't be used. It may have expired or been cancelled.",
        "family_owner_must_hand_over_msg": "You're the owner. Hand ownership to another member before you leave.",
        "family_confirm_mismatch_msg": "The name you typed doesn't match the family name.",
        "family_family_read_only_msg": "The family is read-only because the owner's plan has ended. The owner can renew, or hand ownership to a member on Plus or Pro.",
        "family_invalid_book_msg": "Unknown book. Choose Personal or Family.",
        "family_invalid_month_msg": "That month can't be shown. Choose a month between 1900 and 2999.",
        "family_invalid_for_whom_msg": "Choose who it's for from the family's current members.",
        # Accounts (accounts.errors.refuse; keys account_<code>_msg).
        "account_account_name_invalid_msg": "An account name needs 1 to 40 characters.",
        "account_account_name_taken_msg": "You already have an account with that name in this currency.",
        "account_account_kind_invalid_msg": "Choose cash, mobile wallet, bank or other as the account type.",
        "account_account_has_entries_msg": "This account has entries, so it can't be deleted or change currency. You can archive it instead.",
        "account_account_order_mismatch_msg": "Your accounts have changed. Reload them and try again.",
        "account_account_cursor_invalid_msg": "That page of the history can't be found. Start again from the top.",
        "account_account_period_invalid_msg": "Choose a start and an end date, the end not before the start, for a period of no more than 366 days.",
        "account_account_not_found_msg": "That account can't be found.",
        "account_account_invalid_msg": "Choose one of your own accounts for this entry.",
        "account_account_archived_msg": "That account is archived. Choose another account, or restore it first.",
        "account_account_currency_mismatch_msg": "The account's currency must match the entry's currency.",
        "currency_not_available_msg": "This currency is no longer available for new items.",
        # save_once: the same key with another request, or what it stored is gone.
        "already_saved_msg": "This was already saved. Check it in the list before you add it again.",
        "repeat_not_found_msg": "That repeat can't be found.",
        "repeat_stopped_msg": "This repeat is stopped, so it can't be changed. Make a new repeat instead.",
        "repeat_payer_only_msg": "Only the person who pays this repeat from their own account can change it. You can still stop it.",
        "repeat_still_active_msg": "This repeat still makes entries. Stop it first, then you can delete it.",
        "budget_no_category_msg": "A budget needs at least one category.",
        "budget_category_repeated_msg": "{category} is in this budget twice. Keep only one of them.",
        "repeat_schedule_incomplete_msg": "Choose the day the repeat falls on (weekday, day of the month or date of the year).",
        "family_move_not_editable_msg": "A money move can't be changed. Undo it and make a new one.",
        "family_use_move_undo_msg": "This is a money move. Undo the move to remove both sides together.",
        "family_move_not_found_msg": "That money move wasn't found.",
        "family_move_gone_msg": "This move can't be undone because one side of it no longer exists.",
        "family_move_is_payment_msg": "This is a family bill payment. Delete the bill entry to take it back.",
        "family_move_invalid_msg": "Choose two different accounts. At least one must be your own.",
        "family_move_currency_mismatch_msg": "Both accounts must be in the same currency.",
        "family_entry_changed_msg": "This entry was changed meanwhile. Reload it and try again.",
        "family_split_total_msg": "The parts must add up to the entry's amount.",
        "family_split_not_possible_msg": "A money move, or a bill paid from a member's own account, can't be split.",
        # The Excel file of the entries (excel_export): the sheet's name, the column titles and the words in the cells.
        "export_sheet": "Entries",
        "export_date": "Date",
        "export_type": "Type",
        "export_main_category": "Main category",
        "export_category": "Category",
        "export_description": "Description",
        "export_amount": "Amount",
        "export_currency": "Currency",
        "export_account": "Account",
        "export_added_by": "Added by",
        "export_for": "For",
        "export_inflow": "Inflow",
        "export_outflow": "Outflow",
        "export_move_in": "Move in",
        "export_move_out": "Move out",
        "export_whole_family": "Whole family",
        "export_too_long_msg": "There are more than {limit} entries in this period. Choose a shorter period.",
        # Push-only (no in-app notification, so not in NOTIFICATION_LINKS): sent once to a device whose sign-in expired.
        "sign_in_reminder_title": "Sign in to Toe Pwar",
        "sign_in_reminder_msg": "You've been signed out. Sign in to keep getting your budget and goal alerts.",
        # App control (admin switches and maintenance): the standard texts when the owner wrote none.
        # "Paused for now: X" reads right for singular and plural names ("Sign-ups", "Receipt photos").
        "feature_paused_msg": "Paused for now: {feature}. Please try again later.",
        "maintenance_msg": "Toe Pwar is under maintenance. Please try again soon.",
        "announcement_open": "Open",
        "app_switch_chat": "Chat with Ko Toe Pwar",
        "app_switch_voice": "Voice entry",
        "app_switch_receipts": "Receipt photos",
        "app_switch_budget_ideas": "Budget ideas",
        "app_switch_reports": "Weekly and monthly reports",
        "app_switch_custom_reports": "Custom reports",
        "app_switch_translation": "Myanmar translation",
        "app_switch_signups": "Sign-ups",
        "app_switch_free_trial": "The free trial",
        "app_switch_family_new": "New families and invites",
        # The two emails (email layout is fixed in email_service; only these texts are editable). No placeholders.
        "email_verify_subject": "Verify your Toe Pwar account",
        "email_verify_heading": "Welcome to Toe Pwar!",
        "email_verify_code_intro": "Enter this code in the app to verify your email address. It expires in 30 minutes.",
        "email_verify_footer": "If you didn't create a Toe Pwar account, you can safely ignore this email.",
        "email_reset_subject": "Your Toe Pwar Password Reset Code",
        "email_reset_heading": "Password Reset",
        "email_reset_intro": "Use the code below to reset your password. It expires in 10 minutes.",
        "email_reset_footer": "If you didn't request this, you can safely ignore this email.",
        "account_suspended_msg": "This account is suspended. Please contact us.",
        "email_changed_subject": "Your Toe Pwar sign-in email was changed",
        "email_changed_heading": "Sign-in email changed",
        "email_changed_intro": "Our support team changed the email you use to sign in to Toe Pwar. If you asked for this, you don't need to do anything. If you didn't, contact us right away.",
        "email_changed_footer": "You're getting this because this address was the sign-in email of a Toe Pwar account.",
        # The page a browser sees after opening the verification link (verify_page.py). No placeholders.
        # verify_page_invalid's English default is auth_routes.GENERIC_VERIFY_ERROR word for word (the API's answer).
        "verify_page_verified_heading": "Your email is verified",
        "verify_page_already_heading": "This email is already verified",
        "verify_page_signin": "Go back to the Toe Pwar app and sign in.",
        "verify_page_invalid": "Invalid or expired verification link. Please request a new one.",
        "verify_page_resend": "Open the Toe Pwar app and sign in to get a code instead.",
        "feedback_reply_title": "Reply to your feedback",
    },
    "my": {
        "goal_achieved_title": "ရည်မှန်းချက် အောင်မြင်သွားပါပြီ! 🥳",
        "goal_achieved_msg": "ဂုဏ်ယူပါတယ်! သင်၏ '{goal_name}' ရည်မှန်းချက်ကို အောင်မြင်စွာ အကောင်အထည်ဖော်နိုင်ခဲ့ပါပြီ။ တကယ်ကို ချီးကျူးစရာပါပဲ!",
        "goal_progress_title": "ရည်မှန်းချက် တိုးတက်မှု: {milestone}% {emoji}",
        "goal_progress_msg": "သင်၏ '{goal_name}' ရည်မှန်းချက်ရောက်ဖို့ {milestone}% ခရီးရောက်နေပါပြီ။ ဒီအတိုင်းပဲ ဆက်လက်ကြိုးစားပေးပါဦး!",
        "goal_milestone_title": "မှတ်တိုင်သစ်တစ်ခုသို့ ရောက်ရှိ! 🏆",
        "goal_milestone_msg": "ထူးချွန်ပါတယ်! သင်၏ '{goal_name}' ရည်မှန်းချက်အတွက် {amount} စုဆောင်းနိုင်ခဲ့ပါပြီ။ ဒီအောင်မြင်မှုကို အတူတူအောင်ပွဲခံကြစို့!",
        "goal_approaching_title": "ရည်မှန်းချက် သတ်မှတ်ရက် နီးကပ်လာပြီ 🗓️",
        "goal_approaching_msg_with_remaining": "'{goal_name}' ရည်မှန်းချက်အတွက် သတ်မှတ်ရက်ရောက်ဖို့ {days} ရက်ပဲ လိုပါတော့တယ်။ ကျန်ရှိငွေ {remaining} လိုအပ်ပါသေးတယ်။ အကောင်းဆုံး ဆက်လက်ကြိုးစားပေးပါ!",
        "goal_approaching_msg_achieved": "'{goal_name}' ရည်မှန်းချက်အတွက် သတ်မှတ်ရက်ရောက်ဖို့ {days} ရက်ပဲ လိုပါတော့တယ်။ သင် သတ်မှတ်ထားတဲ့ ပမာဏကို ရောက်ရှိပြီးဖြစ်ပါတယ်! 🎯",
        "budget_threshold_title": "ဘတ်ဂျက်သတိပေးချက်: ၈၀% သုံးစွဲပြီး 📊",
        "budget_threshold_msg": "'{budget_name}' ထဲမှ {label} ဘတ်ဂျက်၏ ၈၀% ကို သင်သုံးစွဲပြီးပါပြီ။ အသုံးစရိတ်ကို ပြန်လည်စိစစ်ရန် အကြံပြုလိုပါတယ်။",
        "budget_exceeded_title": "ဘတ်ဂျက် ကျော်လွန်သွားပါပြီ! ⚠️",
        "budget_exceeded_msg": "'{budget_name}' ထဲမှ {label} ဘတ်ဂျက် ပမာဏထက် ကျော်လွန်သွားပါပြီ။ သင်၏ နောက်ဆုံးအသုံးစရိတ်များကို ပြန်လည်စစ်ဆေးကြည့်ပါ။",
        "budget_ending_soon_title": "ဘတ်ဂျက်ကာလ ကုန်ဆုံးတော့မည် 📅",
        "budget_ending_soon_msg": "'{budget_name}' ဘတ်ဂျက်ကာလကုန်ဆုံးရန် {days} ရက်သာ လိုပါတော့တယ်။ သင်၏အသုံးစရိတ်များကို ပြန်လည်သုံးသပ်ကြည့်လိုက်ပါ။",
        "budget_ending_today_msg": "'{budget_name}' ဘတ်ဂျက်ကာလ ယနေ့ ကုန်ဆုံးပါမည်။ သင်၏အသုံးစရိတ်များကို ပြန်လည်သုံးသပ်ကြည့်လိုက်ပါ။",
        "budget_now_active_title": "ဘတ်ဂျက် စတင်အသက်ဝင်ပါပြီ! 🚀",
        "budget_now_active_msg": "'{budget_name}' ဘတ်ဂျက်ကို ယခုစတင်အသုံးပြုနိုင်ပါပြီ။ စုစုပေါင်းဘတ်ဂျက်- {amount}",
        "budget_started_title": "ဘတ်ဂျက်အသစ် စတင်ပါပြီ 🚀",
        "budget_started_msg": "'{budget_name}' ဘတ်ဂျက် စတင်ပါပြီ။ စုစုပေါင်းဘတ်ဂျက်- {amount}",
        "budget_started_weekly_msg": "'{budget_name}' အပတ်စဉ်ဘတ်ဂျက် စတင်ပါပြီ။ စုစုပေါင်းဘတ်ဂျက်- {amount}",
        "budget_started_monthly_msg": "'{budget_name}' လစဉ်ဘတ်ဂျက် စတင်ပါပြီ။ စုစုပေါင်းဘတ်ဂျက်- {amount}",
        "budget_started_yearly_msg": "'{budget_name}' နှစ်စဉ်ဘတ်ဂျက် စတင်ပါပြီ။ စုစုပေါင်းဘတ်ဂျက်- {amount}",
        "budget_auto_created_title": "ဘတ်ဂျက်အသစ် အလိုအလျောက်ဖန်တီးပြီး 🔄",
        "budget_auto_created_msg_ai": "'{budget_name}' ဘတ်ဂျက်ကာလ ကုန်ဆုံးသွားပါပြီ။ ကိုတိုးပွားက သင့်သုံးစွဲမှုနှင့် ကိုက်ညီအောင် ချိန်ညှိ၍ နောက်ကာလအတွက် ဘတ်ဂျက်အသစ်တစ်ခုကို ဖန်တီးပေးထားပါသည်။",
        "budget_auto_created_msg": "'{budget_name}' ဘတ်ဂျက်ကာလ ကုန်ဆုံးသွားပါပြီ။ ယခင်အသုံးစရိတ်များအပေါ် အခြေခံ၍ နောက်ကာလအတွက် ဘတ်ဂျက်အသစ်တစ်ခုကို အလိုအလျောက် ဖန်တီးပေးထားပါသည်။",
        "large_transaction_title": "အသုံးစရိတ်ပမာဏ များပြားမှု သတိပေးချက် 💰",
        "large_transaction_msg": "{category} အတွက် {merchant} တွင် {amount} ပမာဏရှိသော အသုံးစရိတ်တစ်ခု ရှိခဲ့ပါသည်။",
        "unusual_spending_title": "ပုံမှန်မဟုတ်သော အသုံးစရိတ် တွေ့ရှိရသည် 📊",
        "unusual_spending_msg": "ယခုအပတ်တွင် '{category}' အတွက် အသုံးစရိတ်သည် ပုံမှန်ထက် ပိုများနေပါသည် (ပုံမှန် {avg} ဖြစ်သော်လည်း ယခုအပတ်တွင် {this_week} ဖြစ်နေသည်)။ ဤအသုံးစရိတ်များကို ပြန်လည်စစ်ဆေးလိုပါသလား?",
        "daily_reminder_title": "ယနေ့ ငွေသုံးဖြစ်ခဲ့ပါသလား?",  # needs native review
        "daily_reminder_msg": "မမေ့မီ ယခုပင် စာရင်းထည့်လိုက်ပါ။",  # needs native review
        "payment_reminder_title": "ပေးချေရန်ရှိသည်များကို သတိပေးခြင်း 📅",
        "payment_reminder_msg": "'{description}' အတွက် ပေးချေရန် {amount} ရှိပြီး နောက်ထပ် {days} ရက်အတွင်း ပေးချေရပါမည်။",
        "weekly_insights_title": "အပတ်စဉ်သုံးသပ်ချက် အဆင်သင့်ဖြစ်ပါပြီ! 📊",
        "weekly_insights_msg": "ကိုတိုးပွားမှ ထုတ်ပြန်ပေးသော သင်၏ အပတ်စဉ် ဘဏ္ဍာရေးသုံးသပ်ချက်များ ရရှိနိုင်ပါပြီ။ သင်၏ တိုးတက်မှုများကို စစ်ဆေးကြည့်လိုက်ပါ။",
        "monthly_insights_title": "လစဉ်သုံးသပ်ချက် အဆင်သင့်ဖြစ်ပါပြီ! 📊",
        "monthly_insights_msg": "ကိုတိုးပွားမှ ထုတ်ပြန်ပေးသော သင်၏ လစဉ် ဘဏ္ဍာရေးသုံးသပ်ချက်များ ရရှိနိုင်ပါပြီ။ တစ်လတာ တိုးတက်မှုများကို စစ်ဆေးကြည့်လိုက်ပါ။",
        "custom_insight_ready_title": "သင်၏ စိတ်ကြိုက်သုံးသပ်ချက် အဆင်သင့်ဖြစ်ပါပြီ 📊",
        "custom_insight_ready_msg": "{range} အတွက် သင်၏ သုံးသပ်ချက် အဆင်သင့်ဖြစ်ပါပြီ။ ဖတ်ရန် နှိပ်ပါ။",
        "custom_insight_failed_title": "စိတ်ကြိုက်သုံးသပ်ချက် မဖန်တီးနိုင်ပါ",
        "custom_insight_failed_msg": "{range} အတွက် သင်၏ သုံးသပ်ချက်ကို မဖန်တီးနိုင်ခဲ့ပါ။ အသုံးပြုခွင့်မှ မနှုတ်ထားသဖြင့် ထပ်မံကြိုးစားနိုင်ပါသည်။",
        "custom_insight_refused_msg": "၎င်းမေးခွန်းကို သင်၏ ငွေကြေးအချက်အလက်များမှ ဖြေကြားပေး၍ မရသဖြင့် {range} အတွက် သုံးသပ်ချက် မဖန်တီးခဲ့ပါ။ အသုံးပြုခွင့်မှ မနှုတ်ထားပါ။",
        "custom_insight_range_msg": "7 ရက်မှ 12 လအတွင်း ရွေးချယ်ပါ။ ယနေ့ သို့မဟုတ် ယနေ့မတိုင်မီ ရက်တွင် ပြီးဆုံးရပါမည်။",
        "custom_insight_instruction_msg": "အသင့်ပြင်ဆင်ထားသော ညွှန်ကြားချက်တစ်ခု သို့မဟုတ် ကိုယ်တိုင်ရေးသော ညွှန်ကြားချက်ကို အက္ခရာ 300 ထက် မပိုစေဘဲ အသုံးပြုပါ။",
        "custom_insight_instruction_chars_msg": "သင်၏ ညွှန်ကြားချက်တွင် အသုံးပြု၍မရသော စာလုံးများ ပါဝင်နေပါသည်။ ၎င်းတို့ကို ဖယ်ရှားပြီး ထပ်မံကြိုးစားပါ။",
        "custom_insight_no_data_msg": "ဤရက်များတွင် ငွေစာရင်းမရှိသဖြင့် သုံးသပ်ရန် မရှိပါ။",
        "custom_insight_pending_msg": "သင်၏ ယခင်စိတ်ကြိုက်သုံးသပ်ချက်ကို ဖန်တီးနေဆဲဖြစ်ပါသည်။ အဆင်သင့်ဖြစ်သည်အထိ ခဏစောင့်ပါ။",
        "custom_insight_attempts_msg": "၂၄ နာရီအတွင်း ဖန်တီး၍မရခဲ့သော စိတ်ကြိုက်သုံးသပ်ချက် 5 ခု၏ ကန့်သတ်ချက်သို့ ရောက်ရှိပါပြီ။ နောက်မှ ထပ်မံကြိုးစားပါ။",
        "custom_insight_not_ready_msg": "ဤစိတ်ကြိုက်သုံးသပ်ချက်သည် မအဆင်သင့်သေးပါ။",
        "subscription_expired_title": "{plan} အစီအစဉ် ကုန်ဆုံးသွားပါပြီ",
        "subscription_expired_msg": "သင်၏ Toe Pwar {plan} အစီအစဉ်သည် {date} တွင် ကုန်ဆုံးသွားပြီး Free အစီအစဉ်သို့ ပြန်ရောက်ပါပြီ။ AI အသုံးပြုခွင့်များနှင့် {plan} လုပ်ဆောင်ချက်များကို ပြန်လည်ရရှိရန် အချိန်မရွေး အဆင့်မြှင့်တင်နိုင်ပါသည်။",
        "trial_ending_soon_title": "{plan} အစမ်းသုံးကာလ မကြာမီ ကုန်ဆုံးပါမည်",
        "trial_ending_soon_msg": "သင်၏ Toe Pwar {plan} အစမ်းသုံးကာလသည် {date} တွင် ကုန်ဆုံးပါမည်။ AI အသုံးပြုခွင့်များနှင့် {plan} လုပ်ဆောင်ချက်များကို ဆက်လက်ရရှိရန် ထိုနေ့မတိုင်မီ အဆင့်မြှင့်တင်ပါ။",
        "trial_ends_today_title": "{plan} အစမ်းသုံးကာလ နောက်ဆုံးနေ့",
        "trial_ends_today_msg": "သင်၏ Toe Pwar {plan} အစမ်းသုံးကာလသည် {date} တွင် (၂၄ နာရီအတွင်း) ကုန်ဆုံးပါမည်။ AI အသုံးပြုခွင့်များနှင့် {plan} လုပ်ဆောင်ချက်များကို ဆက်လက်ရရှိရန် ယခုပင် အဆင့်မြှင့်တင်ပါ။",
        "plan_ending_soon_title": "{plan} အစီအစဉ် မကြာမီ ကုန်ဆုံးပါမည်",
        "plan_ending_soon_msg": "သင်၏ Toe Pwar {plan} အစီအစဉ်သည် {date} တွင် ကုန်ဆုံးပါမည်။ AI အသုံးပြုခွင့်များနှင့် {plan} လုပ်ဆောင်ချက်များကို ဆက်လက်ရရှိရန် ထိုနေ့မတိုင်မီ သက်တမ်းတိုးပါ။",
        "plan_ends_today_title": "{plan} အစီအစဉ် ၂၄ နာရီအတွင်း ကုန်ဆုံးပါမည်",
        "plan_ends_today_msg": "သင်၏ Toe Pwar {plan} အစီအစဉ်သည် {date} တွင် (၂၄ နာရီအတွင်း) ကုန်ဆုံးပါမည်။ AI အသုံးပြုခွင့်များနှင့် {plan} လုပ်ဆောင်ချက်များကို ဆက်လက်ရရှိရန် ယခုပင် သက်တမ်းတိုးပါ။",
        "plan_activated_title": "{plan} အစီအစဉ် စတင်အသုံးပြုနိုင်ပါပြီ",
        "plan_activated_msg": "သင်၏ {plan} အစီအစဉ်ကို ယခု အသုံးပြုနိုင်ပါပြီ။",
        "plan_activated_msg_until": "သင်၏ {plan} အစီအစဉ်ကို ယခု အသုံးပြုနိုင်ပါပြီ။ {date} အထိ အသုံးပြုနိုင်ပါမည်။",
        "upgrade_request_declined_title": "အဆင့်မြှင့်တင်ရန် တောင်းဆိုမှု ပိတ်လိုက်ပါပြီ",
        "upgrade_request_declined_msg": "{plan} အတွက် သင်၏ တောင်းဆိုမှုကို ပိတ်လိုက်ပါပြီ။ {contact}",
        "upgrade_request_contact_default": "မေးမြန်းလိုသည်များရှိပါက ကျွန်ုပ်တို့ထံ ဆက်သွယ်ပါ။",
        "contact_email_label": "အီးမေးလ်",
        "contact_viber_label": "ဗိုင်ဘာ",
        # The brand names stay in Latin script: that is how they are commonly written in Myanmar.
        "contact_telegram_label": "Telegram",
        "contact_facebook_label": "Facebook",
        "contact_messenger_label": "Messenger",
        "plan_paid_required_msg": "ဤလုပ်ဆောင်ချက်ကို Plus နှင့် Pro အစီအစဉ်များတွင်သာ အသုံးပြုနိုင်ပါသည်။",
        "plan_feature_chat": "AI စကားပြောခြင်း",
        "plan_feature_chat_advanced": "Advanced စကားပြောခြင်း",
        "plan_feature_insight_monthly": "လစဉ်သုံးသပ်ချက်",
        "plan_feature_insight_weekly": "အပတ်စဉ်သုံးသပ်ချက်",
        "plan_feature_insight_translation": "သုံးသပ်ချက် ဘာသာပြန်ခြင်း",
        "plan_feature_insight_custom": "စိတ်ကြိုက် သုံးသပ်ချက်",
        "plan_feature_entry": "AI ဖြင့် စာရင်းသွင်းခြင်း (ပြေစာ၊ စာသားနှင့် အသံ)",
        "plan_feature_budget_suggestion": "AI ဘတ်ဂျက် အကြံပြုချက်",
        "plan_feature_reports": "အစီရင်ခံစာများ",
        "plan_feature_locked_msg": "{feature} သည် သင်၏ အစီအစဉ်တွင် မပါဝင်ပါ။",
        "plan_limit_reached_msg": "{feature} အတွက် အသုံးပြုခွင့် ကုန်သွားပါပြီ။ {date} တွင် ပြန်လည်ရရှိပါမည်။",
        "plan_cost_cap_msg": "ဤလအတွက် AI အသုံးပြုမှု ကန့်သတ်ချက်သို့ ရောက်ရှိသွားပါပြီ။ {date} တွင် ပြန်လည်စတင်ပါမည်။",
        "plan_upgrade_to_unlock": "အသုံးပြုရန် သင်၏ အစီအစဉ်ကို အဆင့်မြှင့်တင်ပါ။",
        "plan_upgrade_for_more": "ပိုမိုအသုံးပြုရန် သင်၏ အစီအစဉ်ကို အဆင့်မြှင့်တင်ပါ။",
        "plan_upgrade_request_already": "သင်သည် {plan} အစီအစဉ် သို့မဟုတ် ၎င်းထက်မြင့်သော အစီအစဉ်ကို အသုံးပြုနေပြီးဖြစ်ပါသည်။",
        "chat_unavailable_msg": "ကိုတိုးပွား ယခု မဖြေနိုင်သေးပါ။ ခဏအကြာတွင် ထပ်ကြိုးစားပါ။",
        "budget_ai_unavailable_msg": "ကိုတိုးပွား ယခု ဘတ်ဂျက် အကြံပြု၍ မရသေးပါ။ ခဏအကြာတွင် ထပ်ကြိုးစားပါ။",
        "budget_ai_rules_fallback_msg": "ကိုတိုးပွား ယခု မဖြေနိုင်သေးသဖြင့် ဤအကြံပြုချက်များကို ရိုးရှင်းသော စည်းမျဉ်းများဖြင့် တွက်ထားပါသည်။",
        "budget_reasoning_plain_msg": "ဤပမာဏများသည် အမျိုးအစားတစ်ခုချင်းစီတွင် သင်၏ သုံးစွဲမှုကို အခြေခံပြီး ဤဘတ်ဂျက်ကာလအတွက် တွက်ထားခြင်း ဖြစ်ပါသည်။",
        "budget_first_guess_msg": "မှတ်တမ်း အနည်းငယ်သာ ရှိသေးသောကြောင့် ဤပမာဏများသည် ပထမဆုံး ခန့်မှန်းချက်သာ ဖြစ်ပါသည်။ မှတ်တမ်းများ ပိုထည့်လာသည်နှင့်အမျှ သင်၏ တကယ့်သုံးစွဲမှုနှင့် ပိုနီးစပ်လာပါမည်။",
        "insight_translation_failed_msg": "မြန်မာဘာသာပြန်ကို ယခု မရနိုင်သေးသဖြင့် ဤအစီရင်ခံစာကို အင်္ဂလိပ်ဘာသာဖြင့် ပြထားပါသည်။ နောက်မှ ထပ်ကြိုးစားပါ။",
        "chat_no_data_msg": "သင့်ငွေကြေးအချက်အလက် မရှိသေးပါ။ ငွေဝင်ငွေထွက်၊ ရည်မှန်းချက် သို့မဟုတ် ဘတ်ဂျက် အရင်ထည့်ပါ၊ ပြီးရင် ကူညီပေးနိုင်ပါတယ်။",
        "chat_cut_off_note": "(ဤအဖြေ တိုသွားပါသည်။ ဆက်ပြောရန် တောင်းဆိုပါ သို့မဟုတ် ပိုတိကျသော မေးခွန်း မေးပါ။)",
        "entry_ai_failed_msg": "ကိုတိုးပွား ယခု ဖတ်၍ မရသေးပါ။ ထပ်ကြိုးစားပါ သို့မဟုတ် ကိုယ်တိုင် ထည့်ပါ။",
        "family_invite_title": "မိသားစုသို့ ဖိတ်ကြားချက်",
        "family_invite_msg": "{inviter} က '{family_name}' မိသားစုသို့ ဝင်ရန် ဖိတ်ကြားထားပါသည်။ ဝင်ရန် သို့မဟုတ် ငြင်းရန် မိသားစု စာမျက်နှာကို ဖွင့်ပါ။",
        "family_invite_accepted_title": "မိသားစုဝင် အသစ်",
        "family_invite_accepted_msg": "{name} သည် '{family_name}' မိသားစုသို့ ဝင်ရောက်လာပါပြီ။",
        "family_removed_title": "မိသားစုမှ ဖယ်ရှားခံရပါသည်",
        "family_removed_msg": "သင့်ကို '{family_name}' မိသားစုမှ ဖယ်ရှားလိုက်ပါပြီ။ သင်၏ ကိုယ်ပိုင်စာရင်းကို မထိခိုက်ပါ။",
        "family_owner_title": "သင် မိသားစုပိုင်ရှင် ဖြစ်လာပါပြီ",
        "family_owner_msg": "'{family_name}' မိသားစု၏ ပိုင်ရှင်က ၎င်း၏အကောင့်ကို ဖျက်လိုက်သဖြင့် ယခု သင်သည် ပိုင်ရှင် ဖြစ်လာပါပြီ။",
        # The next five need native review.
        "family_owner_given_msg": "{name} က '{family_name}' မိသားစုကို သင့်ထံ လွှဲပေးလိုက်သဖြင့် ယခု သင်သည် ပိုင်ရှင် ဖြစ်လာပါပြီ။",
        "family_admin_title": "သင် မိသားစုစီမံသူ ဖြစ်လာပါပြီ",
        "family_admin_msg": "ယခု သင်သည် '{family_name}' မိသားစု၏ ဘတ်ဂျက်များ၊ ရည်မှန်းချက်များနှင့် အဖွဲ့ဝင်များကို စီမံနိုင်ပါပြီ။",
        "family_member_left_title": "မိသားစုဝင်တစ်ဦး ထွက်သွားပါပြီ",
        "family_member_left_msg": "{name} သည် '{family_name}' မိသားစုမှ ထွက်သွားပါပြီ။ သူထည့်ခဲ့သော စာရင်းများ မိသားစုစာရင်းထဲတွင် ကျန်ရှိနေပါမည်။",
        "family_no_family_msg": "သင် မိသားစုတစ်ခုတွင် မပါဝင်ပါ။",
        "family_already_in_family_msg": "သင် မိသားစုတစ်ခုတွင် ပါဝင်ပြီးဖြစ်ပါသည်။ အခြားမိသားစုသို့ မဝင်မီ ယခုမိသားစုမှ ထွက်ပါ။",
        "family_not_allowed_msg": "မိသားစုတွင် ဤလုပ်ဆောင်ချက်ကို ပြုလုပ်ခွင့် မရှိပါ။",
        "family_not_found_msg": "ထိုအဖွဲ့ဝင် သို့မဟုတ် ဖိတ်ကြားချက်သည် သင့်မိသားစုတွင် မရှိပါ။",
        "family_family_full_msg": "မိသားစုတွင် အဖွဲ့ဝင် အရေအတွက် ပြည့်နေပါပြီ။",
        "family_placeholders_full_msg": "မိသားစုတွင် အမည်သာထည့်ထားသော အဖွဲ့ဝင် အရေအတွက် ပြည့်နေပါပြီ။",
        "family_plan_required_msg": "မိသားစုဖွဲ့ရန် Plus သို့မဟုတ် Pro အစီအစဉ် လိုအပ်ပါသည်။",
        "family_invite_invalid_msg": "ဤဖိတ်ကြားချက်ကို အသုံးပြု၍ မရတော့ပါ။ သက်တမ်းကုန်သွားခြင်း သို့မဟုတ် ပယ်ဖျက်ထားခြင်း ဖြစ်နိုင်ပါသည်။",
        "family_owner_must_hand_over_msg": "သင်သည် ပိုင်ရှင်ဖြစ်ပါသည်။ မထွက်မီ အခြားအဖွဲ့ဝင်တစ်ဦးထံ ပိုင်ရှင်အဖြစ် လွှဲပေးပါ။",
        "family_confirm_mismatch_msg": "ရိုက်ထည့်သော အမည်သည် မိသားစုအမည်နှင့် မကိုက်ညီပါ။",
        "family_family_read_only_msg": "ပိုင်ရှင်၏ အစီအစဉ် ကုန်ဆုံးသွားသဖြင့် ဤမိသားစုကို ကြည့်ရုံသာ ကြည့်နိုင်ပါသည်။ ပိုင်ရှင်က သက်တမ်းတိုးနိုင်သည် သို့မဟုတ် Plus သို့မဟုတ် Pro အစီအစဉ်ရှိသော အဖွဲ့ဝင်တစ်ဦးထံ ပိုင်ရှင်အဖြစ် လွှဲပေးနိုင်ပါသည်။",
        "family_invalid_book_msg": "မသိသော စာရင်းဖြစ်ပါသည်။ ကိုယ်ပိုင်စာရင်း သို့မဟုတ် မိသားစုစာရင်းကို ရွေးပါ။",
        "family_invalid_month_msg": "ထိုလကို ပြသ၍ မရပါ။ ၁၉၀၀ မှ ၂၉၉၉ အတွင်းရှိ လတစ်လကို ရွေးပါ။",
        "family_invalid_for_whom_msg": "မည်သူ့အတွက်လဲဆိုတာကို မိသားစု၏ လက်ရှိအဖွဲ့ဝင်များထဲမှ ရွေးပါ။",
        # Accounts (accounts.errors.refuse; keys account_<code>_msg).
        "account_account_name_invalid_msg": "အကောင့်အမည်သည် စာလုံး ၁ လုံးမှ ၄၀ အထိ ရှိရပါမည်။",
        "account_account_name_taken_msg": "ဤငွေကြေးဖြင့် ထိုအမည်ရှိသော အကောင့်တစ်ခု ရှိပြီးသားဖြစ်ပါသည်။",
        "account_account_kind_invalid_msg": "အကောင့်အမျိုးအစားကို ငွေသား၊ မိုဘိုင်းပိုက်ဆံအိတ်၊ ဘဏ် သို့မဟုတ် အခြား ထဲမှ ရွေးပါ။",
        "account_account_has_entries_msg": "ဤအကောင့်တွင် မှတ်တမ်းများရှိသဖြင့် ဖျက်၍ သို့မဟုတ် ငွေကြေးပြောင်း၍ မရပါ။ သိမ်းထားနိုင်ပါသည်။",
        "account_account_order_mismatch_msg": "အကောင့်များ ပြောင်းလဲသွားပါပြီ။ ပြန်လည်ဖွင့်ပြီး ထပ်ကြိုးစားပါ။",
        "account_account_cursor_invalid_msg": "မှတ်တမ်းစာမျက်နှာကို ရှာမတွေ့ပါ။ အစမှ ပြန်စပါ။",
        "account_account_period_invalid_msg": "စသည့်ရက်နှင့် ဆုံးသည့်ရက် နှစ်ခုလုံးကို ရွေးပါ။ ဆုံးသည့်ရက်သည် စသည့်ရက်ထက် မစောရဘဲ ကာလသည် ၃၆၆ ရက်ထက် မပိုရပါ။",
        "account_account_not_found_msg": "ထိုအကောင့်ကို မတွေ့ပါ။",
        "account_account_invalid_msg": "ဤမှတ်တမ်းအတွက် သင့်ကိုယ်ပိုင်အကောင့်တစ်ခုကို ရွေးပါ။",
        "account_account_archived_msg": "ထိုအကောင့်ကို သိမ်းထားပါသည်။ အခြားအကောင့်ရွေးပါ သို့မဟုတ် အရင်ပြန်ဖွင့်ပါ။",
        "account_account_currency_mismatch_msg": "အကောင့်၏ ငွေကြေးသည် မှတ်တမ်း၏ ငွေကြေးနှင့် ကိုက်ညီရပါမည်။",
        "currency_not_available_msg": "ဤငွေကြေးကို အသစ်ထည့်ရန် မရနိုင်တော့ပါ။",
        "already_saved_msg": "ဤအချက်အလက်ကို သိမ်းပြီးသားဖြစ်ပါသည်။ ထပ်မထည့်မီ စာရင်းတွင် စစ်ကြည့်ပါ။",  # needs native review
        "repeat_not_found_msg": "ထိုထပ်တလဲလဲ စာရင်းကို မတွေ့ပါ။",
        "repeat_stopped_msg": "ဤထပ်တလဲလဲ စာရင်းကို ရပ်ထားပြီးဖြစ်သဖြင့် ပြင်၍မရပါ။ အသစ်တစ်ခု ပြုလုပ်ပါ။",
        "repeat_payer_only_msg": "ဤထပ်တလဲလဲ စာရင်းကို ကိုယ်ပိုင်အကောင့်မှ ပေးချေသူကိုယ်တိုင်သာ ပြင်နိုင်ပါသည်။ ရပ်ရန်မူ လုပ်နိုင်ပါသည်။",
        "repeat_still_active_msg": "ဤထပ်တလဲလဲသည် စာရင်းများ ထည့်နေဆဲဖြစ်ပါသည်။ အရင်ရပ်ပြီးမှ ဖျက်နိုင်ပါမည်။",  # needs native review
        "budget_no_category_msg": "ဘတ်ဂျက်တစ်ခုတွင် အနည်းဆုံး အမျိုးအစားတစ်ခု ပါရပါမည်။",  # needs native review
        "budget_category_repeated_msg": "{category} သည် ဤဘတ်ဂျက်တွင် နှစ်ကြိမ်ပါနေပါသည်။ တစ်ခုသာ ထားပါ။",  # needs native review
        "repeat_schedule_incomplete_msg": "ထပ်တလဲလဲ ကျရောက်မည့်နေ့ (ရက်သတ္တပတ်နေ့၊ လ၏နေ့ သို့မဟုတ် နှစ်၏နေ့စွဲ) ကို ရွေးပါ။",
        "family_move_not_editable_msg": "ငွေရွှေ့မှုကို ပြင်၍မရပါ။ ပြန်ရုပ်သိမ်းပြီး အသစ်ပြုလုပ်ပါ။",
        "family_use_move_undo_msg": "ဤစာရင်းသည် ငွေရွှေ့မှုဖြစ်ပါသည်။ နှစ်ဘက်လုံးကို အတူဖယ်ရှားရန် ငွေရွှေ့မှုကို ပြန်ရုပ်သိမ်းပါ။",
        "family_move_not_found_msg": "ထိုငွေရွှေ့မှုကို မတွေ့ပါ။",
        "family_move_gone_msg": "ဤငွေရွှေ့မှု၏ တစ်ဘက်မှာ မရှိတော့သဖြင့် ပြန်ရုပ်သိမ်း၍ မရပါ။",
        "family_move_is_payment_msg": "ဤစာရင်းသည် မိသားစုဘေလ်ပေးချေမှုဖြစ်ပါသည်။ ပြန်ယူရန် ဘေလ်စာရင်းကို ဖျက်ပါ။",
        "family_move_invalid_msg": "မတူသောအကောင့်နှစ်ခုကို ရွေးပါ။ အနည်းဆုံးတစ်ခုသည် သင့်ကိုယ်ပိုင်ဖြစ်ရပါမည်။",
        "family_move_currency_mismatch_msg": "အကောင့်နှစ်ခုလုံး ငွေကြေးတူရပါမည်။",
        "family_entry_changed_msg": "ဤစာရင်းကို ဤအတောအတွင်း ပြောင်းလဲထားပါသည်။ ပြန်လည်ဖွင့်ပြီး ထပ်ကြိုးစားပါ။",  # needs native review
        "family_split_total_msg": "ခွဲထားသော ပမာဏများ၏ စုစုပေါင်းသည် စာရင်း၏ ပမာဏနှင့် ညီရပါမည်။",  # needs native review
        "family_split_not_possible_msg": "ငွေရွှေ့မှုကို သို့မဟုတ် အဖွဲ့ဝင်တစ်ဦး၏ ကိုယ်ပိုင်အကောင့်မှ ပေးထားသော စာရင်းကို ခွဲ၍ မရပါ။",  # needs native review
        # needs native review: export_* (the app's own words where it has them)
        "export_sheet": "စာရင်းများ",
        "export_date": "ရက်စွဲ",
        "export_type": "အမျိုးအစား",
        "export_main_category": "ပင်မအမျိုးအစား",
        "export_category": "အမျိုးအစားခွဲ",
        "export_description": "ဖော်ပြချက်",
        "export_amount": "ပမာဏ",
        "export_currency": "ငွေကြေးအမျိုးအစား",
        "export_account": "အကောင့်",
        "export_added_by": "ထည့်သွင်းသူ",
        "export_for": "ဘယ်သူ့အတွက်",
        "export_inflow": "ဝင်ငွေ",
        "export_outflow": "ထွက်ငွေ",
        "export_move_in": "ငွေရွှေ့မှု (ဝင်)",
        "export_move_out": "ငွေရွှေ့မှု (ထွက်)",
        "export_whole_family": "မိသားစုတစ်ခုလုံး",
        "export_too_long_msg": "ဤကာလအတွင်း စာရင်း {limit} ခုထက် ပိုများနေပါသည်။ ပိုတိုသော ကာလကို ရွေးပါ။",
        # needs native review
        "sign_in_reminder_title": "Toe Pwar သို့ ဝင်ရောက်ပါ",
        "sign_in_reminder_msg": "သင် ထွက်သွားပါပြီ။ ဘတ်ဂျက်နှင့် ရည်မှန်းချက် သတိပေးချက်များ ဆက်လက်ရရှိရန် ပြန်လည်ဝင်ရောက်ပါ။",
        # App control (admin switches and maintenance): the standard texts when the owner wrote none.
        "feature_paused_msg": "{feature} ကို ခေတ္တရပ်ထားပါတယ်။ နောက်မှ ပြန်ကြိုးစားကြည့်ပါ။",
        "maintenance_msg": "တိုးပွား ကို ပြုပြင်ထိန်းသိမ်းနေပါတယ်။ မကြာမီ ပြန်ကြိုးစားကြည့်ပါ။",
        "announcement_open": "ဖွင့်ကြည့်ရန်",
        "app_switch_chat": "ကိုတိုးပွားနှင့် စကားပြောခြင်း",
        "app_switch_voice": "အသံဖြင့် မှတ်တမ်းတင်ခြင်း",
        "app_switch_receipts": "ဘောက်ချာ ဓာတ်ပုံများ",
        "app_switch_budget_ideas": "ဘတ်ဂျက် အကြံပြုချက်များ",
        "app_switch_reports": "အပတ်စဉ်နှင့် လစဉ် အစီရင်ခံစာများ",
        "app_switch_custom_reports": "စိတ်ကြိုက် အစီရင်ခံစာများ",
        "app_switch_translation": "မြန်မာဘာသာ ပြန်ဆိုခြင်း",
        "app_switch_signups": "အကောင့်သစ် ဖွင့်ခြင်း",
        "app_switch_free_trial": "အခမဲ့ စမ်းသုံးခြင်း",
        "app_switch_family_new": "မိသားစုအသစ်နှင့် ဖိတ်ခေါ်ခြင်း",
        "email_verify_subject": "သင့် တိုးပွား အကောင့်ကို အတည်ပြုပါ",
        "email_verify_heading": "တိုးပွား မှ ကြိုဆိုပါတယ်!",
        "email_verify_code_intro": "သင့်အီးမေးလ်လိပ်စာကို အတည်ပြုရန် ဤကုဒ်ကို အက်ပ်တွင် ထည့်ပါ။ ကုဒ်သည် မိနစ် ၃၀ အတွင်း သက်တမ်းကုန်ပါမည်။",  # needs native review
        "email_verify_footer": "တိုးပွား အကောင့် မဖွင့်ခဲ့ပါက ဤအီးမေးလ်ကို လျစ်လျူရှုနိုင်ပါတယ်။",
        "email_reset_subject": "တိုးပွား စကားဝှက် ပြန်လည်သတ်မှတ်ရန် ကုဒ်",
        "email_reset_heading": "စကားဝှက် ပြန်လည်သတ်မှတ်ခြင်း",
        "email_reset_intro": "စကားဝှက်ကို ပြန်လည်သတ်မှတ်ရန် အောက်ပါကုဒ်ကို အသုံးပြုပါ။ ကုဒ်သည် ၁၀ မိနစ်အတွင်း သက်တမ်းကုန်ပါမည်။",
        "email_reset_footer": "သင်မတောင်းဆိုခဲ့ပါက ဤအီးမေးလ်ကို စိတ်ချလက်ချ လျစ်လျူရှုနိုင်ပါတယ်။",
        "account_suspended_msg": "ဤအကောင့်ကို ရပ်ဆိုင်းထားပါသည်။ ကျွန်ုပ်တို့ထံ ဆက်သွယ်ပေးပါ။",
        "email_changed_subject": "တိုးပွား အကောင့်ဝင်သည့် အီးမေးလ် ပြောင်းလဲထားပါသည်",
        "email_changed_heading": "အကောင့်ဝင်သည့် အီးမေးလ် ပြောင်းလဲပြီး",
        "email_changed_intro": "တိုးပွား အကူအညီအဖွဲ့က သင် အကောင့်ဝင်ရာတွင် သုံးသော အီးမေးလ်ကို ပြောင်းလဲပေးထားပါသည်။ သင်ကိုယ်တိုင် တောင်းဆိုခဲ့ပါက ဘာမှ လုပ်ရန် မလိုပါ။ မတောင်းဆိုခဲ့ပါက ကျွန်ုပ်တို့ထံ ချက်ချင်း ဆက်သွယ်ပါ။",
        "email_changed_footer": "ဤလိပ်စာသည် တိုးပွား အကောင့်တစ်ခု၏ အကောင့်ဝင်သည့် အီးမေးလ် ဖြစ်ခဲ့သောကြောင့် ဤအီးမေးလ်ကို ရရှိခြင်း ဖြစ်ပါသည်။",
        "verify_page_verified_heading": "သင့်အီးမေးလ်ကို အတည်ပြုပြီးပါပြီ",  # needs native review
        "verify_page_already_heading": "ဤအီးမေးလ်ကို အတည်ပြုပြီးသား ဖြစ်ပါတယ်",  # needs native review
        "verify_page_signin": "တိုးပွား အက်ပ်သို့ ပြန်သွားပြီး အကောင့်ဝင်ပါ။",  # needs native review
        "verify_page_invalid": "အတည်ပြုလင့်ခ် မမှန်ကန်ပါ သို့မဟုတ် သက်တမ်းကုန်သွားပါပြီ။ လင့်ခ်အသစ် ထပ်မံတောင်းဆိုပါ။",  # needs native review
        "verify_page_resend": "တိုးပွား အက်ပ်ကို ဖွင့်ပြီး အကောင့်ဝင်ကာ ကုဒ်ကို ရယူပါ။",  # needs native review
        "feedback_reply_title": "သင့်အကြံပြုချက်အတွက် ပြန်ကြားချက်",  # needs native review
    }
}


async def get_user_language(user_id: str) -> str:
    """Get user's preferred language from user preferences or default to 'en'"""
    # [FIX] Added await
    user = await users_db.get_user(user_id)
    return user.get("language", "en") if user else "en"


def translate(key: str, language: str, **kwargs) -> str:
    """Get translated text with variable substitution"""
    import text_overrides  # here, not at module level: text_overrides reads this module's defaults
    lang = language if language in NOTIFICATION_TRANSLATIONS else "en"
    template = text_overrides.get(key, lang)  # an admin's override (cache only, never the database)
    if template is None:
        template = NOTIFICATION_TRANSLATIONS[lang].get(key) or NOTIFICATION_TRANSLATIONS["en"].get(key, key)
    return template.format(**kwargs)


async def get_user_notification_preferences(user_id: str) -> Dict[str, bool]:
    """Get user's notification preferences, return defaults if not set"""
    return _preferences_from(await prefs_db.get(user_id))


def _preferences_from(prefs: Optional[dict]) -> Dict[str, bool]:
    """The preferences map of a stored row (sql.notification_prefs), or the defaults when the person has no row."""
    if not prefs:
        default_prefs = {
            "goal_progress": True,
            "goal_milestone": True,
            "goal_approaching_date": True,
            "goal_achieved": True,
            "budget_started": True,
            "budget_ending_soon": True,
            "budget_threshold": True,
            "budget_exceeded": True,
            "budget_auto_created": True,
            "budget_now_active": True,
            "large_transaction": True,
            "unusual_spending": True,
            "payment_reminder": True,
            "recurring_transaction_created": True,
            "recurring_transaction_ended": True,
            "recurring_transaction_disabled": True,
            "weekly_insights_generated": True,
            "monthly_insights_generated": True,
            "custom_insight_ready": True,
            "custom_insight_failed": True,
        }
        return default_prefs

    return prefs.get("preferences", {})


async def should_send_notification(user_id: str, notification_type: str) -> bool:
    """Check if user wants to receive this type of notification"""
    # [FIX] Added await
    preferences = await get_user_notification_preferences(user_id)
    return preferences.get(notification_type, True)


# The type -> subject link table: the typed link (sql.notifications.SUBJECT_LINKS) that holds a notice's subject, by
# its type; None: the type links no subject (it may still link its book). Every type appears. The books migration
# (d846defddc6e) holds a frozen copy.
NOTIFICATION_LINKS: Dict[str, Optional[str]] = {
    **dict.fromkeys(("goal_progress", "goal_achieved", "goal_milestone", "goal_approaching_date"), "goal_id"),
    **dict.fromkeys(("budget_threshold", "budget_exceeded", "budget_ending_soon", "budget_now_active", "budget_started",
                     "budget_auto_created"), "budget_id"),
    # "Created" links the newest copy; "ended" and "disabled" (stopped) link the repeat.
    **dict.fromkeys(("large_transaction", "recurring_transaction_created"), "transaction_id"),
    **dict.fromkeys(("recurring_transaction_ended", "recurring_transaction_disabled"), "repeat_id"),
    **dict.fromkeys(("custom_insight_ready", "custom_insight_failed"), "custom_insight_id"),
    "family_invite": "family_invite_id",
    **dict.fromkeys(("family_invite_accepted", "family_removed", "family_owner", "family_admin", "family_member_left"),
                    "family_id"),
    **dict.fromkeys(("unusual_spending", "payment_reminder", "weekly_insights_generated", "monthly_insights_generated",
                     "subscription_expired", "trial_ending_soon", "trial_ends_today", "plan_ending_soon",
                     "plan_ends_today", "plan_activated", "upgrade_request_declined", "system_broadcast",
                     "admin_announcement", "daily_reminder"), None),
}


def shown_label(index, notice: dict) -> Optional[str]:
    """What a client sees as a notice's label: the category's current English name when the notice has a category_id
    (it keeps no label of its own then), else its stored label. index: sql.categories.load_index()."""
    category_id = notice.get("category_id")
    category = index.get(category_id) if category_id else None
    return category.name if category is not None else notice.get("label")


async def create_notification(
    user_id: str,
    notification_type: str,
    title: str,
    message: str,
    label: Optional[str] = None,
    category_id: Optional[str] = None,
    currency: Optional[str] = None,
    extra: Optional[dict] = None,
    links: Optional[Dict[str, Optional[str]]] = None,
) -> Optional[dict]:
    """Create a new notification (only if user has it enabled).

    label: what the notice is about, in words (a goal or budget name, ...). category_id: for a notice keyed by a
    category (its dedupe key); the notice shows the category's current name.

    links: the notice's typed links (sql.notifications.LINKS): its subject under the link its type names
    (NOTIFICATION_LINKS, e.g. {"budget_id": ...}) and the book it is about ({"book_id": ...}). A link whose row is
    already gone is stored NULL, so a notice never fails the action that sent it.
    extra: additional fields stored on the notification document (e.g. dedupe keys); not sent in the push payload.
    The push data carries subject_id (the subject link stored, "" if none) and book = 'family' when the notice's book
    is a family book (the app opens it in Family mode).
    """
    links = {k: v for k, v in (links or {}).items() if v is not None}
    subject = [k for k in links if k != "book_id"]
    if set(links) - set(notifications_db.LINKS) or subject not in ([], [NOTIFICATION_LINKS.get(notification_type)]):
        raise ValueError(f"A {notification_type} notice can't link {sorted(links)}")

    # One read for both checks: a suspended person, or an account held after an admin's delete, gets no notice at all
    # (stored or pushed; their devices are also gone), whatever their preferences say. Data jobs keep running; only
    # what would tell the person is dropped here.
    prefs, blocked = await prefs_db.get_with_suspension(user_id)
    if blocked:
        print(f"Skipping notification {notification_type} for user {user_id} (suspended or deleted)")
        return None
    if not _preferences_from(prefs).get(notification_type, True):
        print(f"Skipping notification {notification_type} for user {user_id} (disabled in preferences)")
        return None

    notification_id = str(uuid.uuid4())
    notification = {
        "_id": notification_id,
        "user_id": user_id,
        "type": notification_type,
        "title": title,
        "message": message,
        **links,
        "label": label,
        "category_id": category_id,
        "currency": currency,
        "created_at": datetime.now(UTC),
        "is_read": False
    }
    if extra:
        for key, value in extra.items():
            notification.setdefault(key, value)

    notification = await notifications_db.insert_notification(notification)
    if notification is None:  # it could not be stored (logged by insert_notification): no push either
        return None
    print(f"✅ Created notification {notification_type} for user {user_id}")
    subject_id = next((notification[k] for k in notifications_db.SUBJECT_LINKS if notification.get(k)), None)
    family = bool(notification.get("book_id")) and await books_db.is_family_book(notification["book_id"])

    # The push goes to every device of the user whose sign-in has not expired. The tokens are read here, on the event
    # loop: the worker thread that sends never touches the database.
    tokens = await devices_db.active_tokens(user_id, datetime.now(UTC))
    if not tokens:
        print(f"⚠️  User {user_id} has no signed-in device")
        return notification

    shown = label
    if category_id:
        from sql import categories as categories_db
        shown = shown_label(await categories_db.load_index(), notification)
    fcm_data = {
        "notification_id": notification_id,
        "type": notification_type,
        "subject_id": subject_id or "",
        "label": shown or "",
        "category_id": category_id or "",
        "currency": currency or "",
    }
    if family:
        # A family book's notice: the app's push-tap handler switches to Family mode first.
        fcm_data["book"] = "family"

    async def push():
        try:
            # The blocking Firebase call runs in a worker thread; the dead-token clean-up runs back on the loop.
            result = await asyncio.to_thread(send_push, tokens, title, message, fcm_data)
            await devices_db.delete_tokens(result.get("unregistered") or [])
        except Exception as e:
            print(f"❌ Error sending background FCM: {e}")

    # Fire and forget, keeping a strong reference until it completes so it can't be garbage-collected.
    task = asyncio.get_running_loop().create_task(push())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return notification


async def notification_recipients(book_id: str) -> Tuple[bool, List[str]]:
    """(is_family, recipients) of a book's notices: a personal book's go to its person; a family book's go to the
    family's active account members (who may be none). No such book (e.g. a person's id): (False, []), logged."""
    book = await books_db.get_book_row(book_id)
    if book is None:
        print(f"⚠️ No book {book_id}: its notice goes to nobody")
        return False, []
    if book["kind"] == "family":
        return True, await families_db.account_user_ids_for_book(book_id)
    return False, [book["person_id"]]


def _for_language(value: Any, lang: str) -> Any:
    """A value that depends on the reader's language is passed as a callable taking the language."""
    return value(lang) if callable(value) else value


async def create_person_notification_from_key(
    person_id: str,
    notification_type: str,
    title_key: str,
    msg_key: str,
    *,
    links: Optional[Dict[str, Optional[str]]] = None,
    notice_label: Any = None,
    currency: Optional[str] = None,
    extra: Optional[dict] = None,
    **fmt: Any,
) -> Optional[dict]:
    """create_notification for one person, with the title and message rendered from NOTIFICATION_TRANSLATIONS in that
    person's language. `notice_label` and the `fmt` values may be callables taking the language (e.g. a days phrase); the
    templates' {goal_name} placeholder is the notification's label. `links` as in create_notification. To tell everyone a
    book's notice is for, use create_notification_from_key."""
    lang = await get_user_language(person_id)
    name = _for_language(notice_label, lang)
    values = {"goal_name": name, **{k: _for_language(v, lang) for k, v in fmt.items()}}
    return await create_notification(
        user_id=person_id,
        notification_type=notification_type,
        title=translate(title_key, lang, **values),
        message=translate(msg_key, lang, **values),
        label=name,
        currency=currency,
        extra=extra,
        links=links,
    )


async def create_notification_from_key(
    book_id: str,
    notification_type: str,
    title_key: str,
    msg_key: str,
    *,
    subject: Optional[Dict[str, str]] = None,
    notice_label: Any = None,
    currency: Optional[str] = None,
    extra: Optional[dict] = None,
    leave_out: Collection[str] = (),
    **fmt: Any,
) -> List[dict]:
    """A book's notice, fanned out by the book's kind (notification_recipients), each one rendered in its reader's
    language (create_person_notification_from_key) and linked to the book (book_id) and to `subject` (its typed link,
    e.g. {"budget_id": ...}; see create_notification).

    A personal book: exactly one notification, for its person. A family book: one notification per active account
    member, each subject to that member's preferences and device (its book_id is what marks it as the family's).
    leave_out: the ids of people who get none.
    Returns the notifications stored (a member's failure is logged and skipped).
    """
    is_family, recipients = await notification_recipients(book_id)
    links = {**(subject or {}), "book_id": book_id}
    sent: List[dict] = []
    for recipient in recipients:
        if recipient in leave_out:
            continue
        try:
            notification = await create_person_notification_from_key(
                recipient, notification_type, title_key, msg_key,
                links=links, notice_label=notice_label, currency=currency, extra=extra, **fmt,
            )
        except Exception as e:
            if not is_family:
                raise
            print(f"❌ Could not send {notification_type} for family book {book_id} to member {recipient}: {e}")
            continue
        if notification:
            sent.append(notification)
    return sent


async def check_goal_notifications(book_id: str, goal_id: str, old_progress: float, new_progress: float,
                                   goal_label: str) -> Set[str]:
    """The notice of one change to a goal's saved money: only the highest step it crossed (25%, 50%, 75%, or achieved),
    so one payment over several steps sends one. Returns the ids of the people who got one (nobody when no step was
    crossed; not somebody who has that notice switched off)."""
    # [FIX] Added await
    goal = await goals_db.get_goal(goal_id, book_id)
    currency = goal.get("currency", "usd") if goal else "usd"

    milestone = max((m for m in (25, 50, 75, 100) if old_progress < m <= new_progress), default=None)
    sent: List[dict] = []
    if milestone == 100:
        sent = await create_notification_from_key(
            book_id, "goal_achieved", "goal_achieved_title", "goal_achieved_msg",
            subject={"goal_id": goal_id}, notice_label=goal_label, currency=currency,
        )
    elif milestone is not None:
        emoji = "💪" if milestone == 25 else "🎯" if milestone == 50 else "🎉"
        sent = await create_notification_from_key(
            book_id, "goal_progress", "goal_progress_title", "goal_progress_msg",
            subject={"goal_id": goal_id}, notice_label=goal_label, currency=currency, milestone=milestone,
            emoji=emoji,
        )
    return {notice["user_id"] for notice in sent}


async def check_milestone_amount(book_id: str, goal_id: str, old_amount: float, new_amount: float, goal_label: str,
                                 told: Collection[str] = ()):
    """Check for milestone amounts (every $1000 or 1M Ks). told: the people this same payment already sent a notice
    (check_goal_notifications): one payment, one notice."""
    # [FIX] Added await
    goal = await goals_db.get_goal(goal_id, book_id)
    currency = goal.get("currency", "usd") if goal else "usd"

    milestone_interval = {"mmk": 1_000_000}.get(currency, 1_000)  # a step per currency; any other code: 1,000

    old_milestone = int(old_amount / milestone_interval)
    new_milestone = int(new_amount / milestone_interval)

    if new_milestone > old_milestone:
        milestone_amount = new_milestone * milestone_interval
        await create_notification_from_key(
            book_id, "goal_milestone", "goal_milestone_title", "goal_milestone_msg",
            subject={"goal_id": goal_id}, notice_label=goal_label, currency=currency, leave_out=told,
            amount=currency_list.format_amount(milestone_amount, currency),
        )


def _days_text(days: int, lang: str) -> str:
    """Days phrase for templates. Myanmar templates already contain 'ရက်' after {days}."""
    if lang == "my":
        return str(days)
    return "1 day" if days == 1 else f"{days} days"


async def _books_of_person(person_id: str) -> List[str]:
    """The books whose reminders a person gets: their personal book, and their family's book while they are an active
    account member of a family."""
    book_ids = []
    personal = await books_db.personal_book_id(person_id)
    if personal:
        book_ids.append(personal)
    membership = await families_db.active_membership(person_id)
    family_book = await books_db.family_book_id(membership["family_id"]) if membership else None
    if family_book:
        book_ids.append(family_book)
    return book_ids


async def goal_deadline_reminders_for_person(person_id: str, today: date, tz: tzinfo) -> None:
    """The person's daily goal-deadline reminders (local_jobs, 09:00 on their clock): the active goals of their
    books (personal, and their family's) whose target date is near, counted in calendar days from the person's `today`.

    Each goal gets at most one reminder per threshold (the goal_reminder_days setting; 14/7/3/1 days by default) for a
    given target date for each person; thresholds are matched as ranges (e.g. 8-14 days -> the 14-day reminder) so a missed run or a goal created inside a
    window still gets it. A family goal's reminder goes to this member only (each member gets theirs in their own
    run, counted from their own today)."""
    thresholds = tunables.get("goal_reminder_days")
    window = (today - timedelta(days=1), today + timedelta(days=max(thresholds) + 1))
    since = datetime.now(UTC) - timedelta(hours=20)
    for book_id in await _books_of_person(person_id):
        for goal in await goals_db.list_goals(book_id, status="active", target_between=window):
            try:
                target_date = goal.get("target_date")
                if not target_date:
                    continue
                days_remaining = days_until(target_date, today)
                threshold = goal_reminder_threshold(days_remaining, thresholds=thresholds)
                if threshold is None:
                    continue
                goal_id = goal["_id"]
                target_key = as_calendar_date(target_date).isoformat()

                # Dedupe per person + goal + threshold + target date (a changed target date re-arms the reminders).
                # The 20h check also covers notifications created before these keys existed.
                if await notifications_db.approaching_reminder_exists([person_id], goal_id, threshold, target_key,
                                                                      since=since):
                    continue

                remaining = (goal.get("target_amount") or 0) - (goal.get("current_amount") or 0)
                currency = goal.get("currency", "usd")
                await create_person_notification_from_key(
                    person_id, "goal_approaching_date", "goal_approaching_title",
                    "goal_approaching_msg_with_remaining" if remaining > 0 else "goal_approaching_msg_achieved",
                    links={"goal_id": goal_id, "book_id": book_id},
                    notice_label=goal["name"],
                    currency=currency,
                    extra={"reminder_threshold": threshold, "reminder_target_date": target_key},
                    days=lambda lang, d=days_remaining: _days_text(d, lang),
                    remaining=currency_list.format_amount(remaining, currency),
                )
            except Exception as e:
                print(f"❌ Error checking target date for goal {goal.get('_id')} for {person_id}: {e}")


def _all_but(subjects: List[Tuple[str, date, tzinfo]], busy: Set[str]) -> Set[str]:
    return {subject_id for subject_id, _, _ in subjects} - busy


async def no_goal_reminder_due(people: List[Tuple[str, date, tzinfo]]) -> Set[str]:
    """Of these (person id, their today, their zone), those goal_deadline_reminders_for_person has nothing to tell."""
    return _all_but(people, await goals_db.people_to_remind([(person_id, today) for person_id, today, _ in people],
                                                            tunables.get("goal_reminder_days")))


async def send_budget_alert(book_id: str, budget: dict, level: int, category_name: Optional[str]) -> None:
    """The notice of a budget alert: `budget_threshold` for level 80, `budget_exceeded` for 100. category_name: the
    line's label, or None for the whole budget. The caller decides that it is due (budget_alerts.check_book)."""
    budget_id = budget.get("id") or budget.get("_id")
    currency = budget.get("currency") or "usd"
    budget_name = budget["name"]

    def budget_label(lang: str) -> str:
        return f"'{category_name}'" if category_name else ("overall" if lang == "en" else "စုစုပေါင်း")

    kind = "budget_threshold" if level == 80 else "budget_exceeded"
    await create_notification_from_key(
        book_id, kind, f"{kind}_title", f"{kind}_msg",
        subject={"budget_id": budget_id}, notice_label=budget_name, currency=currency, label=budget_label,
        budget_name=budget_name,
    )


async def budget_ending_reminders_for_person(person_id: str, today: date, tz: tzinfo) -> None:
    """The person's daily "budget ending soon" reminders (local_jobs, 09:00 on their clock): the running budgets of
    their books (personal, and their family's) whose last day is at most the budget_ending_soon_days setting (3 by default) calendar days after
    the person's `today` (0: it ends today).

    "Running" = its days include the person's own today (an exceeded budget is still running and must get the alert).
    That is decided from the dates on the person's calendar, not from the stored status: a budget's status is once per
    book (the book's zone, a family's owner), so for a member behind the owner it already reads "completed" on the
    member's last day, which would never get its "ends today". Budget ids are per period, so each person gets one
    "ending soon" per budget ever; a family budget's goes to this member only."""
    ending_days = tunables.get("budget_ending_soon_days")
    window = (today - timedelta(days=1), today + timedelta(days=ending_days + 1))
    for budget in await budgets_db.ending_soon_candidates(await _books_of_person(person_id), today, *window):
        try:
            book_id = budget["book_id"]
            start, end = budget.get("start_date"), budget.get("end_date")
            if not start or not end or not as_calendar_date(start) <= today <= as_calendar_date(end):
                continue
            days_until_end = days_until(budget["end_date"], today)
            if not is_budget_ending_soon(days_until_end, window=ending_days):
                continue
            budget_id = budget["_id"]
            if await notifications_db.exists([person_id], "budget_ending_soon", budget_id=budget_id):
                continue
            budget_name = budget["name"]
            await create_person_notification_from_key(
                person_id, "budget_ending_soon", "budget_ending_soon_title",
                "budget_ending_today_msg" if days_until_end == 0 else "budget_ending_soon_msg",
                links={"budget_id": budget_id, "book_id": book_id},
                notice_label=budget_name,
                currency=budget.get("currency", "usd"),
                budget_name=budget_name,
                days=lambda lang, d=days_until_end: _days_text(d, lang),
            )
        except Exception as e:
            print(f"❌ Error checking budget end for {budget.get('_id')} for {person_id}: {e}")


async def no_budget_ending(people: List[Tuple[str, date, tzinfo]]) -> Set[str]:
    """Of these (person id, their today, their zone), those budget_ending_reminders_for_person has nothing to tell."""
    return _all_but(people, await budgets_db.people_to_remind_of_end(
        [(person_id, today) for person_id, today, _ in people], tunables.get("budget_ending_soon_days")))


async def budget_now_active_for_book(book_id: str, today: date, tz: tzinfo) -> None:
    """The book's daily "budget now active" check (local_jobs, 09:00 on the book's clock): budgets whose start date
    (at most BUDGET_NOW_ACTIVE_LOOKBACK_DAYS before the book's `today`) has arrived and that were never announced. This
    job is the only sender of the notice (reading a budget or saving an entry never sends it); notify_budget_now_active_once
    sends it once (the started_notified flag).

    Then the book's daily alert check (budget_alerts.check_book), the safety net for an alert a missed check after an
    entry write left unsent."""
    import budget_alerts  # local: budget_alerts imports this module

    lookback_start = today - timedelta(days=BUDGET_NOW_ACTIVE_LOOKBACK_DAYS)
    # Candidates are read on the job's day (`tz`, `today`), so each one's status is its status on that day
    for budget in await budgets_db.now_active_candidates(book_id, lookback_start, today, tz=tz):
        try:
            if budget["status"] in ("active", "exceeded"):
                await notify_budget_now_active_once(budget)
        except Exception as e:
            print(f"❌ Error sending budget-now-active for {budget.get('_id')}: {e}")
    try:
        await budget_alerts.check_book(book_id)
    except Exception as e:
        print(f"❌ Error in the daily budget alert check of book {book_id}: {e}")


async def nothing_to_announce(books: List[Tuple[str, date, tzinfo]]) -> Set[str]:
    """Of these (book id, its today, its zone), the books budget_now_active_for_book has nothing to do for: no started
    budget to announce, and no alert of a running one left unsent."""
    import budget_alerts  # local: budget_alerts imports this module

    busy = await budgets_db.books_to_announce([(book_id, today) for book_id, today, _ in books],
                                              BUDGET_NOW_ACTIVE_LOOKBACK_DAYS)
    busy |= await budget_alerts.books_to_check([(book_id, tz) for book_id, _, tz in books if book_id not in busy],
                                               RUN_WITHIN)
    return _all_but(books, busy)


async def notify_budget_now_active_once(budget: Dict) -> bool:
    """Send the "budget now active" notification exactly once per budget.

    The started_notified flag is claimed atomically, so two runs of the daily job at
    once can't both send it. Budgets that already have a
    budget_now_active / budget_started notification (pre-flag data) are only flagged.
    Returns True if a notification was sent.
    """
    budget_id = budget["_id"]
    book_id = budget["book_id"]
    if not await budgets_db.claim_started_notice(budget_id):
        return False

    _, recipients = await notification_recipients(book_id)
    existing = await notifications_db.exists(recipients, ["budget_now_active", "budget_started"], budget_id=budget_id)
    if existing:
        return False

    budget_name = budget["name"]
    currency = budget.get("currency", "usd")
    await create_notification_from_key(
        book_id, "budget_now_active", "budget_now_active_title", "budget_now_active_msg",
        subject={"budget_id": budget_id}, notice_label=budget_name, currency=currency, budget_name=budget_name,
        amount=currency_list.format_amount(budget.get("total_budget") or 0, currency),
    )
    return True

async def notify_budget_started(book_id: str, budget_id: str, budget_name: str, total_budget: float, period: str):
    """Notify when a new budget is created and started. `period`: the budget's own (weekly, monthly, yearly, custom)."""
    currency = await budgets_db.budget_currency(budget_id) or "usd"
    message_key = f"budget_started_{period}_msg" if period in ("weekly", "monthly", "yearly") else "budget_started_msg"
    await create_notification_from_key(
        book_id, "budget_started", "budget_started_title", message_key,
        subject={"budget_id": budget_id}, notice_label=budget_name, currency=currency, budget_name=budget_name,
        amount=currency_list.format_amount(total_budget, currency),
    )


async def notify_budget_auto_created(book_id: str, budget_id: str, budget_name: str, was_ai: bool):
    """Notify when a budget is auto-created"""
    currency = await budgets_db.budget_currency(budget_id) or "usd"
    await create_notification_from_key(
        book_id, "budget_auto_created", "budget_auto_created_title",
        "budget_auto_created_msg_ai" if was_ai else "budget_auto_created_msg",
        subject={"budget_id": budget_id}, notice_label=budget_name, currency=currency, budget_name=budget_name,
    )


async def _personal_book_person(book_id: str) -> Optional[str]:
    """The person of a personal book; None for a family book (it gets no per-entry or spending-pattern notices, R14)
    or no such book."""
    book = await books_db.get_book_row(book_id)
    return book["person_id"] if book is not None and book["kind"] == "personal" else None


async def check_large_transaction(book_id: str, transaction: Dict, user_spending_profile: Dict = None):
    """Check if a transaction of the book is unusually large and notify its person (never for a family book: no
    per-entry notices)"""
    person_id = await _personal_book_person(book_id)
    if person_id is None:
        return
    amount = transaction["amount"]
    transaction_type = transaction["type"]
    description = transaction.get("description", "")
    currency = transaction.get("currency", "usd")
    # [FIX] Added await
    lang = await get_user_language(person_id)
    category = transaction["main_category"]  # the main's current name; shown in the person's language below
    shown_category = transaction.get("main_category_my") if lang == "my" and transaction.get("main_category_my") else category

    if transaction_type != "outflow":
        return

    minimum = tunables.amount_for("large_expense_min", currency)
    if minimum is None:  # no bar for this currency: nothing counts as large
        return
    if user_spending_profile and "avg_transaction" in user_spending_profile:
        threshold = user_spending_profile["avg_transaction"] * tunables.get("large_expense_multiple")
        threshold = max(threshold, minimum)
    else:
        threshold = 1.5 * minimum

    if amount >= threshold:
        # [FIX] Added await
        existing = await notifications_db.exists(person_id, "large_transaction", since=datetime.now(UTC) - timedelta(minutes=5))

        if not existing:
            merchant_info = f" at {description}" if description else ""
            if lang == "my" and description:
                merchant_info = f" {description} တွင်"

            formatted_amount = currency_list.format_amount(amount, currency)

            title = translate("large_transaction_title", lang)
            message = translate("large_transaction_msg", lang, 
                              amount=formatted_amount, merchant=merchant_info, category=shown_category)

            # [FIX] Added await
            await create_notification(
                user_id=person_id,
                notification_type="large_transaction",
                title=title,
                message=message,
                label=f"Large {category} expense",
                currency=currency,
                links={"transaction_id": transaction["_id"], "book_id": book_id},
            )


async def analyze_unusual_spending(book_id: str, tz: Optional[tzinfo] = None):
    """Analyze the book's spending patterns and notify its person about unusual activity (never for a family book: no
    per-entry notices, R14). tz: the person's zone when the caller has it (else it is read)."""
    from collections import defaultdict

    person_id = await _personal_book_person(book_id)
    if person_id is None:
        return

    now = datetime.now(UTC)
    # Transaction dates are local wall-clock values (no timezone), so the "this week" window is measured on the
    # person's wall clock (created_at stays real UTC).
    wall_now = local_now(tz if tz is not None else await person_zone(person_id), now)
    currencies = await transactions_db.currencies(book_id)
    # [FIX] Added await
    lang = await get_user_language(person_id)

    # Upper bound of the "this week" window: end of today on that wall clock, so
    # future-dated (planned) transactions don't count as this week's spending.
    end_of_today = wall_now.replace(hour=23, minute=59, second=59, microsecond=999999)

    for currency in currencies:
        this_week_start = wall_now - timedelta(days=7)
        recent_notification_cutoff = now - timedelta(days=7)
        this_week_transactions = await transactions_db.find_transactions(
            book_id, type_="outflow", currency=currency, date_from=this_week_start, date_to=end_of_today,
            include_transfers=False,
        )

        last_month_start = wall_now - timedelta(days=7 * (UNUSUAL_USUAL_WEEKS + 1))
        last_month_end = this_week_start
        last_month_transactions = await transactions_db.find_transactions(
            book_id, type_="outflow", currency=currency, date_from=last_month_start, date_before=last_month_end,
            include_transfers=False,
        )

        if len(last_month_transactions) < UNUSUAL_MIN_ENTRIES:
            continue

        # Grouped by the main category's id; the notice shows the main's current name
        this_week_by_category = defaultdict(float)
        last_month_by_category = defaultdict(float)
        main_names = {}

        for t in this_week_transactions:
            this_week_by_category[t["main_category_id"]] += t["amount"]
            main_names[t["main_category_id"]] = (
                t.get("main_category_my") if lang == "my" and t.get("main_category_my") else t["main_category"])

        for t in last_month_transactions:
            last_month_by_category[t["main_category_id"]] += t["amount"]

        week_multiple = tunables.get("unusual_week_multiple")
        min_diff = tunables.amount_for("unusual_week_min_diff", currency)
        if min_diff is None:  # no bar for this currency: skip its check
            continue

        for main_id, this_week_amount in this_week_by_category.items():
            if main_id not in last_month_by_category:
                continue

            weekly_avg = last_month_by_category[main_id] / UNUSUAL_USUAL_WEEKS

            if this_week_amount > weekly_avg * week_multiple and this_week_amount - weekly_avg > min_diff:
                # The main's id is the dedupe key (category_id), so a rename
                # doesn't repeat a notice
                existing = await notifications_db.exists(
                    person_id, "unusual_spending", category_id=main_id, currency=currency, since=recent_notification_cutoff
                )

                if not existing:
                    formatted_this_week = currency_list.format_amount(this_week_amount, currency)
                    formatted_avg = currency_list.format_amount(weekly_avg, currency)

                    title = translate("unusual_spending_title", lang)
                    message = translate("unusual_spending_msg", lang, 
                                      category=main_names[main_id], this_week=formatted_this_week, avg=formatted_avg)

                    # [FIX] Added await
                    await create_notification(
                        user_id=person_id,
                        notification_type="unusual_spending",
                        title=title,
                        message=message,
                        category_id=main_id,
                        currency=currency,
                        links={"book_id": book_id},
                    )


async def _detect_recurring_payments_for_book(book_id: str, now: datetime, today: date, tz: tzinfo):
    """Detect monthly recurring outflows in one book and send its person due-soon reminders (never for a family book,
    R14). `today` and `tz`: the person's."""
    from collections import defaultdict

    person_id = await _personal_book_person(book_id)
    if person_id is None:
        return

    lang = await get_user_language(person_id)
    currencies = await transactions_db.currencies(book_id)

    for currency in currencies:
        first = local_now(tz, now) - timedelta(days=PAYMENT_DAYS)
        transactions = await transactions_db.find_transactions(
            book_id, type_="outflow", currency=currency, date_from=first, include_transfers=False
        )

        if len(transactions) < PAYMENT_MIN_ENTRIES:
            continue

        recurring_patterns = defaultdict(list)

        for t in transactions:
            if not t.get("date"):
                continue
            sub_category = t.get("sub_category") or ""
            # The pattern is the description, else the category (by id, so a rename keeps its reminder history); the
            # skip rule below reads the words the person sees (the description or the category's current name)
            words = (t.get("description") or "").lower().strip() or sub_category.lower().strip()
            description_key = (t.get("description") or "").lower().strip()
            key = ("label", description_key) if description_key else ("category_id", t["category_id"])

            if len(words) < 3 or words in ["payment", "purchase", "expense"]:
                continue

            recurring_patterns[key].append({
                "date": as_wall_clock(t["date"]),
                "amount": t.get("amount") or 0,
                "category": t.get("main_category"),
                "sub_category": sub_category,
                "description": t.get("description") or sub_category or words
            })

        for (key_kind, key), occurrences in recurring_patterns.items():
            if len(occurrences) < 2:
                continue

            occurrences.sort(key=lambda x: x["date"])

            intervals = [
                (occurrences[i]["date"] - occurrences[i - 1]["date"]).days
                for i in range(1, len(occurrences))
            ]
            if not intervals:
                continue

            avg_interval = sum(intervals) / len(intervals)
            if not (PAYMENT_EVERY[0] <= avg_interval <= PAYMENT_EVERY[1]):
                continue

            next_expected = occurrences[-1]["date"] + timedelta(days=int(avg_interval))
            days_until_due = days_until(next_expected, today)

            if not (PAYMENT_DUE_IN[0] <= days_until_due <= PAYMENT_DUE_IN[1]):
                continue

            existing = await notifications_db.exists(
                person_id, "payment_reminder", **{key_kind: key}, currency=currency, since=now - timedelta(days=7)
            )
            if existing:
                continue

            formatted_amount = currency_list.format_amount(occurrences[-1]["amount"], currency)
            title = translate("payment_reminder_title", lang)
            message = translate("payment_reminder_msg", lang,
                                description=occurrences[-1]["description"],
                                amount=formatted_amount, days=days_until_due)

            await create_notification(
                user_id=person_id,
                notification_type="payment_reminder",
                title=title,
                message=message,
                **{key_kind: key},
                currency=currency,
                links={"book_id": book_id},
            )


async def payment_reminders_for_person(person_id: str, today: date, tz: tzinfo) -> None:
    """The person's daily recurring-payment reminders (local_jobs, 09:00 on their clock), from their personal book
    only (family books get no spending-pattern notices, R14)."""
    book_id = await books_db.personal_book_id(person_id)
    if book_id:
        await _detect_recurring_payments_for_book(book_id, datetime.now(UTC), today, tz)


async def no_payment_due(people: List[Tuple[str, date, tzinfo]]) -> Set[str]:
    """Of these (person id, their today, their zone), those payment_reminders_for_person surely has nothing to tell."""
    now = datetime.now(UTC)
    return _all_but(people, await transactions_db.people_with_payment_due(
        [(person_id, today, local_now(tz, now)) for person_id, today, tz in people], days=PAYMENT_DAYS,
        min_entries=PAYMENT_MIN_ENTRIES, every=PAYMENT_EVERY, due_in=PAYMENT_DUE_IN, slack=RUN_WITHIN))


async def daily_reminder_for_person(person_id: str, today: date, tz: tzinfo) -> None:
    """The person's daily reminder to write down what they spent (local_jobs, at the time they chose on their clock, for
    those who added nothing today: asked here too, for when the many could not be asked about at once). A run can be
    repeated, after an error or by a later tick when the process died: one stored since their midnight is this day's."""
    if await notifications_db.exists(person_id, "daily_reminder", since=local_midnight_utc(today, tz)):
        return
    if await added_something_today([(person_id, today, tz)]):
        return
    await create_person_notification_from_key(person_id, "daily_reminder", "daily_reminder_title", "daily_reminder_msg")


async def added_something_today(people: List[Tuple[str, date, tzinfo]]) -> Set[str]:
    """Of these (person id, their today, their zone), who added anything to any book since their midnight: the daily
    reminder has nothing to ask them."""
    return await transactions_db.added_since([(person_id, local_midnight_utc(today, tz)) for person_id, today, tz in people])


async def unusual_spending_for_person(person_id: str, today: date, tz: tzinfo) -> None:
    """The person's daily unusual-spending check (local_jobs, 08:00 on their clock), on their personal book only
    (family books get no spending-pattern notices, R14)."""
    book_id = await books_db.personal_book_id(person_id)
    if book_id:
        await analyze_unusual_spending(book_id, tz)


async def no_unusual_week(people: List[Tuple[str, date, tzinfo]]) -> Set[str]:
    """Of these (person id, their today, their zone), those unusual_spending_for_person surely has nothing to tell."""
    now = datetime.now(UTC)
    return _all_but(people, await transactions_db.people_with_unusual_week(
        [(person_id, local_now(tz, now)) for person_id, _, tz in people], usual_weeks=UNUSUAL_USUAL_WEEKS,
        min_entries=UNUSUAL_MIN_ENTRIES, multiple=tunables.get("unusual_week_multiple"),
        min_diffs=tunables.get("unusual_week_min_diff"), slack=RUN_WITHIN))


async def _notify_insights_generated(book_id: str, notification_type: str, title_key: str, msg_key: str,
                                     label_en: str, label_my: str):
    """The "insights ready" notice of a book, at most once per hour per book.

    The notice links its book (book_id): a family book's notice goes to every active account member, and the hourly
    dedupe looks for this book's notice only, so a member's own personal notice doesn't hold the family's back.
    """
    _, recipients = await notification_recipients(book_id)
    since = datetime.now(UTC) - timedelta(hours=1)
    if await notifications_db.exists(recipients, notification_type, book_id=book_id, since=since):
        print(f"Skipping duplicate {notification_type} notification for book {book_id}")
        return None

    await create_notification_from_key(
        book_id, notification_type, title_key, msg_key,
        notice_label=lambda lang: label_en if lang == "en" else label_my,
        currency=None,
    )


async def notify_monthly_insights_generated(book_id: str):
    """Notify when the book's monthly insights are generated (at most once per hour per book)"""
    await _notify_insights_generated(book_id, "monthly_insights_generated", "monthly_insights_title",
                                     "monthly_insights_msg", "Monthly Insights Tailored For You",
                                     "သင့်အတွက် ပြင်ဆင်ထားသော လစဉ်ထိုးထွင်းသိမြင်မှုများ")


async def notify_weekly_insights_generated(book_id: str):
    """Notify when the book's weekly insights are generated (at most once per hour per book)"""
    await _notify_insights_generated(book_id, "weekly_insights_generated", "weekly_insights_title",
                                     "weekly_insights_msg", "Weekly Insights Tailored For You",
                                     "သင့်အတွက် ပြင်ဆင်ထားသော အပတ်စဉ်ထိုးထွင်းသိမြင်မှုများ")


async def _notify_custom_insight(book_id: str, report_id: str, start: date, end: date, asker: Optional[str],
                                 notification_type: str, title_key: str, message_key: str) -> None:
    """Store one custom-insight notice, linked to the report (custom_insight_id: the app opens it) and its book.

    asker: the person who asked for a family book's report, who alone is told; None: the book's notice goes to
    whoever the book's notices go to (a personal book's person; every active member of a family book).
    Never raises: the report is already ready or failed, so a notice that cannot be stored is only logged.
    """
    subject = {"custom_insight_id": report_id}

    def report_range(lang: str) -> str:
        return f"{format_day(start, lang)} – {format_day(end, lang)}"
    try:
        if asker:
            await create_person_notification_from_key(
                asker, notification_type, title_key, message_key,
                links={**subject, "book_id": book_id}, range=report_range,
            )
        else:
            await create_notification_from_key(
                book_id, notification_type, title_key, message_key, subject=subject, range=report_range,
            )
    except Exception as e:
        print(f"❌ Could not send {notification_type} notification for report {report_id}: {e}")


async def notify_custom_insight_ready(book_id: str, report_id: str, start: date, end: date,
                                      asker: Optional[str] = None) -> None:
    """Tell the asker (see _notify_custom_insight) that the book's custom insight for start..end is ready."""
    await _notify_custom_insight(book_id, report_id, start, end, asker, "custom_insight_ready",
                                 "custom_insight_ready_title", "custom_insight_ready_msg")


async def notify_custom_insight_failed(book_id: str, report_id: str, start: date, end: date, refused: bool,
                                       asker: Optional[str] = None) -> None:
    """Tell the asker (see _notify_custom_insight) that the book's custom insight could not be made, and that it was
    not counted.

    refused=True: the question was off-topic (own message); same type and title as a plain failure.
    """
    await _notify_custom_insight(book_id, report_id, start, end, asker, "custom_insight_failed",
                                 "custom_insight_failed_title",
                                 "custom_insight_refused_msg" if refused else "custom_insight_failed_msg")
