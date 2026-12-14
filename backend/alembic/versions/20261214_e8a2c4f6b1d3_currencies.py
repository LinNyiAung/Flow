"""currencies: one table for the list; the currency columns reference it

Creates `currencies` with the three seed rows (usd, mmk, thb), drops the six `ck_*_currency` checks and adds a foreign
key to `currencies.code` on those six columns and on `notifications.currency`. Rows are never deleted from the table,
so the keys use the default (no action) on delete.

Downgrade drops the seven keys, puts the six checks back and drops the table. A row whose currency is outside
usd, mmk and thb (a currency added later) makes the checks fail: remove such rows first.

Revision ID: e8a2c4f6b1d3
Revises: d7f1b3a5e9c2
Create Date: 2026-12-14 09:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'e8a2c4f6b1d3'
down_revision: Union[str, None] = 'd7f1b3a5e9c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (table, column) of the six columns that had a check; notifications.currency had none.
_CHECKED = (('users', 'default_currency'), ('transactions', 'currency'), ('accounts', 'currency'),
            ('repeats', 'currency'), ('goals', 'currency'), ('budgets', 'currency'))
_LINKED = _CHECKED + (('notifications', 'currency'),)

# The seed rows, frozen here (never imported from the app).
_SEED = """
INSERT INTO currencies (code, symbol, name, name_my, decimals, position, active, aliases) VALUES
  ('mmk', 'K', 'Myanmar Kyat', 'မြန်မာကျပ်', 0, 1, true, ARRAY['k','ks','kyat','kyats','ကျပ်']),
  ('usd', '$', 'US Dollar', 'အမေရိကန်ဒေါ်လာ', 2, 2, true, ARRAY['$','us$','dollar','dollars']),
  ('thb', '฿', 'Thai Baht', 'ထိုင်းဘတ်', 2, 3, true, ARRAY['฿','baht','บาท'])
ON CONFLICT (code) DO NOTHING
"""


def upgrade() -> None:
    op.create_table(
        'currencies',
        sa.Column('code', sa.Text(), nullable=False),
        sa.Column('symbol', sa.Text(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('name_my', sa.Text(), nullable=True),
        sa.Column('decimals', sa.SmallInteger(), nullable=False),
        sa.Column('position', sa.SmallInteger(), nullable=False),
        sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('aliases', postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
        sa.CheckConstraint('decimals BETWEEN 0 AND 4', name=op.f('ck_currencies_decimals')),
        sa.PrimaryKeyConstraint('code', name=op.f('pk_currencies')),
    )
    op.execute(sa.text(_SEED))
    for table, column in _CHECKED:
        name = 'default_currency' if column == 'default_currency' else 'currency'
        op.drop_constraint(op.f(f'ck_{table}_{name}'), table, type_='check')
    # notifications.currency had no check: normalise what the new key would refuse (never fails, prints the counts).
    conn = op.get_bind()
    lowered = conn.execute(sa.text(
        "UPDATE notifications SET currency = lower(currency) WHERE currency <> lower(currency)")).rowcount
    cleared = conn.execute(sa.text(
        "UPDATE notifications SET currency = NULL WHERE currency IS NOT NULL "
        "AND currency NOT IN (SELECT code FROM currencies)")).rowcount
    print(f"currencies: notifications.currency lower-cased on {lowered} row(s), cleared on {cleared} row(s)")
    for table, column in _LINKED:
        op.create_foreign_key(op.f(f'fk_{table}_{column}_currencies'), table, 'currencies', [column], ['code'])


def downgrade() -> None:
    for table, column in _LINKED:
        op.drop_constraint(op.f(f'fk_{table}_{column}_currencies'), table, type_='foreignkey')
    for table, column in _CHECKED:
        name = 'default_currency' if column == 'default_currency' else 'currency'
        op.create_check_constraint(op.f(f'ck_{table}_{name}'), table, f"{column} IN ('usd','mmk','thb')")
    op.drop_table('currencies')
