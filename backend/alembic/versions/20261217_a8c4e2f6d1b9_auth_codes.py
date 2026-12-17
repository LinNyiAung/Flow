"""auth_codes: in-flight sign-in secrets move off users (docs/superpowers/specs/2026-12-17-auth-codes-and-bill-race-design.md)

This part: verification links. Adds email_verifications (one row per person with a link out: the sha256 of the token, the
expiry, when it was made), copies the links of people who are not yet verified (a link with no expiry gets 48 hours; a
verified person's leftover token was never in flight), then drops users.verification_token and
users.verification_token_expires_at. Upgrade prints how many links moved.
Downgrade re-adds the two columns empty and drops the table: a token cannot be un-hashed, so the links are lost and
people ask for a new one.

Revision ID: a8c4e2f6d1b9
Revises: d4f8b2a6c9e1
Create Date: 2026-12-17 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a8c4e2f6d1b9'
down_revision: Union[str, None] = 'd4f8b2a6c9e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'email_verifications',
        sa.Column('user_id', sa.Text(), nullable=False),
        sa.Column('token_hash', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_email_verifications_user_id_users'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id', name=op.f('pk_email_verifications')),
    )
    conn = op.get_bind()
    moved = conn.execute(sa.text("""
        INSERT INTO email_verifications (user_id, token_hash, expires_at, created_at)
        SELECT id, encode(sha256(convert_to(verification_token, 'UTF8')), 'hex'),
               COALESCE(verification_token_expires_at, now() + interval '48 hours'), now()
        FROM users
        WHERE verification_token IS NOT NULL AND verification_token <> '' AND NOT is_verified
    """)).rowcount
    op.drop_column('users', 'verification_token')
    op.drop_column('users', 'verification_token_expires_at')
    print(f"auth_codes: {moved} verification links moved")


def downgrade() -> None:
    op.add_column('users', sa.Column('verification_token', sa.Text(), nullable=True))
    op.add_column('users', sa.Column('verification_token_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.drop_table('email_verifications')
