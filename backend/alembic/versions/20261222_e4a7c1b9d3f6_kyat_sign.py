"""currencies: the kyat sign is "Ks"

Changes the seeded sign of `mmk` from "K" to "Ks". A sign that was changed by hand in the admin panel is left alone.
Downgrade turns "Ks" back into "K". No amount is touched.

Revision ID: e4a7c1b9d3f6
Revises: c8d2e5f1a7b3
Create Date: 2026-12-22 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = 'e4a7c1b9d3f6'
down_revision: Union[str, None] = 'c8d2e5f1a7b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE currencies SET symbol = 'Ks' WHERE code = 'mmk' AND symbol = 'K'")


def downgrade() -> None:
    op.execute("UPDATE currencies SET symbol = 'K' WHERE code = 'mmk' AND symbol = 'Ks'")
