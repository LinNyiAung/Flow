"""auth_codes: in-flight sign-in secrets move off users and admins (docs/superpowers/specs/2026-12-17-auth-codes-and-bill-race-design.md)

Verification links. Adds email_verifications (one row per person with a link out: the sha256 of the token, the
expiry, when it was made), copies the links of people who are not yet verified (a link with no expiry gets 48 hours;
a verified person's leftover token was never in flight), then drops users.verification_token and
users.verification_token_expires_at.

Password resets. Adds password_resets (one row per person OR per admin with a reset in flight or a lockout running:
the code's HMAC and expiry, the attempt count and window, the lockout, and for a person the sha256 of the reset
token), copies every row whose seven (people) or five (admins) password_reset_* fields are not all empty, then drops
those 7 + 5 columns. An OTP or token without its expiry never worked (both routes need the expiry), so it is dropped;
the attempt window and the lockout are kept even without a code.

Upgrade prints how many links and reset rows moved.
Downgrade re-adds the columns and copies the reset state back; it drops the verification links: a token cannot be
un-hashed, so people ask for a new one.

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

_TS = sa.DateTime(timezone=True)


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

    op.create_table(
        'password_resets',
        sa.Column('id', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Text(), nullable=True),
        sa.Column('admin_id', sa.Text(), nullable=True),
        sa.Column('otp_hash', sa.Text(), nullable=True),
        sa.Column('otp_expires_at', _TS, nullable=True),
        sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
        sa.Column('attempts_since', _TS, nullable=True),
        sa.Column('locked_until', _TS, nullable=True),
        sa.Column('token_hash', sa.Text(), nullable=True),
        sa.Column('token_expires_at', _TS, nullable=True),
        sa.CheckConstraint("(user_id IS NULL) <> (admin_id IS NULL)", name=op.f('ck_password_resets_one_owner')),
        sa.CheckConstraint("(otp_hash IS NULL) = (otp_expires_at IS NULL)", name=op.f('ck_password_resets_otp_pair')),
        sa.CheckConstraint("(token_hash IS NULL) = (token_expires_at IS NULL)",
                           name=op.f('ck_password_resets_token_pair')),
        sa.CheckConstraint("admin_id IS NULL OR token_hash IS NULL", name=op.f('ck_password_resets_admin_no_token')),
        sa.CheckConstraint("attempts >= 0", name=op.f('ck_password_resets_attempts_nonnegative')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_password_resets_user_id_users'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['admin_id'], ['admins.id'], name=op.f('fk_password_resets_admin_id_admins'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_password_resets')),
        sa.UniqueConstraint('user_id', name=op.f('uq_password_resets_user_id')),
        sa.UniqueConstraint('admin_id', name=op.f('uq_password_resets_admin_id')),
    )
    reset_users = conn.execute(sa.text("""
        INSERT INTO password_resets (id, user_id, otp_hash, otp_expires_at, attempts, attempts_since, locked_until,
                                     token_hash, token_expires_at)
        SELECT gen_random_uuid()::text, id,
               CASE WHEN password_reset_otp_expiry IS NOT NULL THEN password_reset_otp END,
               CASE WHEN password_reset_otp IS NOT NULL THEN password_reset_otp_expiry END,
               GREATEST(COALESCE(password_reset_attempts, 0), 0), password_reset_attempts_since,
               password_reset_locked_until,
               CASE WHEN password_reset_token_expiry IS NOT NULL THEN password_reset_token END,
               CASE WHEN password_reset_token IS NOT NULL THEN password_reset_token_expiry END
        FROM users
        WHERE password_reset_otp IS NOT NULL OR password_reset_otp_expiry IS NOT NULL
           OR password_reset_attempts IS NOT NULL OR password_reset_attempts_since IS NOT NULL
           OR password_reset_locked_until IS NOT NULL
           OR password_reset_token IS NOT NULL OR password_reset_token_expiry IS NOT NULL
    """)).rowcount
    reset_admins = conn.execute(sa.text("""
        INSERT INTO password_resets (id, admin_id, otp_hash, otp_expires_at, attempts, attempts_since, locked_until)
        SELECT gen_random_uuid()::text, id,
               CASE WHEN password_reset_otp_expiry IS NOT NULL THEN password_reset_otp END,
               CASE WHEN password_reset_otp IS NOT NULL THEN password_reset_otp_expiry END,
               GREATEST(COALESCE(password_reset_attempts, 0), 0), password_reset_attempts_since,
               password_reset_locked_until
        FROM admins
        WHERE password_reset_otp IS NOT NULL OR password_reset_otp_expiry IS NOT NULL
           OR password_reset_attempts IS NOT NULL OR password_reset_attempts_since IS NOT NULL
           OR password_reset_locked_until IS NOT NULL
    """)).rowcount
    for col in ('password_reset_otp', 'password_reset_otp_expiry', 'password_reset_attempts',
                'password_reset_attempts_since', 'password_reset_locked_until', 'password_reset_token',
                'password_reset_token_expiry'):
        op.drop_column('users', col)
    for col in ('password_reset_otp', 'password_reset_otp_expiry', 'password_reset_attempts',
                'password_reset_attempts_since', 'password_reset_locked_until'):
        op.drop_column('admins', col)
    print(f"auth_codes: {moved} verification links moved, {reset_users} people's and {reset_admins} admins' "
          f"reset rows moved")


def downgrade() -> None:
    for col, typ in (('password_reset_otp', sa.Text()), ('password_reset_otp_expiry', _TS),
                     ('password_reset_attempts', sa.Integer()), ('password_reset_attempts_since', _TS),
                     ('password_reset_locked_until', _TS), ('password_reset_token', sa.Text()),
                     ('password_reset_token_expiry', _TS)):
        op.add_column('users', sa.Column(col, typ, nullable=True))
    for col, typ in (('password_reset_otp', sa.Text()), ('password_reset_otp_expiry', _TS),
                     ('password_reset_attempts', sa.Integer()), ('password_reset_attempts_since', _TS),
                     ('password_reset_locked_until', _TS)):
        op.add_column('admins', sa.Column(col, typ, nullable=True))
    conn = op.get_bind()
    conn.execute(sa.text("""
        UPDATE users u SET password_reset_otp = r.otp_hash, password_reset_otp_expiry = r.otp_expires_at,
               password_reset_attempts = r.attempts, password_reset_attempts_since = r.attempts_since,
               password_reset_locked_until = r.locked_until, password_reset_token = r.token_hash,
               password_reset_token_expiry = r.token_expires_at
        FROM password_resets r WHERE r.user_id = u.id
    """))
    conn.execute(sa.text("""
        UPDATE admins a SET password_reset_otp = r.otp_hash, password_reset_otp_expiry = r.otp_expires_at,
               password_reset_attempts = r.attempts, password_reset_attempts_since = r.attempts_since,
               password_reset_locked_until = r.locked_until
        FROM password_resets r WHERE r.admin_id = a.id
    """))
    op.drop_table('password_resets')

    op.add_column('users', sa.Column('verification_token', sa.Text(), nullable=True))
    op.add_column('users', sa.Column('verification_token_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.drop_table('email_verifications')
