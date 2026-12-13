"""repeats: a repeating payment gets its own table

A schedule used to live on the entry that started it (recurrence_* columns) and its copies pointed back at it
(parent_transaction_id). Now `repeats` holds the template and the schedule, `repeat_beneficiaries` who it is for, and
entries link to it with `transactions.repeat_id`; notices about a repeat link it with `notifications.repeat_id`.

Upgrade copies every entry that has a schedule into a repeat with the same id (copy ids are built from it, so copies made
before and after the deploy cannot be doubled), and links that entry and its copies. A copy with a schedule of its own
links to its own repeat. The old columns stay for now; a later migration drops them. It prints what it made and never
fails on the counts.

Downgrade writes each repeat's schedule and pointer back onto its first entry (the entry with the repeat's id, else the
repeat's oldest entry; a repeat with no entry left is dropped), points the other entries at it, moves a notice's
repeat_id to transaction_id when that entry exists, and drops what upgrade added.

Revision ID: c6e9a2f4d8b1
Revises: b5d8f1a3c7e2
Create Date: 2026-12-13 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c6e9a2f4d8b1'
down_revision: Union[str, None] = 'b5d8f1a3c7e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The data copy, frozen here. Payer and pay-from account: a family bill paid from a member's account has the move
# (paid_by_move_id) the member made (created_by) and an outflow leg on the member's account. As under the old rule, the
# payment only went on while that leg still equalled the bill (an admin's edit of the bill's amount or currency stopped
# it), so a leg that differs gives no payer and no pay-from account: the repeat is paid from the wallet.
_COPY_REPEATS = """
INSERT INTO repeats (id, book_id, added_by_member_id, type, category_id, amount, currency, account_id, description,
    payer_user_id, pay_from_account_id, frequency, day_of_week, day_of_month, month, day_of_year, end_date,
    starts_at, last_created_date, status, stopped_on, created_at, updated_at)
SELECT t.id, t.book_id, t.added_by_member_id, t.type, t.category_id, t.amount, t.currency, t.account_id, t.description,
    CASE WHEN leg.account_id IS NOT NULL THEN mv.created_by END, leg.account_id,
    t.recurrence_frequency, t.recurrence_day_of_week, t.recurrence_day_of_month, t.recurrence_month, t.recurrence_day_of_year, t.recurrence_end_date,
    t.date, COALESCE(t.recurrence_last_created_date, t.date::date),
    CASE WHEN t.recurrence_end_date < CURRENT_DATE THEN 'ended'
         WHEN t.recurrence_enabled THEN 'active' ELSE 'stopped' END,
    CASE WHEN t.recurrence_end_date < CURRENT_DATE THEN t.recurrence_end_date END,
    t.created_at, now()
FROM transactions t
LEFT JOIN money_moves mv ON mv.id = t.paid_by_move_id
LEFT JOIN LATERAL (SELECT l.account_id FROM transactions l
                   WHERE l.move_id = t.paid_by_move_id AND l.type = 'outflow'
                     AND l.amount = t.amount AND l.currency = t.currency ORDER BY l.id LIMIT 1) leg ON true
WHERE t.recurrence_frequency IS NOT NULL
"""
_COPY_BENEFICIARIES = """
INSERT INTO repeat_beneficiaries (repeat_id, member_id)
SELECT b.transaction_id, b.member_id FROM transaction_beneficiaries b JOIN repeats r ON r.id = b.transaction_id
"""
# The first entry links to its own repeat; so does a copy with a schedule of its own (it is a repeat itself). Every
# other entry that has a repeat as its parent links to that repeat.
_LINK_FIRST = "UPDATE transactions SET repeat_id = id WHERE id IN (SELECT id FROM repeats)"
_LINK_COPIES = """
UPDATE transactions SET repeat_id = parent_transaction_id
WHERE recurrence_frequency IS NULL AND parent_transaction_id IN (SELECT id FROM repeats)
"""

# Downgrade: each repeat's first entry (the entry with its id, else its oldest entry), where it has one.
_FIRST_ENTRIES = """
CREATE TEMPORARY TABLE repeat_first_entries ON COMMIT DROP AS
SELECT r.id AS repeat_id,
       COALESCE((SELECT t.id FROM transactions t WHERE t.id = r.id),
                (SELECT t.id FROM transactions t WHERE t.repeat_id = r.id ORDER BY t.date, t.id LIMIT 1)) AS first_id
FROM repeats r
"""
_WRITE_SCHEDULES = """
UPDATE transactions t SET recurrence_enabled = (r.status = 'active'), recurrence_frequency = r.frequency,
    recurrence_day_of_week = r.day_of_week, recurrence_day_of_month = r.day_of_month, recurrence_month = r.month,
    recurrence_day_of_year = r.day_of_year, recurrence_end_date = r.end_date,
    recurrence_last_created_date = r.last_created_date
FROM repeats r JOIN repeat_first_entries f ON f.repeat_id = r.id
WHERE t.id = f.first_id
"""
_RELINK_PARENTS = """
UPDATE transactions t SET parent_transaction_id = f.first_id
FROM repeat_first_entries f
WHERE t.repeat_id = f.repeat_id AND f.first_id IS NOT NULL AND t.id <> f.first_id
"""
_MOVE_NOTICES = """
UPDATE notifications n SET repeat_id = NULL,
    transaction_id = CASE WHEN EXISTS (SELECT 1 FROM transactions t WHERE t.id = n.repeat_id) THEN n.repeat_id END
WHERE n.repeat_id IS NOT NULL
"""

_OLD_ONE_SUBJECT = ('num_nonnulls(goal_id, budget_id, transaction_id, custom_insight_id, family_invite_id, family_id) '
                    '<= 1')
_NEW_ONE_SUBJECT = ('num_nonnulls(goal_id, budget_id, transaction_id, repeat_id, custom_insight_id, family_invite_id, '
                    'family_id) <= 1')


def _print_counts(conn) -> None:
    """Print what was made. Never raises on what it finds."""
    per_status = {status: n for status, n in conn.execute(sa.text("SELECT status, COUNT(*) FROM repeats GROUP BY status"))}
    linked = conn.execute(sa.text("SELECT COUNT(*) FROM transactions WHERE repeat_id IS NOT NULL")).scalar()
    print(f"repeats: {sum(per_status.values())} repeat(s) made "
          f"(active {per_status.get('active', 0)}, stopped {per_status.get('stopped', 0)}, "
          f"ended {per_status.get('ended', 0)}); {linked} entr(ies) linked")


def upgrade() -> None:
    op.create_table(
        'repeats',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('book_id', sa.Text(), nullable=False),
        sa.Column('added_by_member_id', sa.Text(), nullable=True),
        sa.Column('type', sa.Text(), nullable=False),
        sa.Column('category_id', sa.Text(), nullable=False),
        sa.Column('amount', sa.Numeric(18, 2), nullable=False),
        sa.Column('currency', sa.Text(), nullable=False),
        sa.Column('account_id', sa.Text(), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('payer_user_id', sa.Text(), nullable=True),
        sa.Column('pay_from_account_id', sa.Text(), nullable=True),
        sa.Column('frequency', sa.Text(), nullable=False),
        sa.Column('day_of_week', sa.SmallInteger(), nullable=True),
        sa.Column('day_of_month', sa.SmallInteger(), nullable=True),
        sa.Column('month', sa.SmallInteger(), nullable=True),
        sa.Column('day_of_year', sa.SmallInteger(), nullable=True),
        sa.Column('end_date', sa.Date(), nullable=True),
        sa.Column('starts_at', sa.DateTime(), nullable=False),
        sa.Column('last_created_date', sa.Date(), nullable=False),
        sa.Column('status', sa.Text(), server_default='active', nullable=False),
        sa.Column('stopped_on', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("type IN ('inflow','outflow')", name=op.f('ck_repeats_type')),
        sa.CheckConstraint('amount > 0 AND amount < 1e16', name=op.f('ck_repeats_amount_positive_finite')),
        sa.CheckConstraint("currency IN ('usd','mmk','thb')", name=op.f('ck_repeats_currency')),
        sa.CheckConstraint("frequency IN ('daily','weekly','monthly','annually')", name=op.f('ck_repeats_frequency')),
        sa.CheckConstraint("status IN ('active','stopped','ended')", name=op.f('ck_repeats_status')),
        sa.ForeignKeyConstraint(['book_id'], ['books.id'], name=op.f('fk_repeats_book_id_books'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['added_by_member_id'], ['family_members.id'],
                                name=op.f('fk_repeats_added_by_member_id_family_members'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['category_id'], ['categories.id'], name=op.f('fk_repeats_category_id_categories')),
        sa.ForeignKeyConstraint(['account_id'], ['accounts.id'], name=op.f('fk_repeats_account_id_accounts'),
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['payer_user_id'], ['users.id'], name=op.f('fk_repeats_payer_user_id_users'),
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['pay_from_account_id'], ['accounts.id'],
                                name=op.f('fk_repeats_pay_from_account_id_accounts'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_repeats')),
    )
    for column in ('book_id', 'added_by_member_id', 'category_id', 'account_id', 'payer_user_id', 'pay_from_account_id'):
        op.create_index(op.f(f'ix_repeats_{column}'), 'repeats', [column], unique=False)
    op.create_table(
        'repeat_beneficiaries',
        sa.Column('repeat_id', sa.Text(), nullable=False),
        sa.Column('member_id', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['repeat_id'], ['repeats.id'], name=op.f('fk_repeat_beneficiaries_repeat_id_repeats'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['member_id'], ['family_members.id'],
                                name=op.f('fk_repeat_beneficiaries_member_id_family_members'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('repeat_id', 'member_id', name=op.f('pk_repeat_beneficiaries')),
    )
    op.create_index(op.f('ix_repeat_beneficiaries_member_id'), 'repeat_beneficiaries', ['member_id'], unique=False)

    op.add_column('transactions', sa.Column('repeat_id', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_transactions_repeat_id_repeats'), 'transactions', 'repeats', ['repeat_id'], ['id'],
                          ondelete='SET NULL')
    op.create_index(op.f('ix_transactions_repeat_date'), 'transactions', ['repeat_id', 'date'], unique=False)
    op.add_column('notifications', sa.Column('repeat_id', sa.Text(), nullable=True))
    op.create_foreign_key(op.f('fk_notifications_repeat_id_repeats'), 'notifications', 'repeats', ['repeat_id'], ['id'],
                          ondelete='SET NULL')
    op.create_index(op.f('ix_notifications_repeat_id'), 'notifications', ['repeat_id'], unique=False)
    op.drop_constraint(op.f('ck_notifications_one_subject'), 'notifications', type_='check')
    op.create_check_constraint(op.f('ck_notifications_one_subject'), 'notifications', _NEW_ONE_SUBJECT)

    for statement in (_COPY_REPEATS, _COPY_BENEFICIARIES, _LINK_FIRST, _LINK_COPIES):
        op.execute(sa.text(statement))
    _print_counts(op.get_bind())


def downgrade() -> None:
    op.execute(sa.text(_FIRST_ENTRIES))
    op.execute(sa.text(_WRITE_SCHEDULES))
    op.execute(sa.text(_RELINK_PARENTS))
    op.execute(sa.text("DROP TABLE repeat_first_entries"))
    op.drop_constraint(op.f('ck_notifications_one_subject'), 'notifications', type_='check')
    op.execute(sa.text(_MOVE_NOTICES))
    op.drop_index(op.f('ix_notifications_repeat_id'), table_name='notifications')
    op.drop_constraint(op.f('fk_notifications_repeat_id_repeats'), 'notifications', type_='foreignkey')
    op.drop_column('notifications', 'repeat_id')
    op.create_check_constraint(op.f('ck_notifications_one_subject'), 'notifications', _OLD_ONE_SUBJECT)
    op.drop_index(op.f('ix_transactions_repeat_date'), table_name='transactions')
    op.drop_constraint(op.f('fk_transactions_repeat_id_repeats'), 'transactions', type_='foreignkey')
    op.drop_column('transactions', 'repeat_id')
    op.drop_table('repeat_beneficiaries')
    op.drop_table('repeats')
