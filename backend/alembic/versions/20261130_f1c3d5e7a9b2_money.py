"""money

payments (one row per plan grant that brought money in), bills (regular costs) and exchange_rates (kyat per US dollar
from a month), and an index on chat_messages.timestamp for the admin trends. Downgrade drops them.

Revision ID: f1c3d5e7a9b2
Revises: e7b2c5a9d3f1
Create Date: 2026-11-30 12:00:00.000000
"""
import math
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f1c3d5e7a9b2'
down_revision: Union[str, None] = 'e7b2c5a9d3f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The limits of the payments table (ck_payments_months_range, ck_payments_amount_range).
MAX_MONTHS = 1200
MAX_AMOUNT_MMK = 100_000_000
# A same-plan event closer than this to the user's earlier one is a re-save or a fix, not a renewal.
RESAVE_DAYS = 25
# An `upgrade_request_granted` line belongs to the plan change logged within this many seconds of it.
GRANT_MATCH_SECONDS = 60
UNKNOWN_EMAIL = 'deleted user'


# Copies of money_pricing.months_from_days and list_price_mmk: a migration must not import backend modules.
def months_from_days(days: float) -> int:
    return max(0, math.floor(days / 30 + 0.5))


def list_price_mmk(plan: str, months: int, prices: Dict[str, Dict[str, Optional[int]]]) -> int:
    price = prices.get(plan) or {}
    monthly, yearly = price.get('monthly'), price.get('yearly')
    if monthly is None:
        return 0
    if months >= 12 and yearly is not None:
        return yearly * (months // 12) + monthly * (months % 12)
    return monthly * months


def _utc(value: Any) -> datetime:
    """A datetime, or a date (taken as its midnight), as an aware UTC datetime."""
    if not isinstance(value, datetime):
        value = datetime.combine(value, time.min)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def build_estimates(events: List[Dict[str, Any]], grants: List[Dict[str, Any]], users: Dict[str, Dict[str, Any]],
                    prices: Dict[str, Dict[str, Optional[int]]], now: datetime) -> List[Dict[str, Any]]:
    """Payment rows (source 'estimated') for plan changes logged before payments were tracked.

    events: {user_id, user_email, plan, at, admin_id} for each plan change naming plus or pro; grants: {user_id, until,
    at} for each one-click grant line; users: {id: {subscription_type, subscription_expires_at}} for users that still
    exist. A same-plan event under 25 days after the user's earlier one is merged into it. Length: the matching grant's
    end date; else, for the user's last event, their current end date (same plan); else the next event; else 1 month.
    Rows that round to 0 months, or exceed what the table holds, are skipped. See the design spec, "Estimate for grants
    before this ships"."""
    by_user: Dict[str, List[Dict[str, Any]]] = {}
    for e in sorted(events, key=lambda e: _utc(e['at'])):
        if _utc(e['at']) <= now:
            by_user.setdefault(e['user_id'], []).append(e)

    rows: List[Dict[str, Any]] = []
    for uid, user_events in by_user.items():
        kept: List[Dict[str, Any]] = []
        last_of_plan: Dict[str, datetime] = {}
        for e in user_events:
            at = _utc(e['at'])
            before = last_of_plan.get(e['plan'])
            if before is not None and at - before < timedelta(days=RESAVE_DAYS):
                continue
            last_of_plan[e['plan']] = at
            kept.append(e)

        user = users.get(uid)
        for i, e in enumerate(kept):
            at = _utc(e['at'])
            near = [g for g in grants if g['user_id'] == uid and abs((_utc(g['at']) - at).total_seconds()) <= GRANT_MATCH_SECONDS]
            near.sort(key=lambda g: abs((_utc(g['at']) - at).total_seconds()))
            end: Optional[datetime] = None
            if near:
                end = _utc(near[0]['until'])
            elif i + 1 < len(kept):
                end = _utc(kept[i + 1]['at'])
            elif user is not None and user.get('subscription_type') == e['plan'] and user.get('subscription_expires_at'):
                end = _utc(user['subscription_expires_at'])
            months = months_from_days(max(0.0, (end - at) / timedelta(days=1))) if end is not None else 1
            if months < 1 or months > MAX_MONTHS:
                continue
            amount = list_price_mmk(e['plan'], months, prices)
            if amount > MAX_AMOUNT_MMK:
                continue
            rows.append({
                'id': str(uuid.uuid4()),
                'user_id': uid if user is not None else None,
                'user_email': e['user_email'],
                'plan': e['plan'],
                'months': months,
                'amount_mmk': amount,
                'source': 'estimated',
                'list_price_mmk': amount,
                'paid_at': at,
                'admin_id': e.get('admin_id'),
            })
    return rows


_PLAN_LINE = re.compile(r'^Updated subscription to (plus|pro)\b', re.IGNORECASE)
_GRANT_LINE = re.compile(r'^(?:plus|pro) until (\d{4}-\d{2}-\d{2})\s*$', re.IGNORECASE)


def _estimate_old_grants(conn) -> None:
    """Read the log and write the estimated rows, once: nothing happens when estimated rows already exist."""
    if conn.execute(sa.text("SELECT 1 FROM payments WHERE source = 'estimated' LIMIT 1")).first():
        return
    logs = conn.execute(sa.text(
        "SELECT l.action, l.details, l.target_user_id, l.target_user_email, l.admin_id, l.timestamp, u.email AS email "
        "FROM admin_action_logs l LEFT JOIN users u ON u.id = l.target_user_id "
        "WHERE l.action IN ('updated_user_subscription', 'upgrade_request_granted') AND l.target_user_id IS NOT NULL "
        "ORDER BY l.timestamp")).mappings().all()
    events: List[Dict[str, Any]] = []
    grants: List[Dict[str, Any]] = []
    for r in logs:
        details = r['details'] or ''
        if r['action'] == 'updated_user_subscription':
            m = _PLAN_LINE.match(details)
            if m:
                # The user's email now; for a deleted user the one the line kept, else a placeholder.
                events.append({'user_id': r['target_user_id'], 'plan': m.group(1).lower(), 'at': r['timestamp'],
                               'user_email': r['email'] or r['target_user_email'] or UNKNOWN_EMAIL,
                               'admin_id': r['admin_id']})
        else:
            m = _GRANT_LINE.match(details)
            if m:
                try:
                    until = date.fromisoformat(m.group(1))
                except ValueError:
                    continue
                grants.append({'user_id': r['target_user_id'], 'until': until, 'at': r['timestamp']})
    if not events:
        return
    users = {r['id']: {'subscription_type': r['subscription_type'],
                       'subscription_expires_at': r['subscription_expires_at']}
             for r in conn.execute(sa.text("SELECT id, subscription_type, subscription_expires_at FROM users")).mappings()}
    prices = {r['plan']: {'monthly': r['price_monthly_mmk'], 'yearly': r['price_yearly_mmk']}
              for r in conn.execute(sa.text("SELECT plan, price_monthly_mmk, price_yearly_mmk FROM plan_settings")).mappings()}
    rows = build_estimates(events, grants, users, prices, datetime.now(timezone.utc))
    if rows:
        payments = sa.table('payments', *(sa.column(c) for c in rows[0]))
        conn.execute(sa.insert(payments), rows)


def upgrade() -> None:
    op.create_table(
        'payments',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=True),
        sa.Column('user_email', sa.Text(), nullable=False),
        sa.Column('plan', sa.Text(), nullable=False),
        sa.Column('months', sa.SmallInteger(), nullable=False),
        sa.Column('amount_mmk', sa.Integer(), nullable=False),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('list_price_mmk', sa.Integer(), nullable=True),
        sa.Column('paid_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('admin_id', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("plan IN ('plus','pro')", name=op.f('ck_payments_plan')),
        sa.CheckConstraint("source IN ('entered','list_price','estimated')", name=op.f('ck_payments_source')),
        sa.CheckConstraint("months BETWEEN 0 AND 1200", name=op.f('ck_payments_months_range')),
        sa.CheckConstraint("amount_mmk BETWEEN 0 AND 100000000", name=op.f('ck_payments_amount_range')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_payments_user_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_payments')),
    )
    op.create_index(op.f('ix_payments_user_id'), 'payments', ['user_id'], unique=False)
    op.create_index('ix_payments_paid_at', 'payments', ['paid_at'], unique=False)

    op.create_table(
        'bills',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('currency', sa.Text(), nullable=False),
        sa.Column('every', sa.Text(), nullable=False),
        sa.Column('from_month', sa.Date(), nullable=False),
        sa.Column('to_month', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("currency IN ('usd','mmk')", name=op.f('ck_bills_currency')),
        sa.CheckConstraint("every IN ('month','year')", name=op.f('ck_bills_every')),
        sa.CheckConstraint("amount >= 0", name=op.f('ck_bills_amount_non_negative')),
        sa.CheckConstraint("to_month IS NULL OR to_month >= from_month", name=op.f('ck_bills_months_order')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_bills')),
    )

    op.create_table(
        'exchange_rates',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('mmk_per_usd', sa.Numeric(12, 4), nullable=False),
        sa.Column('from_month', sa.Date(), nullable=False),
        sa.Column('set_by', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("mmk_per_usd > 0", name=op.f('ck_exchange_rates_rate_positive')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_exchange_rates')),
        sa.UniqueConstraint('from_month', name='uq_exchange_rates_from_month'),
    )

    # The admin trends count chat messages per day: scan them by time.
    op.create_index('ix_chat_messages_timestamp', 'chat_messages', ['timestamp'], unique=False)

    # A deleted user's AI spend must stay in past months' AI cost: SET NULL instead of CASCADE.
    op.drop_constraint('fk_ai_usage_user_id_users', 'ai_usage', type_='foreignkey')
    op.create_foreign_key('fk_ai_usage_user_id_users', 'ai_usage', 'users', ['user_id'], ['id'], ondelete='SET NULL')

    _estimate_old_grants(op.get_bind())


def downgrade() -> None:
    op.drop_constraint('fk_ai_usage_user_id_users', 'ai_usage', type_='foreignkey')
    op.create_foreign_key('fk_ai_usage_user_id_users', 'ai_usage', 'users', ['user_id'], ['id'], ondelete='CASCADE')
    op.drop_index('ix_chat_messages_timestamp', table_name='chat_messages')
    op.drop_table('exchange_rates')
    op.drop_table('bills')
    op.drop_index('ix_payments_paid_at', table_name='payments')
    op.drop_index(op.f('ix_payments_user_id'), table_name='payments')
    op.drop_table('payments')
