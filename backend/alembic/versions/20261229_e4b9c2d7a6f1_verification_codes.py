"""email_verifications: a 6-digit code

New people confirm their email with a code instead of a link. The code is kept like a password-reset code: an HMAC, its
end, the wrong tries and the lockout they lead to.

Upgrade: adds code_hash, code_expires_at, attempts, attempts_since and locked_until, and lets token_hash and expires_at
(the link) be NULL. A link that is out stays as it is and works until its end.
Downgrade: deletes the rows without a link (their code and lockout go: the person asks for a new link), then drops the
columns.

Revision ID: e4b9c2d7a6f1
Revises: d1f7b3e9a5c4
Create Date: 2026-12-29 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'e4b9c2d7a6f1'
down_revision: Union[str, None] = 'd1f7b3e9a5c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('email_verifications', sa.Column('code_hash', sa.Text(), nullable=True))
    op.add_column('email_verifications', sa.Column('code_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('email_verifications', sa.Column('attempts', sa.Integer(), server_default='0', nullable=False))
    op.add_column('email_verifications', sa.Column('attempts_since', sa.DateTime(timezone=True), nullable=True))
    op.add_column('email_verifications', sa.Column('locked_until', sa.DateTime(timezone=True), nullable=True))
    op.alter_column('email_verifications', 'token_hash', existing_type=sa.Text(), nullable=True)
    op.alter_column('email_verifications', 'expires_at', existing_type=sa.DateTime(timezone=True), nullable=True)
    op.create_check_constraint(op.f('ck_email_verifications_link'), 'email_verifications',
                               '(token_hash IS NULL) = (expires_at IS NULL)')
    op.create_check_constraint(op.f('ck_email_verifications_code'), 'email_verifications',
                               '(code_hash IS NULL) = (code_expires_at IS NULL)')


def downgrade() -> None:
    op.drop_constraint(op.f('ck_email_verifications_code'), 'email_verifications', type_='check')
    op.drop_constraint(op.f('ck_email_verifications_link'), 'email_verifications', type_='check')
    op.execute('DELETE FROM email_verifications WHERE token_hash IS NULL')
    op.alter_column('email_verifications', 'expires_at', existing_type=sa.DateTime(timezone=True), nullable=False)
    op.alter_column('email_verifications', 'token_hash', existing_type=sa.Text(), nullable=False)
    for column in ('locked_until', 'attempts_since', 'attempts', 'code_expires_at', 'code_hash'):
        op.drop_column('email_verifications', column)
