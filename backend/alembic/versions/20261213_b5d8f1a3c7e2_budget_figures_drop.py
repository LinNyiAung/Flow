"""budget_figures_drop: the budgets' stored figures go

A budget's spent, remaining and percentages, its status and is_active, and each line's spent, percentage and is_exceeded
are worked out from the entries whenever a budget is read, so the columns that held them go, with the two checks on
them. Upgrade first works the figures out in SQL and prints every difference from the stored ones (budget id, field,
stored, computed): old budgets were only as fresh as their last recount, so some differences are expected, and they
never fail the migration. The line check keeps its bounds on allocated_amount.

Downgrade adds the columns back and fills them from the entries; status comes from the dates against CURRENT_DATE
(UTC: good enough for a development database, which is all a downgrade is for).

Revision ID: b5d8f1a3c7e2
Revises: a4e7c2d9b1f6
Create Date: 2026-12-13 15:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b5d8f1a3c7e2'
down_revision: Union[str, None] = 'a4e7c2d9b1f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The figures, as the app works them out (frozen here, not imported): outflows in the budget's currency that are no move
# leg, dated in [start 00:00:00, end 23:59:59.999999]. A line counts the entries of its category or, for a main, of its
# subs; the total counts an entry once if it is on any line.
_LINES = """
SELECT a.budget_id, a.position, a.category_id, a.allocated_amount,
       COALESCE(ROUND(SUM(t.amount), 2), 0) AS spent
FROM budget_allocations a
JOIN budgets b ON b.id = a.budget_id
LEFT JOIN transactions t ON t.book_id = b.book_id AND t.type = 'outflow' AND t.currency = b.currency
     AND t.move_id IS NULL AND t.date >= b.start_date AND t.date < b.end_date + INTERVAL '1 day'
     AND EXISTS (SELECT 1 FROM categories c WHERE c.id = t.category_id AND (c.id = a.category_id OR c.parent_id = a.category_id))
GROUP BY a.budget_id, a.position, a.category_id, a.allocated_amount
"""
_TOTALS = """
SELECT b.id AS budget_id, b.total_budget, COALESCE(ROUND(SUM(t.amount), 2), 0) AS spent
FROM budgets b
LEFT JOIN transactions t ON t.book_id = b.book_id AND t.type = 'outflow' AND t.currency = b.currency
     AND t.move_id IS NULL AND t.date >= b.start_date AND t.date < b.end_date + INTERVAL '1 day'
     AND EXISTS (SELECT 1 FROM budget_allocations a JOIN categories c ON c.id = t.category_id
                 WHERE a.budget_id = b.id AND (c.id = a.category_id OR c.parent_id = a.category_id))
GROUP BY b.id, b.total_budget
"""
# line: percentage and is_exceeded from spent and allocated; total: remaining and percentage
_LINE_FIGURES = f"""
SELECT l.budget_id, l.position, l.spent,
       CASE WHEN l.allocated_amount > 0 THEN ROUND(l.spent / l.allocated_amount * 100, 2) ELSE 0 END AS pct,
       l.spent > l.allocated_amount AS exceeded
FROM ({_LINES}) l
"""
_TOTAL_FIGURES = f"""
SELECT t.budget_id, t.spent, t.total_budget - t.spent AS remaining,
       CASE WHEN t.total_budget > 0 THEN ROUND(t.spent / t.total_budget * 100, 2) ELSE 0 END AS pct
FROM ({_TOTALS}) t
"""


def _print_differences(conn) -> None:
    """Print where the stored figures differ from the worked-out ones. Never raises on a difference."""
    differences = []
    for r in conn.execute(sa.text(
            f"SELECT b.id, b.total_spent, f.spent, b.remaining_budget, f.remaining, b.percentage_used, f.pct "
            f"FROM budgets b JOIN ({_TOTAL_FIGURES}) f ON f.budget_id = b.id")):
        for field, stored, computed in (("total_spent", r[1], r[2]), ("remaining_budget", r[3], r[4]),
                                        ("percentage_used", r[5], r[6])):
            if stored != computed:
                differences.append((r[0], field, stored, computed))
    for r in conn.execute(sa.text(
            f"SELECT a.budget_id, a.position, a.spent_amount, f.spent, a.percentage_used, f.pct "
            f"FROM budget_allocations a JOIN ({_LINE_FIGURES}) f ON f.budget_id = a.budget_id AND f.position = a.position")):
        for field, stored, computed in ((f"line {r[1]} spent_amount", r[2], r[3]), (f"line {r[1]} percentage_used", r[4], r[5])):
            if stored != computed:
                differences.append((r[0], field, stored, computed))
    print(f"budget_figures_drop: {len(differences)} stored figure(s) differ from the worked-out ones")
    for budget_id, field, stored, computed in differences:
        print(f"  budget {budget_id}: {field}: stored {stored}, computed {computed}")


def upgrade() -> None:
    _print_differences(op.get_bind())
    op.drop_constraint(op.f('ck_budgets_status'), 'budgets', type_='check')
    op.drop_constraint(op.f('ck_budgets_totals_finite'), 'budgets', type_='check')
    op.drop_constraint(op.f('ck_budget_allocations_amounts_finite'), 'budget_allocations', type_='check')
    for column in ('total_spent', 'remaining_budget', 'percentage_used', 'status', 'is_active'):
        op.drop_column('budgets', column)
    for column in ('spent_amount', 'percentage_used', 'is_exceeded'):
        op.drop_column('budget_allocations', column)
    op.create_check_constraint(op.f('ck_budget_allocations_amounts_finite'), 'budget_allocations',
                               'allocated_amount >= 0 AND allocated_amount < 1e16')


def downgrade() -> None:
    op.drop_constraint(op.f('ck_budget_allocations_amounts_finite'), 'budget_allocations', type_='check')
    money = sa.Numeric(18, 2)
    op.add_column('budget_allocations', sa.Column('spent_amount', money, server_default='0', nullable=False))
    op.add_column('budget_allocations', sa.Column('percentage_used', sa.Numeric(9, 2), server_default='0', nullable=False))
    op.add_column('budget_allocations', sa.Column('is_exceeded', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('budgets', sa.Column('total_spent', money, server_default='0', nullable=False))
    op.add_column('budgets', sa.Column('remaining_budget', money, server_default='0', nullable=False))
    op.add_column('budgets', sa.Column('percentage_used', sa.Numeric(9, 2), server_default='0', nullable=False))
    op.add_column('budgets', sa.Column('status', sa.Text(), nullable=True))
    op.add_column('budgets', sa.Column('is_active', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.execute(sa.text(
        f"UPDATE budget_allocations a SET spent_amount = f.spent, percentage_used = f.pct, is_exceeded = f.exceeded "
        f"FROM ({_LINE_FIGURES}) f WHERE f.budget_id = a.budget_id AND f.position = a.position"))
    op.execute(sa.text(
        f"UPDATE budgets b SET total_spent = f.spent, remaining_budget = f.remaining, percentage_used = f.pct "
        f"FROM ({_TOTAL_FIGURES}) f WHERE f.budget_id = b.id"))
    op.execute(sa.text(
        "UPDATE budgets b SET is_active = (CURRENT_DATE BETWEEN b.start_date AND b.end_date), status = CASE "
        "WHEN CURRENT_DATE < b.start_date THEN 'upcoming' WHEN CURRENT_DATE > b.end_date THEN 'completed' "
        "WHEN ROUND(b.total_spent, 2) > ROUND(b.total_budget, 2) "
        "OR EXISTS (SELECT 1 FROM budget_allocations a WHERE a.budget_id = b.id AND a.is_exceeded) THEN 'exceeded' "
        "ELSE 'active' END"))
    op.alter_column('budgets', 'status', nullable=False)
    op.create_check_constraint(op.f('ck_budgets_status'), 'budgets',
                               "status IN ('upcoming','active','completed','exceeded')")
    op.create_check_constraint(op.f('ck_budgets_totals_finite'), 'budgets',
                               'total_spent < 1e16 AND remaining_budget > -1e16 AND remaining_budget < 1e16 '
                               'AND percentage_used < 1e7')
    op.create_check_constraint(op.f('ck_budget_allocations_amounts_finite'), 'budget_allocations',
                               'allocated_amount >= 0 AND allocated_amount < 1e16 AND spent_amount < 1e16 '
                               'AND percentage_used < 1e7')
