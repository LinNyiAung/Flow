"""PostgreSQL schema (SQLAlchemy Core). Single source of truth for Alembic migrations.

Conventions (see docs/postgres-migration-plan.md):
- Primary keys are TEXT and keep the existing ids (uuid strings, "{parent}:{YYYYMMDD}").
- Money is NUMERIC (exact); AI cost NUMERIC(12,6).
- Transaction dates are the local date and time the person picked, with no timezone (timestamp without time zone).
  Calendar dates (budget start/end, goal target date, recurrence end and pointer, insight bounds) are DATE; a budget's
  end date is its inclusive last day. Instants are real UTC (timestamptz).
- Statuses/types are TEXT + CHECK constraints rather than Postgres enum types.
- user_id foreign keys cascade on delete, so deleting a user is one atomic operation.
- Book data (transactions, budgets, goals, insights, custom insights) is keyed by book_id -> books.id, never by a
  person's id: a person's personal book has its own id. users holds people only.
"""
import sqlalchemy
from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, DateTime, Double, ForeignKey, ForeignKeyConstraint, Index, Integer, MetaData,
    Numeric, SmallInteger, Table, Text, Time, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

metadata = MetaData(naming_convention={
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
})

TS = DateTime(timezone=True)
WALL_CLOCK = DateTime(timezone=False)  # a local date and time, with no timezone
MONEY = Numeric(18, 2)


def _user_fk(nullable: bool = False, ondelete: str = "CASCADE", index: bool = True) -> Column:
    return Column("user_id", Text, ForeignKey("users.id", ondelete=ondelete), nullable=nullable, index=index)


def _notice_link(name: str, table: str) -> Column:
    # No plain index: most rows have no link, so each link gets a partial index below (see NOTICE_LINK_INDEXES).
    return Column(name, Text, ForeignKey(f"{table}.id", ondelete="SET NULL"))


def _book_fk(index: bool = True) -> Column:
    """The owner of a row of book data: deleting the book (its person or family) deletes the row."""
    return Column("book_id", Text, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=index)


users = Table(
    "users", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("email", Text, nullable=False),
    Column("password", Text, nullable=False),  # bcrypt hash
    Column("password_version", Integer, nullable=False, server_default="0"),
    Column("password_changed_at", TS),
    # A person's plan is not stored here: it is plan_periods, read through the view user_plan_now.
    Column("usage_reset_at", TS),  # admin "reset usage": allowances and cost cap count from here
    Column("default_currency", Text, ForeignKey("currencies.code"), nullable=False, server_default="usd"),
    Column("language", Text, nullable=False, server_default="en"),
    Column("timezone", Text),  # the person's IANA zone, read from their phone; NULL: the default zone (tz_utils)
    Column("timezone_changed_at", TS),  # when timezone was last saved: it may change at most once per 24 hours
    Column("is_verified", Boolean, nullable=False, server_default=text("false")),
    Column("verified_at", TS),
    Column("last_sign_in_at", TS),  # the last successful app sign-in (email and password); NULL until one is recorded
    Column("welcome_done_at", TS),  # when they saw or skipped the app's welcome guide; NULL: the app still shows it
    # The daily reminder: from this time on their own clock (NULL: off), and when that was last set: a time that had
    # passed already on the day it was set starts the next day (local_jobs.OwnTime).
    Column("daily_reminder_time", Time),
    Column("daily_reminder_set_at", TS),
    Column("suspended_at", TS),  # set while an admin has the account suspended; NULL otherwise
    Column("suspended_reason", Text),  # why (1-500 characters), shown to admins only
    Column("suspended_by", Text),  # the admin id who suspended (no foreign key: admins can be deleted)
    # An admin's delete holds the account for 30 days (account_hold): hidden everywhere (sql.users.not_deleted),
    # nothing removed, then removed for good. NULL: not held.
    Column("deleted_at", TS),
    Column("deleted_by", Text),  # the admin id who deleted (no foreign key: admins can be deleted)
    Column("deleted_reason", Text),  # why (at most 200 characters), shown to super admins only
    Column("created_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("language IN ('en','my')", name="language"),
    CheckConstraint("password_version >= 0", name="password_version"),
    CheckConstraint("char_length(suspended_reason) <= 500", name="suspended_reason_len"),
    CheckConstraint("char_length(deleted_reason) <= 200", name="deleted_reason_len"),
    CheckConstraint("deleted_at IS NOT NULL OR (deleted_by IS NULL AND deleted_reason IS NULL)",
                    name="deleted_fields"),
    CheckConstraint("(daily_reminder_time IS NULL) = (daily_reminder_set_at IS NULL)", name="daily_reminder"),
)
Index("uq_users_lower_email", func.lower(users.c.email), unique=True)
Index("ix_users_created_at", users.c.created_at)
Index("ix_users_deleted_at", users.c.deleted_at, postgresql_where=users.c.deleted_at.isnot(None))

# One row per device a person is signed in on (its push token). A token belongs to exactly one account.
user_devices = Table(
    "user_devices", metadata,
    Column("id", Text, primary_key=True),
    _user_fk(),
    Column("token", Text, nullable=False),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("last_seen_at", TS, nullable=False, server_default=func.now()),  # every registration of the token
    # The exp of the sign-in token the device last registered with: after it, the device gets no pushes.
    Column("session_expires_at", TS, nullable=False),
    Column("sign_in_reminder_sent_at", TS),  # the "sign in again" reminder for the current expiry; NULL: not sent
    UniqueConstraint("token"),
)

transactions = Table(
    "transactions", metadata,
    Column("id", Text, primary_key=True),
    _book_fk(index=False),  # the composite indexes below lead with book_id
    Column("type", Text, nullable=False),
    Column("category_id", Text, ForeignKey("categories.id"), nullable=False, index=True),  # a sub
    Column("amount", MONEY, nullable=False),
    Column("currency", Text, ForeignKey("currencies.code"), nullable=False, server_default="usd"),
    Column("date", WALL_CLOCK, nullable=False),
    Column("description", Text),
    # The repeat that made this entry, or that it is the first entry of (a repeat's id is its first entry's id).
    Column("repeat_id", Text, ForeignKey("repeats.id", ondelete="SET NULL")),
    # Family book: who recorded it.
    Column("added_by_member_id", Text, ForeignKey("family_members.id", ondelete="SET NULL")),
    # The account the money went into or came out of (its foreign key is below).
    Column("account_id", Text, nullable=False),
    # A leg of a move (money moved between accounts, never income or spending): its money_moves row.
    Column("move_id", Text, ForeignKey("money_moves.id", ondelete="CASCADE"), index=True),
    # A family entry paid from a member's own account: the move that brought the money into the family wallet.
    Column("paid_by_move_id", Text, ForeignKey("money_moves.id", ondelete="SET NULL"), index=True),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
    # An account of the entry's own book, in the entry's currency. No cascade: deleting a book deletes its entries and
    # its accounts in the same statement.
    ForeignKeyConstraint(["account_id", "book_id", "currency"], ["accounts.id", "accounts.book_id", "accounts.currency"]),
    CheckConstraint("type IN ('inflow','outflow')", name="type"),
    CheckConstraint("amount > 0 AND amount < 1e16", name="amount_positive_finite"),
)
Index("ix_transactions_book_date", transactions.c.book_id, transactions.c.date)
Index("ix_transactions_book_type_date", transactions.c.book_id, transactions.c.type, transactions.c.date)
Index("ix_transactions_book_currency", transactions.c.book_id, transactions.c.currency)
Index("ix_transactions_repeat_date", transactions.c.repeat_id, transactions.c.date)
Index("ix_transactions_created_at", transactions.c.created_at)
Index("ix_transactions_book_created", transactions.c.book_id, transactions.c.created_at)  # last active / first entry per book
Index("ix_transactions_account_date", transactions.c.account_id, transactions.c.date)
Index("ix_transactions_added_by_member_id", transactions.c.added_by_member_id)  # the SET NULL FK's index

# Where a book's money is: a person's cash, mobile wallets and bank accounts, or a family book's wallet (one per
# currency). An account's balance is its opening balance plus the entries on it (money in minus money out).
accounts = Table(
    "accounts", metadata,
    Column("id", Text, primary_key=True),
    # No single-column book_id index: ix_accounts_book_position below leads with book_id.
    _book_fk(index=False),
    Column("kind", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("currency", Text, ForeignKey("currencies.code"), nullable=False),
    Column("opening_balance", MONEY, nullable=False, server_default="0"),
    Column("position", SmallInteger, nullable=False, server_default="0"),
    Column("archived_at", TS),
    Column("last_used_at", TS),  # the last personal entry or move created on it (the default account)
    Column("created_at", TS, nullable=False, server_default=func.now()),
    UniqueConstraint("id", "book_id", "currency"),  # what an entry's foreign key points at
    CheckConstraint("kind IN ('cash','mobile_wallet','bank','other','family_wallet')", name="kind"),
    CheckConstraint("opening_balance > -1e16 AND opening_balance < 1e16", name="opening_balance_finite"),
)
Index("ix_accounts_book_position", accounts.c.book_id, accounts.c.position)
# Names are unique per book and currency among accounts that aren't archived, ignoring case.
Index("uq_accounts_book_name", accounts.c.book_id, accounts.c.currency, func.lower(accounts.c.name), unique=True,
      postgresql_where=accounts.c.archived_at.is_(None))
Index("uq_accounts_family_wallet", accounts.c.book_id, accounts.c.currency, unique=True,
      postgresql_where=text("kind = 'family_wallet'"))

# One row per move of money between accounts; its legs are the entries with this move_id.
money_moves = Table(
    "money_moves", metadata,
    Column("id", Text, primary_key=True),
    Column("kind", Text, nullable=False),
    # The person who made it. SET NULL: a deleted person's moves keep the legs left in other books.
    Column("created_by", Text, ForeignKey("users.id", ondelete="SET NULL"), index=True),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("kind IN ('own_accounts','family_wallet','family_payment')", name="kind"),
)

# Family book. Each family owns one books row (kind 'family'); its transactions, budgets, goals and insights are stored
# under that book id. family_members.user_id is SET NULL so deleting a person never deletes family history.
families = Table(
    "families", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
)

# Books own the book data. Every person has exactly one personal book and every family exactly one family book; a book's
# id is a uuid4 of its own, never equal to a user id. ai_data_stale: Ko Toe Pwar's cached view of the book is out of date.
books = Table(
    "books", metadata,
    Column("id", Text, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("person_id", Text, ForeignKey("users.id", ondelete="CASCADE")),  # personal books only
    Column("family_id", Text, ForeignKey("families.id", ondelete="CASCADE")),  # family books only
    Column("ai_data_stale", Boolean, nullable=False, server_default=text("false")),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("(kind = 'personal' AND person_id IS NOT NULL AND family_id IS NULL) OR "
                    "(kind = 'family' AND family_id IS NOT NULL AND person_id IS NULL)", name="kind_owner"),
)
Index("uq_books_person_id", books.c.person_id, unique=True, postgresql_where=books.c.person_id.isnot(None))
Index("uq_books_family_id", books.c.family_id, unique=True, postgresql_where=books.c.family_id.isnot(None))

family_members = Table(
    "family_members", metadata,
    Column("id", Text, primary_key=True),
    Column("family_id", Text, ForeignKey("families.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("user_id", Text, ForeignKey("users.id", ondelete="SET NULL")),
    Column("display_name", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("role", Text),  # NULL for placeholders
    Column("status", Text, nullable=False, server_default="active"),
    Column("joined_at", TS, nullable=False, server_default=func.now()),
    Column("left_at", TS),
    CheckConstraint("kind IN ('account','placeholder')", name="kind"),
    CheckConstraint("role IS NULL OR role IN ('owner','admin','member')", name="role"),
    CheckConstraint("status IN ('active','former')", name="status"),
)
Index("ix_family_members_user_id", family_members.c.user_id)
# One family per person, and one owner per family.
Index("uq_family_members_user_active", family_members.c.user_id, unique=True,
      postgresql_where=text("status = 'active' AND user_id IS NOT NULL"))
Index("uq_family_members_owner_active", family_members.c.family_id, unique=True,
      postgresql_where=text("role = 'owner' AND status = 'active'"))

family_invites = Table(
    "family_invites", metadata,
    Column("id", Text, primary_key=True),
    Column("family_id", Text, ForeignKey("families.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("email", Text, nullable=False),  # stored lowercased
    Column("invited_by_member_id", Text, ForeignKey("family_members.id", ondelete="SET NULL")),
    Column("link_member_id", Text, ForeignKey("family_members.id", ondelete="SET NULL")),  # placeholder to take over
    Column("status", Text, nullable=False, server_default="pending"),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("expires_at", TS, nullable=False),
    CheckConstraint("status IN ('pending','accepted','declined','cancelled','expired')", name="status"),
)
Index("uq_family_invites_pending_email", family_invites.c.family_id, family_invites.c.email, unique=True,
      postgresql_where=text("status = 'pending'"))

transaction_beneficiaries = Table(
    "transaction_beneficiaries", metadata,
    Column("transaction_id", Text, ForeignKey("transactions.id", ondelete="CASCADE"), primary_key=True),
    Column("member_id", Text, ForeignKey("family_members.id", ondelete="CASCADE"), primary_key=True),
)
Index("ix_transaction_beneficiaries_member_id", transaction_beneficiaries.c.member_id)

# A repeating payment: the template of the entries it makes and the schedule it makes them on. Its id is its first
# entry's id; a copy's id is "<repeat id>:<YYYYMMDD>". last_created_date is the pointer: the date of the last occurrence
# handled. status: active (makes copies), stopped (by a person; stopped_on is the book's local date, NULL when it was
# already stopped when repeats moved off the first entry) or ended (its end date passed; stopped_on is that end date).
# A NULL account_id / pay_from_account_id (the account was deleted) means the book's default account in the currency / no
# payment from a member's account. payer_user_id and pay_from_account_id: the member whose own account pays a family
# bill, and that account.
repeats = Table(
    "repeats", metadata,
    Column("id", Text, primary_key=True),
    _book_fk(),
    Column("added_by_member_id", Text, ForeignKey("family_members.id", ondelete="SET NULL"), index=True),
    Column("type", Text, nullable=False),
    Column("category_id", Text, ForeignKey("categories.id"), nullable=False, index=True),  # a sub
    Column("amount", MONEY, nullable=False),
    Column("currency", Text, ForeignKey("currencies.code"), nullable=False),
    Column("account_id", Text, ForeignKey("accounts.id", ondelete="SET NULL"), index=True),
    Column("description", Text),
    Column("payer_user_id", Text, ForeignKey("users.id", ondelete="SET NULL"), index=True),
    Column("pay_from_account_id", Text, ForeignKey("accounts.id", ondelete="SET NULL"), index=True),
    Column("frequency", Text, nullable=False),
    Column("day_of_week", SmallInteger),
    Column("day_of_month", SmallInteger),
    Column("month", SmallInteger),
    Column("day_of_year", SmallInteger),
    Column("end_date", Date),
    Column("starts_at", WALL_CLOCK, nullable=False),  # the first entry's date and time
    Column("last_created_date", Date, nullable=False),
    Column("status", Text, nullable=False, server_default="active"),
    Column("stopped_on", Date),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("type IN ('inflow','outflow')", name="type"),
    CheckConstraint("amount > 0 AND amount < 1e16", name="amount_positive_finite"),
    CheckConstraint("frequency IN ('daily','weekly','monthly','annually')", name="frequency"),
    CheckConstraint("status IN ('active','stopped','ended')", name="status"),
    CheckConstraint("(frequency <> 'weekly' OR day_of_week IS NOT NULL) "
                    "AND (frequency <> 'monthly' OR day_of_month IS NOT NULL) "
                    "AND (frequency <> 'annually' OR (month IS NOT NULL AND day_of_year IS NOT NULL))", name="schedule"),
)

# Who a repeat's entries are for (a family book); no rows = Whole family.
repeat_beneficiaries = Table(
    "repeat_beneficiaries", metadata,
    Column("repeat_id", Text, ForeignKey("repeats.id", ondelete="CASCADE"), primary_key=True),
    Column("member_id", Text, ForeignKey("family_members.id", ondelete="CASCADE"), primary_key=True),
)
Index("ix_repeat_beneficiaries_member_id", repeat_beneficiaries.c.member_id)

goals = Table(
    "goals", metadata,
    Column("id", Text, primary_key=True),
    _book_fk(index=False),  # the composite indexes below lead with book_id
    Column("name", Text, nullable=False),
    Column("goal_type", Text, nullable=False),
    Column("status", Text, nullable=False, server_default="active"),
    Column("target_amount", MONEY, nullable=False),
    Column("currency", Text, ForeignKey("currencies.code"), nullable=False, server_default="usd"),
    Column("target_date", Date),
    Column("achieved_at", TS),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("goal_type IN ('savings','debt_reduction','large_purchase')", name="goal_type"),
    CheckConstraint("status IN ('active','achieved')", name="status"),
    CheckConstraint("target_amount > 0 AND target_amount < 1e16", name="target_positive_finite"),
)
Index("ix_goals_book_status_currency", goals.c.book_id, goals.c.status, goals.c.currency)
Index("ix_goals_status_target_date", goals.c.status, goals.c.target_date)

# A goal's money: one row per movement (the initial contribution, an Add, a Withdraw, or the balance carried over when
# history began). What a goal holds is the sum of its entries; there is no stored total. Entries are never edited or
# deleted on their own, only with their goal. added_by_member_id: the acting member in a family book, else NULL.
goal_entries = Table(
    "goal_entries", metadata,
    Column("id", Text, primary_key=True),
    Column("goal_id", Text, ForeignKey("goals.id", ondelete="CASCADE"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("amount", MONEY, nullable=False),  # signed: a withdraw is negative, every other kind positive
    Column("added_by_member_id", Text, ForeignKey("family_members.id", ondelete="SET NULL")),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("kind IN ('start','add','withdraw','carried_over')", name="kind"),
    CheckConstraint("(kind = 'withdraw' AND amount < 0) OR (kind <> 'withdraw' AND amount > 0)", name="amount_sign"),
    CheckConstraint("amount > -1e16 AND amount < 1e16", name="amount_finite"),
)
Index("ix_goal_entries_goal_created", goal_entries.c.goal_id, goal_entries.c.created_at, goal_entries.c.id)
Index("ix_goal_entries_added_by_member_id", goal_entries.c.added_by_member_id)  # the SET NULL FK's index

budgets = Table(
    "budgets", metadata,
    Column("id", Text, primary_key=True),
    _book_fk(index=False),  # the composite indexes below lead with book_id
    Column("name", Text, nullable=False),
    Column("description", Text),
    Column("period", Text, nullable=False),
    Column("currency", Text, ForeignKey("currencies.code"), nullable=False, server_default="usd"),
    Column("start_date", Date, nullable=False),
    Column("end_date", Date, nullable=False),  # the inclusive last day
    Column("total_budget", MONEY, nullable=False),
    Column("auto_create_enabled", Boolean, nullable=False, server_default=text("false")),
    Column("auto_create_with_ai", Boolean, nullable=False, server_default=text("false")),
    # The finished budget this one was auto-created from. A budget that is some budget's parent has been rolled over.
    Column("parent_budget_id", Text, ForeignKey("budgets.id", ondelete="SET NULL")),
    Column("auto_create_claimed_at", TS),
    Column("started_notified", Boolean, nullable=False, server_default=text("false")),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("period IN ('weekly','monthly','yearly','custom')", name="period"),
    CheckConstraint("end_date >= start_date", name="dates_ordered"),
    CheckConstraint("total_budget >= 0 AND total_budget < 1e16", name="total_non_negative_finite"),
)
Index("uq_budgets_rollover_child", budgets.c.book_id, budgets.c.parent_budget_id, budgets.c.start_date,
      unique=True, postgresql_where=budgets.c.parent_budget_id.isnot(None))
Index("ix_budgets_parent", budgets.c.parent_budget_id)
Index("ix_budgets_rollover_candidates", budgets.c.end_date, postgresql_where=budgets.c.auto_create_enabled)
Index("ix_budgets_book_window", budgets.c.book_id, budgets.c.currency, budgets.c.start_date, budgets.c.end_date)

budget_allocations = Table(
    "budget_allocations", metadata,
    Column("budget_id", Text, ForeignKey("budgets.id", ondelete="CASCADE"), primary_key=True),
    Column("position", SmallInteger, primary_key=True),
    Column("category_id", Text, ForeignKey("categories.id"), nullable=False, index=True),  # a main (main-only line) or a sub
    Column("allocated_amount", MONEY, nullable=False),
    # NaN / Infinity fail "< 1e16" (NUMERIC accepts both, and NaN sorts above every number).
    CheckConstraint("allocated_amount >= 0 AND allocated_amount < 1e16", name="amounts_finite"),
)

# Which budget alerts were sent: one row per (budget, line, level), claimed before the notice is sent, so each is sent once
# whatever the entries do later. line: a line's category_id, or '' for the whole budget; level: the 80% or 100% alert.
budget_alerts = Table(
    "budget_alerts", metadata,
    Column("budget_id", Text, ForeignKey("budgets.id", ondelete="CASCADE"), primary_key=True),
    Column("line", Text, primary_key=True),
    Column("level", SmallInteger, primary_key=True),
    Column("sent_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("level IN (80,100)", name="level"),
)

# What a family member deleted from a family book: append-only (no update or delete path); a row goes only with its book.
# item_id has no FK (the item is gone); snapshot is {"version": 1, "item": {...}, ...} (families.deletions).
book_deletions = Table(
    "book_deletions", metadata,
    Column("id", Text, primary_key=True),
    _book_fk(index=False),  # the composite index below leads with book_id
    Column("item_type", Text, nullable=False),
    Column("item_id", Text, nullable=False),
    Column("deleted_by_member_id", Text, ForeignKey("family_members.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("deleted_at", TS, nullable=False, server_default=func.now()),
    Column("title", Text, nullable=False),
    Column("amount", MONEY),
    Column("currency", Text, ForeignKey("currencies.code")),
    Column("snapshot", JSONB, nullable=False),
    CheckConstraint("item_type IN ('entry','move','goal','budget')", name="item_type"),
    CheckConstraint("amount IS NULL OR (amount > -1e16 AND amount < 1e16)", name="amount_finite"),
)
Index("ix_book_deletions_book_deleted", book_deletions.c.book_id, book_deletions.c.deleted_at.desc(),
      book_deletions.c.id.desc())

notifications = Table(
    "notifications", metadata,
    Column("id", Text, primary_key=True),
    _user_fk(index=False),  # ix_notifications_user_created leads with it
    Column("type", Text, nullable=False),
    Column("title", Text, nullable=False, server_default=""),
    Column("message", Text, nullable=False, server_default=""),
    # The notice's subject: at most one typed link, set by `type` (notification_service.NOTIFICATION_LINKS). SET NULL:
    # a notice outlives the thing it was about and keeps its text, it just stops opening it.
    _notice_link("goal_id", "goals"),
    _notice_link("budget_id", "budgets"),
    _notice_link("transaction_id", "transactions"),
    _notice_link("repeat_id", "repeats"),
    _notice_link("custom_insight_id", "custom_insights"),
    _notice_link("family_invite_id", "family_invites"),
    _notice_link("family_id", "families"),
    # The book the notice is about (a family book: the app opens it in Family mode); NULL: no book.
    _notice_link("book_id", "books"),
    # What the notice is about, in words (a goal or budget name, a family name, a repeat description), and, for a notice
    # keyed by a category (unusual spending, a payment reminder of a category), that category (its dedupe key).
    Column("label", Text),
    Column("category_id", Text, ForeignKey("categories.id")),
    Column("currency", Text, ForeignKey("currencies.code")),
    Column("is_read", Boolean, nullable=False, server_default=text("false")),
    Column("reminder_threshold", SmallInteger),
    Column("reminder_target_date", Date),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("num_nonnulls(goal_id, budget_id, transaction_id, repeat_id, custom_insight_id, family_invite_id, "
                    "family_id) <= 1", name="one_subject"),
)
Index("ix_notifications_user_created", notifications.c.user_id, notifications.c.created_at.desc())
Index("ix_notifications_user_unread", notifications.c.user_id, postgresql_where=~notifications.c.is_read)
Index("ix_notifications_user_type_created", notifications.c.user_id, notifications.c.type, notifications.c.created_at)
# One partial index per link: a notice has at most one or two, so the NULLs stay out of the index. A lookup
# `link = $1` (the SET NULL foreign key actions, the readers by link) implies IS NOT NULL, so it still uses them.
NOTICE_LINK_INDEXES = tuple(
    Index(f"ix_notifications_{link}", notifications.c[link], postgresql_where=notifications.c[link].isnot(None))
    for link in ("goal_id", "budget_id", "transaction_id", "repeat_id", "custom_insight_id", "family_invite_id",
                 "family_id", "book_id"))

notification_preferences = Table(
    "notification_preferences", metadata,
    Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("preferences", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
)

# Scheduled jobs that run at a local time (09:00 reminders, the 00:30 rollover, ...): one row per job, subject (a person
# or a book) and local date it ran for. A run first claims its row, so it runs at most once per local day; a failed
# run deletes its claim so the next tick retries.
local_job_runs = Table(
    "local_job_runs", metadata,
    Column("job", Text, primary_key=True),
    Column("subject_id", Text, primary_key=True),
    Column("local_date", Date, primary_key=True),
    Column("claimed_at", TS, nullable=False, server_default=func.now()),
    Column("done_at", TS),  # the run finished; NULL: running, or left by a process that died (sql.local_job_runs)
)
Index("ix_local_job_runs_done_at", local_job_runs.c.done_at)  # Background jobs' "Done in 24 h" (done_since)
# forget_before filters on local_date alone (the primary key leads with job, which claimed_for also filters on).
Index("ix_local_job_runs_local_date", local_job_runs.c.local_date)

insights = Table(
    "insights", metadata,
    Column("id", Text, primary_key=True),
    _book_fk(index=False),  # the composite indexes below lead with book_id
    Column("insight_type", Text, nullable=False),
    Column("ai_provider", Text, nullable=False),
    Column("content", Text, nullable=False),
    Column("content_mm", Text),
    Column("is_placeholder", Boolean, nullable=False, server_default=text("false")),
    Column("is_period_to_date", Boolean),
    Column("week_start", Date),
    Column("week_end", Date),
    Column("month_start", Date),
    Column("month_end", Date),
    Column("input_tokens", Integer),
    Column("output_tokens", Integer),
    Column("total_tokens", Integer),
    Column("expires_at", TS),
    Column("generated_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("insight_type IN ('weekly','monthly')", name="insight_type"),
    CheckConstraint("ai_provider IN ('openai','gemini','claude')", name="ai_provider"),
    CheckConstraint("btrim(content) <> ''", name="content_not_blank"),
)
Index("ix_insights_latest", insights.c.book_id, insights.c.ai_provider, insights.c.insight_type,
      insights.c.generated_at.desc())

# Custom insights (Pro): an AI report on a date range the user picks, optionally with a preset question or free-text
# instruction. A row is created `pending` and moves once to ready / failed / refused. At most one pending row per book.
# counter_keys: the quota counter rows the report reserved, as [feature, period, "YYYY-MM-DD"] lists (given back on failure).
# A deleted failed / refused row is kept hidden (deleted_at set, its text cleared) so it still counts as an attempt.
custom_insights = Table(
    "custom_insights", metadata,
    Column("id", Text, primary_key=True),
    # No single-column book_id index: ix_custom_insights_book_created below leads with book_id.
    _book_fk(index=False),
    Column("start_date", Date, nullable=False),
    Column("end_date", Date, nullable=False),
    Column("preset", Text),
    Column("instruction", Text),
    Column("instruction_key", Text, nullable=False, server_default=""),  # normalised instruction/preset, for reuse matching
    Column("status", Text, nullable=False, server_default="pending"),
    Column("content", Text),
    Column("content_mm", Text),
    Column("figures", JSONB),  # snapshot of the figures the report was written from
    Column("ai_provider", Text),
    Column("ai_model", Text),
    # What the AI used for a ready report. On a failed one, 0: no AI company answered, so nothing was paid for (it is
    # not an attempt, see sql.custom_insights); NULL: not known, so it is.
    Column("input_tokens", Integer),
    Column("output_tokens", Integer),
    Column("counter_keys", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("completed_at", TS),
    Column("deleted_at", TS),
    CheckConstraint("status IN ('pending','ready','failed','refused')", name="status"),
    CheckConstraint("end_date >= start_date", name="date_range"),
    CheckConstraint("preset IS NULL OR preset IN ('where_to_save','compare_previous','biggest_changes','budgets_goals')",
                    name="preset"),
    CheckConstraint("instruction IS NULL OR char_length(instruction) <= 300", name="instruction_length"),
    CheckConstraint("preset IS NULL OR instruction IS NULL", name="preset_or_instruction"),
    CheckConstraint("status <> 'ready' OR (content IS NOT NULL AND btrim(content) <> '')", name="ready_has_content"),
    CheckConstraint("deleted_at IS NULL OR status IN ('failed','refused')", name="deleted_only_failed_refused"),
)
Index("ix_custom_insights_book_created", custom_insights.c.book_id, custom_insights.c.created_at.desc())
Index("uq_custom_insights_pending_book", custom_insights.c.book_id, unique=True,
      postgresql_where=custom_insights.c.status == "pending")

chat_sessions = Table(
    "chat_sessions", metadata,
    Column("id", Text, primary_key=True),
    _user_fk(index=False),  # the person: chat history is private per person (ix_chat_sessions_user_updated leads with it)
    Column("book_id", Text, ForeignKey("books.id", ondelete="CASCADE"), nullable=False),  # the book chatted about
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
)
Index("ix_chat_sessions_user_updated", chat_sessions.c.user_id, chat_sessions.c.updated_at.desc())
Index("ix_chat_sessions_updated", chat_sessions.c.updated_at)
Index("ix_chat_sessions_book_id", chat_sessions.c.book_id)  # the CASCADE FK's index

chat_messages = Table(
    "chat_messages", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("session_id", Text, ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False),
    Column("role", Text, nullable=False),
    Column("content", Text, nullable=False),
    Column("timestamp", TS),
    CheckConstraint("role IN ('user','assistant')", name="role"),
)
Index("ix_chat_messages_session", chat_messages.c.session_id, chat_messages.c.id)
Index("ix_chat_messages_timestamp", chat_messages.c.timestamp)  # the admin trends' daily active counts scan by time

ai_usage = Table(
    "ai_usage", metadata,
    Column("id", Text, primary_key=True),
    # Who the spend is recorded under: the person (user_id), or a family book's own work (book_id, user_id NULL; it
    # counts toward the owner's cost cap). No CHECK: a deleted family's rows keep their cost with both NULL.
    # SET NULL: deleting a user must not change past AI cost (the admin Money figures).
    _user_fk(nullable=True, ondelete="SET NULL", index=False),  # ix_ai_usage_user_created leads with it
    Column("book_id", Text, ForeignKey("books.id", ondelete="SET NULL"), index=True),
    Column("feature_type", Text, nullable=False),
    Column("provider", Text, nullable=False),
    Column("model_name", Text, nullable=False),
    Column("input_tokens", Integer, nullable=False, server_default="0"),
    Column("output_tokens", Integer, nullable=False, server_default="0"),
    Column("total_tokens", Integer, nullable=False, server_default="0"),
    Column("estimated_cost_usd", Numeric(12, 6), nullable=False, server_default="0"),
    CheckConstraint("estimated_cost_usd >= 0 AND estimated_cost_usd < 1e6", name="cost_finite"),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    # The provider that failed before this one answered (a fallback happened); NULL = no fallback.
    Column("fallback_from", Text),
    CheckConstraint("fallback_from IS NULL OR fallback_from IN ('openai','gemini','claude')", name="fallback_from"),
    # Cost detail (migration e5b7c3a9d2f6), kept so a price change can be re-applied exactly. input_tokens is the
    # whole billed input; cached_input_tokens / cache_write_tokens / audio_input_tokens are parts of it.
    Column("served_model", Text),  # the model the provider says answered; NULL: not reported (or an older row)
    Column("cached_input_tokens", Integer, nullable=False, server_default="0"),
    Column("cache_write_tokens", Integer, nullable=False, server_default="0"),
    Column("audio_input_tokens", Integer, nullable=False, server_default="0"),
    Column("audio_seconds", Double),  # speech-to-text audio length, when the provider reports it
    Column("cost_estimated", Boolean, nullable=False, server_default=text("false")),  # tokens/duration estimated
    # used: the answer the user got; rejected: billed but unusable (the next provider was asked); cancelled: a
    # stream that ended early after text started. NULL (older rows) means used.
    Column("outcome", Text),
    CheckConstraint("outcome IS NULL OR outcome IN ('used','rejected','cancelled')", name="outcome"),
)
Index("ix_ai_usage_created_cost", ai_usage.c.created_at, postgresql_include=["estimated_cost_usd"])  # every created_at range; the alert's cost sum is index-only
Index("ix_ai_usage_user_created", ai_usage.c.user_id, ai_usage.c.created_at)
Index("ix_ai_usage_feature_created", ai_usage.c.feature_type, ai_usage.c.created_at)

# Admin-panel AI provider settings (one row per feature that has an override) and per-provider health.
ai_feature_settings = Table(
    "ai_feature_settings", metadata,
    Column("feature", Text, primary_key=True),
    Column("main_provider", Text, nullable=False),
    Column("main_model", Text, nullable=False),
    # NULL = default backups; [] = no backups; else a list of {"provider", "model"}.
    Column("backups", JSONB),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
    Column("updated_by", Text),
)

ai_provider_status = Table(
    "ai_provider_status", metadata,
    Column("provider", Text, primary_key=True),
    Column("last_error", Text),
    Column("last_error_at", TS),
    Column("last_success_at", TS),
)

# Plans and AI quotas. plan_limits / plan_settings hold the owner-editable allowances (seeded by the migration
# with plans.catalog's defaults); usage_counters counts what each user has used in the current week / month.
plan_limits = Table(
    "plan_limits", metadata,
    Column("plan", Text, primary_key=True),
    Column("feature", Text, primary_key=True),
    Column("mode", Text, nullable=False),
    Column("quota", Integer),  # counted only
    Column("period", Text),  # counted only
    CheckConstraint("plan IN ('free','plus','pro')", name="plan"),
    CheckConstraint("mode IN ('locked','included','counted')", name="mode"),
    CheckConstraint("period IS NULL OR period IN ('week','month')", name="period"),
    CheckConstraint("mode <> 'counted' OR (quota IS NOT NULL AND quota >= 0 AND period IS NOT NULL)", name="counted_complete"),
)

plan_settings = Table(
    "plan_settings", metadata,
    Column("plan", Text, primary_key=True),
    Column("cost_cap_usd", Numeric(12, 6), nullable=False),
    # What a paid plan costs, in whole kyat; null: the owner has not set it (the app shows no price).
    Column("price_monthly_mmk", Integer),
    Column("price_yearly_mmk", Integer),  # optional, a discount on 12 months
    # Family limits: account members (owner included) and placeholders. 0: the plan cannot create a family.
    Column("family_max_members", SmallInteger, nullable=False, server_default="0"),
    Column("family_max_placeholders", SmallInteger, nullable=False, server_default="0"),
    CheckConstraint("family_max_members BETWEEN 0 AND 50", name="family_max_members_range"),
    CheckConstraint("family_max_placeholders BETWEEN 0 AND 50", name="family_max_placeholders_range"),
    CheckConstraint("plan IN ('free','plus','pro')", name="plan"),
    CheckConstraint("cost_cap_usd >= 0", name="cost_cap_non_negative"),
    CheckConstraint("price_monthly_mmk IS NULL OR price_monthly_mmk > 0", name="price_monthly_positive"),
    CheckConstraint("price_yearly_mmk IS NULL OR price_yearly_mmk > 0", name="price_yearly_positive"),
    CheckConstraint("plan <> 'free' OR (price_monthly_mmk IS NULL AND price_yearly_mmk IS NULL)", name="free_has_no_price"),
    CheckConstraint("price_yearly_mmk IS NULL OR price_monthly_mmk IS NOT NULL", name="yearly_needs_monthly"),
)

app_settings = Table(
    "app_settings", metadata,
    Column("key", Text, primary_key=True),
    Column("value", Text, nullable=False),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
)

# An admin's replacement for one server text in one language (Texts tab); the code default is used when none.
text_overrides = Table(
    "text_overrides", metadata,
    Column("key", Text, primary_key=True),
    Column("lang", Text, primary_key=True),
    Column("text", Text, nullable=False),
    Column("replaced_default", Text, nullable=False),  # the default this override replaced when it was saved
    Column("version", Integer, nullable=False),
    Column("updated_by", Text),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
)

# A notice the owner shows inside the app to the users of some plans between two instants (App control).
announcements = Table(
    "announcements", metadata,
    Column("id", Text, primary_key=True),
    Column("text_en", Text, nullable=False),
    Column("text_my", Text, nullable=False),
    Column("style", Text, nullable=False),
    Column("link_url", Text),
    Column("link_label_en", Text),
    Column("link_label_my", Text),
    Column("plans", ARRAY(Text), nullable=False),
    Column("starts_at", TS, nullable=False),
    Column("ends_at", TS),  # null: no end
    Column("created_by", Text),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("style IN ('info','warning')", name="style"),
)

# Every admin broadcast: sent now, or scheduled for later (docs/superpowers/specs/2026-12-03-broadcast-history-design.md).
broadcasts = Table(
    "broadcasts", metadata,
    Column("id", Text, primary_key=True),
    Column("title", Text, nullable=False),
    Column("message", Text, nullable=False),
    Column("notification_type", Text, nullable=False),
    Column("target", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("send_at", TS, nullable=False),  # when it is meant to go; for send-now, the moment it was sent
    Column("created_by_id", Text),  # no foreign key: the record outlives a deleted admin
    Column("created_by_email", Text, nullable=False),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("started_at", TS),
    Column("sent_at", TS),
    Column("cancelled_at", TS),
    Column("cancelled_by_email", Text),
    Column("total_users", Integer),
    Column("notifications_sent", Integer),
    Column("fcm_sent", Integer),
    Column("fcm_failed", Integer),
    Column("error", Text),
    # target 'group': a saved group's name and rules copied in when it was scheduled or sent (no foreign key: the record
    # outlives the group; editing the group later changes nothing here).
    Column("group_id", Text),
    Column("group_name", Text),
    Column("group_rules", JSONB),
    CheckConstraint("notification_type IN ('system_broadcast','admin_announcement')", name="notification_type"),
    CheckConstraint("target IN ('all','free','plus','pro','paid','group')", name="target"),
    CheckConstraint("status IN ('scheduled','sending','sent','cancelled','missed','failed')", name="status"),
    CheckConstraint("(target = 'group') = (group_rules IS NOT NULL)", name="group_rules"),
)
Index("ix_broadcasts_status_send_at", broadcasts.c.status, broadcasts.c.send_at)
Index("ix_broadcasts_created_at", broadcasts.c.created_at)

usage_counters = Table(
    "usage_counters", metadata,
    Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("feature", Text, primary_key=True),
    Column("period", Text, primary_key=True),
    Column("period_start", Date, primary_key=True),
    Column("used", Integer, nullable=False, server_default="0"),
    CheckConstraint("period IN ('week','month')", name="period"),
    CheckConstraint("used >= 0", name="used_non_negative"),
)

# The saves a person's app sent with a key of its own (the Idempotency-Key header), so that the same save sent again is
# stored once (save_once). request_hash: the route, book and content it was sent with; result: the ids it stored. Kept
# 7 days (tidy.tidy_records).
saved_requests = Table(
    "saved_requests", metadata,
    Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("key", Text, primary_key=True),
    Column("request_hash", Text, nullable=False),
    Column("result", JSONB, nullable=False),
    Column("created_at", TS, nullable=False, server_default=func.now()),
)

# Upgrades are manual (no payments): a user asks for Plus or Pro from the app and the owner handles it in the admin
# panel. At most one pending request per user; a request is kept (done / dismissed) as history.
upgrade_requests = Table(
    "upgrade_requests", metadata,
    Column("id", Text, primary_key=True),
    _user_fk(),
    Column("plan", Text, nullable=False),
    Column("note", Text),
    Column("viber_number", Text),  # for the owner to contact the user on Viber; null: use the account email
    Column("billing", Text),  # 'month' / 'year', the price the user picked; null: the plan had no price
    Column("status", Text, nullable=False, server_default="pending"),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("handled_at", TS),
    Column("handled_by", Text),  # admin id (no foreign key: the record outlives a deleted admin)
    # Who is on it (a label, not a lock); cleared when that admin is deleted, or made a moderator while it is pending.
    Column("assigned_to", Text, ForeignKey("admins.id", ondelete="SET NULL")),
    Column("assigned_at", TS),
    Column("quoted_price_mmk", Integer),  # the price the person was shown when they asked; never recorded by itself
    CheckConstraint("plan IN ('plus','pro')", name="plan"),
    CheckConstraint("status IN ('pending','done','dismissed')", name="status"),
    CheckConstraint("note IS NULL OR char_length(note) <= 500", name="note_length"),
    CheckConstraint("billing IS NULL OR billing IN ('month','year')", name="billing"),
    CheckConstraint("quoted_price_mmk IS NULL OR quoted_price_mmk > 0", name="quoted_price_positive"),
)
Index("uq_upgrade_requests_pending_user", upgrade_requests.c.user_id, unique=True,
      postgresql_where=upgrade_requests.c.status == "pending")
Index("ix_upgrade_requests_status_created", upgrade_requests.c.status, upgrade_requests.c.created_at.desc())
Index("ix_upgrade_requests_assigned_pending", upgrade_requests.c.assigned_to,
      postgresql_where=upgrade_requests.c.status == "pending")

admins = Table(
    "admins", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("email", Text, nullable=False),
    Column("password", Text, nullable=False),  # bcrypt hash
    Column("role", Text, nullable=False),
    # New admins get a random version (admin_utils.initial_admin_password_version); 0 is
    # what the code assumes for legacy admins without one.
    Column("password_version", Integer, nullable=False, server_default="0"),
    Column("password_changed_at", TS),
    Column("last_login", TS),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    # A super admin's choice to get alerts / the daily summary by email (Alerts & summary page); off by default.
    Column("alert_email", Boolean, nullable=False, server_default=text("false")),
    Column("summary_email", Boolean, nullable=False, server_default=text("false")),
    CheckConstraint("role IN ('super_admin','admin','moderator')", name="role"),
)
Index("uq_admins_lower_email", func.lower(admins.c.email), unique=True)

# A private note an admin keeps about a person. Goes with the person; stays when its author is deleted.
admin_user_notes = Table(
    "admin_user_notes", metadata,
    Column("id", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("admin_id", Text, ForeignKey("admins.id", ondelete="SET NULL"), index=True),
    Column("admin_email", Text, nullable=False),  # the author's email as it was when written
    Column("body", Text, nullable=False),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("edited_at", TS),
    CheckConstraint("char_length(body) BETWEEN 1 AND 2000", name="body_len"),
)
Index("ix_admin_user_notes_user_id_created_at", admin_user_notes.c.user_id, admin_user_notes.c.created_at.desc())

# Labels admins put on people (Tester, VIP, ...). Three are seeded by the migration with fixed ids.
admin_tags = Table(
    "admin_tags", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("tone", Text, nullable=False),  # jade | gold | blue | red | grey
    Column("created_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("char_length(name) BETWEEN 1 AND 24", name="name_len"),
    CheckConstraint("tone IN ('jade','gold','blue','red','grey')", name="tone"),
)
Index("uq_admin_tags_lower_name", func.lower(admin_tags.c.name), unique=True)

# Which person has which label; the adder stays null when that admin is deleted.
user_tags = Table(
    "user_tags", metadata,
    Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Text, ForeignKey("admin_tags.id", ondelete="CASCADE"), primary_key=True, index=True),
    Column("added_by_admin_id", Text, ForeignKey("admins.id", ondelete="SET NULL")),
    Column("added_at", TS, nullable=False, server_default=func.now()),
)

# A verification code out (sign-up or "resend"), or a lockout after wrong ones: an HMAC, never the code itself. Links
# that were sent before there were codes: the sha256 of the token (token_hash, expires_at). Deleted when the code or
# link is used; working state, not a log.
email_verifications = Table(
    "email_verifications", metadata,
    Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("token_hash", Text),
    Column("expires_at", TS),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("code_hash", Text),
    Column("code_expires_at", TS),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("attempts_since", TS),
    Column("locked_until", TS),
    CheckConstraint("(token_hash IS NULL) = (expires_at IS NULL)", name="link"),
    CheckConstraint("(code_hash IS NULL) = (code_expires_at IS NULL)", name="code"),
)

# A password reset in flight, or a lockout still running, for one person OR one admin. The code is an HMAC and the
# reset token a sha256, never the values themselves. The lockout lives here because it must outlive the code it
# locked; a row kept only for an ended lockout is harmless (the next request starts a fresh window).
password_resets = Table(
    "password_resets", metadata,
    Column("id", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE")),
    Column("admin_id", Text, ForeignKey("admins.id", ondelete="CASCADE")),
    Column("otp_hash", Text),
    Column("otp_expires_at", TS),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("attempts_since", TS),
    Column("locked_until", TS),
    Column("token_hash", Text),
    Column("token_expires_at", TS),
    UniqueConstraint("user_id"),
    UniqueConstraint("admin_id"),
    CheckConstraint("(user_id IS NULL) <> (admin_id IS NULL)", name="one_owner"),
    CheckConstraint("(otp_hash IS NULL) = (otp_expires_at IS NULL)", name="otp_pair"),
    CheckConstraint("(token_hash IS NULL) = (token_expires_at IS NULL)", name="token_pair"),
    CheckConstraint("admin_id IS NULL OR token_hash IS NULL", name="admin_no_token"),  # an admin's code sets the password
    CheckConstraint("attempts >= 0", name="attempts_nonnegative"),
)

admin_action_logs = Table(
    "admin_action_logs", metadata,
    Column("id", Text, primary_key=True),
    # No foreign keys: the audit trail outlives deleted admins and users.
    Column("admin_id", Text),  # NULL: no admin row (a failed admin sign-in)
    Column("admin_email", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("target_user_id", Text),
    Column("target_user_email", Text),
    Column("details", Text),
    Column("timestamp", TS, nullable=False, server_default=func.now()),
)
Index("ix_admin_action_logs_timestamp", admin_action_logs.c.timestamp.desc())
Index("ix_admin_action_logs_admin_email_ts", func.lower(admin_action_logs.c.admin_email),
      admin_action_logs.c.timestamp.desc())
Index("ix_admin_action_logs_action_ts", admin_action_logs.c.action, admin_action_logs.c.timestamp.desc())
Index("ix_admin_action_logs_target_ts", admin_action_logs.c.target_user_id, admin_action_logs.c.timestamp.desc(),
      postgresql_where=admin_action_logs.c.target_user_id.isnot(None))  # last_action_at

# ---------------------------------------------------------------- running the app (Background jobs, alerts)
# One row per run of a scheduled job, written by the scheduler's listener (job_events.py). triggered_by is the admin id
# of a Run now (no foreign key: the record outlives the admin). detail: {"duration_ms"} and, for the local ticks,
# {"ran", "failed"} per local job. Kept 14 days (tidy.tidy_records).
job_runs = Table(
    "job_runs", metadata,
    Column("id", Text, primary_key=True),
    Column("job_id", Text, nullable=False),
    Column("started_at", TS, nullable=False),
    Column("finished_at", TS),
    Column("status", Text, nullable=False),
    Column("trigger", Text, nullable=False, server_default="schedule"),
    Column("triggered_by", Text),
    Column("summary", Text),
    Column("problems", Integer, nullable=False, server_default="0"),
    Column("error", Text),
    Column("detail", JSONB),
    CheckConstraint("status IN ('running','ok','problem','failed','skipped','missed','interrupted')", name="status"),
    CheckConstraint("trigger IN ('schedule','manual')", name="trigger"),
    CheckConstraint("char_length(summary) <= 200", name="summary_len"),
    CheckConstraint("problems >= 0", name="problems_nonnegative"),
    CheckConstraint("char_length(error) <= 500", name="error_len"),
)
Index("ix_job_runs_job_started", job_runs.c.job_id, job_runs.c.started_at.desc())
Index("ix_job_runs_started", job_runs.c.started_at)

# A problem an alert went out about. At most one open row per (rule, key) (claimed by inserting it); a `once` row is
# written closed and never repeats. closed_quietly: closed without a "Fixed" message (its day ended, its rule was
# switched off or retired, its job left the catalogue). Resolved rows are deleted after 90 days (tidy.tidy_records).
alert_events = Table(
    "alert_events", metadata,
    Column("id", Text, primary_key=True),
    Column("rule", Text, nullable=False),
    Column("key", Text, nullable=False),
    Column("label", Text, nullable=False),
    Column("once", Boolean, nullable=False, server_default=text("false")),
    Column("opened_at", TS, nullable=False),
    Column("last_sent_at", TS),
    Column("sent_count", Integer, nullable=False, server_default="0"),
    Column("value", Numeric),
    Column("resolved_at", TS),
    Column("closed_quietly", Boolean, nullable=False, server_default=text("false")),
)
Index("ux_alert_events_open", alert_events.c.rule, alert_events.c.key, unique=True,
      postgresql_where=alert_events.c.resolved_at.is_(None) & ~alert_events.c.once)
Index("ux_alert_events_once", alert_events.c.rule, alert_events.c.key, unique=True,
      postgresql_where=alert_events.c.once)
Index("ix_alert_events_opened", alert_events.c.opened_at)

# Each start of the server process, with the checkout's commit and the database's migration. The newest 50 are kept.
server_starts = Table(
    "server_starts", metadata,
    Column("id", Text, primary_key=True),
    Column("started_at", TS, nullable=False, index=True),
    Column("commit", Text),
    Column("migration", Text),
)

feedback = Table(
    "feedback", metadata,
    Column("id", Text, primary_key=True),
    _user_fk(),
    Column("category", Text, nullable=False),
    Column("message", Text, nullable=False),
    Column("rating", SmallInteger),
    Column("screenshot_url", Text),
    Column("status", Text, nullable=False, server_default="pending"),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    # Who is on it (a label, not a lock); cleared when that admin is deleted, or made a moderator before it is resolved.
    Column("assigned_to", Text, ForeignKey("admins.id", ondelete="SET NULL")),
    Column("assigned_at", TS),
    CheckConstraint("category IN ('bug','feature_request','general','usability')", name="category"),
    # waiting: waiting on the person (not counted as pending anywhere)
    CheckConstraint("status IN ('pending','waiting','reviewed','resolved')", name="status"),
    CheckConstraint("rating IS NULL OR rating BETWEEN 1 AND 5", name="rating"),
)
Index("ix_feedback_created", feedback.c.created_at.desc())
Index("ix_feedback_assigned_status", feedback.c.assigned_to, feedback.c.status)

# A reply an admin sent to a feedback's person (into their app inbox, with a push to `devices` phones). Goes with the
# feedback; admin_id has no foreign key (the record outlives the admin).
feedback_replies = Table(
    "feedback_replies", metadata,
    Column("id", Text, primary_key=True),
    Column("feedback_id", Text, ForeignKey("feedback.id", ondelete="CASCADE"), nullable=False),
    Column("admin_id", Text),
    Column("admin_email", Text, nullable=False),
    Column("message", Text, nullable=False),
    Column("sent_at", TS, nullable=False, server_default=func.now()),
    Column("devices", Integer, nullable=False, server_default="0"),
    CheckConstraint("char_length(message) BETWEEN 1 AND 300", name="message_len"),
)
Index("ix_feedback_replies_feedback_sent", feedback_replies.c.feedback_id, feedback_replies.c.sent_at)

# A saved group of people: 1 to 10 rules ([{field, op, value}]) that must all match, worked out when used. Never a list
# of people. Names are unique ignoring case.
saved_groups = Table(
    "saved_groups", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("rules", JSONB, nullable=False),
    Column("created_by_id", Text),
    Column("created_by_email", Text, nullable=False),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
    Column("updated_by_email", Text),
    Column("last_used_at", TS),
    CheckConstraint("char_length(name) BETWEEN 1 AND 60", name="name_len"),
)
Index("uq_saved_groups_lower_name", func.lower(saved_groups.c.name), unique=True)

# One row per save of Plans, App control or announcements (an edit, an undo, a schedule's start or end): items are
# [{key, before, after}]. Append-only; starts empty at deploy. Admin ids have no foreign key.
settings_changes = Table(
    "settings_changes", metadata,
    Column("id", Text, primary_key=True),
    Column("area", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("items", JSONB, nullable=False),
    Column("summary", Text, nullable=False),
    Column("admin_id", Text),
    Column("admin_email", Text, nullable=False),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("undoes_id", Text),
    Column("schedule_id", Text),
    CheckConstraint("area IN ('plans','app_control','announcements')", name="area"),
    CheckConstraint("kind IN ('edit','undo','schedule_start','schedule_end')", name="kind"),
    CheckConstraint("char_length(summary) <= 2000", name="summary_len"),
)
Index("ix_settings_changes_area_created", settings_changes.c.area, settings_changes.c.created_at.desc())
Index("ix_settings_changes_undoes", settings_changes.c.undoes_id)

# A plan change that starts (and optionally ends) by itself: items [{key, value}], before captured at the start.
plan_schedules = Table(
    "plan_schedules", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("items", JSONB, nullable=False),
    Column("before", JSONB),
    Column("starts_at", TS, nullable=False),
    Column("ends_at", TS),  # null: no end
    Column("has_price", Boolean, nullable=False),
    Column("status", Text, nullable=False),
    Column("start_change_id", Text),
    Column("end_change_id", Text),
    Column("error", Text),
    Column("created_by_id", Text),
    Column("created_by_email", Text, nullable=False),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("cancelled_at", TS),
    Column("cancelled_by_email", Text),
    Column("started_at", TS),
    Column("finished_at", TS),
    CheckConstraint("char_length(name) BETWEEN 1 AND 60", name="name_len"),
    CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="ends_after_start"),
    CheckConstraint("status IN ('scheduled','running','done','ended','cancelled','missed','failed')", name="status"),
    CheckConstraint("char_length(error) <= 500", name="error_len"),
)
Index("ix_plan_schedules_status_starts", plan_schedules.c.status, plan_schedules.c.starts_at)
Index("ix_plan_schedules_status_ends", plan_schedules.c.status, plan_schedules.c.ends_at)

# The one list of currencies. `code` is lowercase and permanent; rows are never deleted (switching one off is `active`).
# `aliases` are the words a reader maps to the code (K, ks, kyat). Every currency column references code.
currencies = Table(
    "currencies", metadata,
    Column("code", Text, primary_key=True),
    Column("symbol", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("name_my", Text),
    Column("decimals", SmallInteger, nullable=False),
    Column("position", SmallInteger, nullable=False),
    Column("active", Boolean, nullable=False, server_default=text("true")),
    Column("aliases", ARRAY(Text), nullable=False, server_default=text("'{}'")),
    CheckConstraint("decimals BETWEEN 0 AND 2", name="decimals"),  # MONEY keeps 2
)

# One row per category, main (parent_id NULL) or sub. The id is permanent; `key` is a fixed code word for the seeded
# categories the code relies on (never shown or edited); name_my is the optional Myanmar name; icon is for mains.
categories = Table(
    "categories", metadata,
    Column("id", Text, primary_key=True),
    Column("type", Text, nullable=False),
    Column("parent_id", Text, ForeignKey("categories.id")),
    Column("name", Text, nullable=False),
    Column("name_my", Text),
    Column("position", SmallInteger, nullable=False),
    Column("hidden", Boolean, nullable=False, server_default=text("false")),
    Column("icon", Text),
    Column("key", Text),
    CheckConstraint("type IN ('inflow','outflow')", name="type"),
    UniqueConstraint("key"),
)
# English names are unique per type among visible mains, and among visible subs across all mains (case-insensitive).
# A legacy hidden category keeps its exact name, whatever it collides with.
Index("uq_categories_main_name", categories.c.type, func.lower(categories.c.name), unique=True,
      postgresql_where=categories.c.parent_id.is_(None) & ~categories.c.hidden)
Index("uq_categories_sub_name", categories.c.type, func.lower(categories.c.name), unique=True,
      postgresql_where=categories.c.parent_id.isnot(None) & ~categories.c.hidden)
Index("ix_categories_parent", categories.c.parent_id)

app_versions = Table(
    "app_versions", metadata,
    Column("id", Text, primary_key=True),
    Column("version", Text, nullable=False),
    Column("platform", Text, nullable=False),
    Column("download_url", Text, nullable=False),
    Column("release_notes", Text),
    Column("is_force_update", Boolean, nullable=False, server_default=text("false")),
    Column("min_supported_version", Text),
    Column("is_active", Boolean, nullable=False, server_default=text("true")),
    Column("created_by_email", Text),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS),
    UniqueConstraint("version", "platform", name="uq_app_versions_version_platform"),
    CheckConstraint("platform IN ('android','ios','all')", name="platform"),
)
Index("ix_app_versions_platform_active", app_versions.c.platform, app_versions.c.is_active, app_versions.c.created_at)

# ---------------------------------------------------------------- money (admin Money tab)
# One row per grant that brought money in (or was marked as a gift). The user link becomes NULL when the user is
# deleted: the row, and the email it was taken for, stay and still count.
payments = Table(
    "payments", metadata,
    Column("id", Text, primary_key=True),
    Column("user_id", Text, ForeignKey("users.id", ondelete="SET NULL"), index=True),
    Column("user_email", Text, nullable=False),
    Column("plan", Text, nullable=False),
    Column("months", SmallInteger, nullable=False),
    Column("amount_mmk", Integer, nullable=False),  # whole kyat
    Column("source", Text, nullable=False),
    Column("list_price_mmk", Integer),  # the listed price used (a snapshot); NULL for a typed amount
    Column("paid_at", TS, nullable=False),
    Column("admin_id", Text),  # no foreign key: the record outlives a deleted admin
    Column("created_at", TS, nullable=False, server_default=func.now()),
    Column("updated_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("plan IN ('plus','pro')", name="plan"),
    CheckConstraint("source IN ('entered','list_price','estimated')", name="source"),
    CheckConstraint("months BETWEEN 0 AND 1200", name="months_range"),
    CheckConstraint("amount_mmk BETWEEN 0 AND 100000000", name="amount_range"),
)
Index("ix_payments_paid_at", payments.c.paid_at)

# ---------------------------------------------------------------- plan history
# One row per stretch of a paid plan (Plus or Pro) a person had. Open (ended_at NULL) is the current one, at most one per
# person; ends_at NULL is a lifetime plan. A person with no open row is on Free. At most one 'trial' row per person: the
# free trial is claimed once. granted_by / ended_by are admin ids with no foreign key (the history outlives an admin).
plan_periods = Table(
    "plan_periods", metadata,
    Column("id", Text, primary_key=True),
    # No plain user_id index: ix_plan_periods_user_ended below already leads with user_id.
    Column("user_id", Text, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("plan", Text, nullable=False),
    Column("source", Text, nullable=False),
    Column("starts_at", TS, nullable=False),
    Column("ends_at", TS),  # NULL = lifetime
    Column("ended_at", TS),  # NULL = the current period
    Column("end_reason", Text),
    Column("granted_by", Text),
    Column("ended_by", Text),
    Column("upgrade_request_id", Text, ForeignKey("upgrade_requests.id", ondelete="SET NULL")),
    Column("payment_id", Text, ForeignKey("payments.id", ondelete="SET NULL")),
    Column("reminder_soon_at", TS),  # when "your plan ends soon" went out for this period's end date
    Column("reminder_last_at", TS),  # when "your plan ends today" went out
    Column("created_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("plan IN ('plus','pro')", name="plan"),
    CheckConstraint("source IN ('trial','admin','request','migrated')", name="source"),
    CheckConstraint("end_reason IN ('expired','replaced','ended_by_admin')", name="end_reason"),
    CheckConstraint("(ended_at IS NULL) = (end_reason IS NULL)", name="ended_with_reason"),
    CheckConstraint("ends_at IS NULL OR ends_at >= starts_at", name="ends_after_start"),
    CheckConstraint("ended_at IS NULL OR ended_at >= starts_at", name="ended_after_start"),
)
Index("uq_plan_periods_open_user", plan_periods.c.user_id, unique=True,
      postgresql_where=plan_periods.c.ended_at.is_(None))
Index("uq_plan_periods_trial_user", plan_periods.c.user_id, unique=True,
      postgresql_where=plan_periods.c.source == "trial")
Index("ix_plan_periods_user_ended", plan_periods.c.user_id, plan_periods.c.ended_at.desc())
Index("ix_plan_periods_upgrade_request_id", plan_periods.c.upgrade_request_id)
Index("ix_plan_periods_payment_id", plan_periods.c.payment_id)
Index("ix_plan_periods_ends_at", plan_periods.c.ends_at)  # the Growth renewal and reminder counts

# A person's plan now, derived from plan_periods: the migration creates this view (it is not in `metadata`, so the test
# reset's TRUNCATE and Alembic's autogenerate skip it). One row per user.
user_plan_now = sqlalchemy.table(
    "user_plan_now",
    sqlalchemy.column("user_id", Text),
    sqlalchemy.column("period_id", Text),
    sqlalchemy.column("plan", Text),
    sqlalchemy.column("source", Text),
    sqlalchemy.column("starts_at", TS),
    sqlalchemy.column("ends_at", TS),
    sqlalchemy.column("ended_at", TS),
    sqlalchemy.column("end_reason", Text),
    sqlalchemy.column("reminder_soon_at", TS),
    sqlalchemy.column("reminder_last_at", TS),
    sqlalchemy.column("subscription_type", Text),
    sqlalchemy.column("subscription_expires_at", TS),
    sqlalchemy.column("trial_ends_at", TS),
    sqlalchemy.column("has_claimed_free_trial", Boolean),
)

# Regular costs other than AI (hosting, a domain and so on); counted in every month from from_month to to_month.
bills = Table(
    "bills", metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("amount", Numeric(12, 2), nullable=False),
    Column("currency", Text, nullable=False),
    Column("every", Text, nullable=False),
    Column("from_month", Date, nullable=False),  # the 1st of the month
    Column("to_month", Date),  # NULL: still paying
    Column("created_at", TS, nullable=False, server_default=func.now()),
    CheckConstraint("currency IN ('usd','mmk')", name="currency"),
    CheckConstraint("every IN ('month','year')", name="every"),
    CheckConstraint("amount >= 0", name="amount_non_negative"),
    CheckConstraint("to_month IS NULL OR to_month >= from_month", name="months_order"),
)

# Kyat per US dollar, from a month until the next row's month.
exchange_rates = Table(
    "exchange_rates", metadata,
    Column("id", Text, primary_key=True),
    Column("mmk_per_usd", Numeric(12, 4), nullable=False),
    Column("from_month", Date, nullable=False),  # the 1st of the month
    Column("set_by", Text, nullable=False),
    Column("created_at", TS, nullable=False, server_default=func.now()),
    UniqueConstraint("from_month", name="uq_exchange_rates_from_month"),
    CheckConstraint("mmk_per_usd > 0", name="rate_positive"),
)

# Every save of a rate (append-only; sql.money.set_rate writes one row when a month's value is new or different, in the
# same transaction as the rate). previous_mmk_per_usd: the month's value before, NULL when it had none. admin_id has no
# foreign key, and there is none to exchange_rates: a change outlives an admin and a rate row. before_history: copied
# in by the migration from a rate row that existed then (earlier values of that month are only in the Activity log).
exchange_rate_changes = Table(
    "exchange_rate_changes", metadata,
    Column("id", Text, primary_key=True),
    Column("from_month", Date, nullable=False),  # the 1st of the month
    Column("mmk_per_usd", Numeric(12, 4), nullable=False),
    Column("previous_mmk_per_usd", Numeric(12, 4)),
    Column("admin_id", Text),
    Column("admin_email", Text, nullable=False),
    Column("changed_at", TS, nullable=False, server_default=func.now()),
    Column("before_history", Boolean, nullable=False, server_default=text("false")),
    CheckConstraint("mmk_per_usd > 0", name="rate_positive"),
)
Index("ix_exchange_rate_changes_month_changed", exchange_rate_changes.c.from_month,
      exchange_rate_changes.c.changed_at.desc())
Index("ix_exchange_rate_changes_changed", exchange_rate_changes.c.changed_at.desc())
