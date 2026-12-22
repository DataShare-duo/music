"""Independent credentials and sessions for the native mobile apps."""

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import mysql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

MYSQL = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_bin"}


def upgrade():
    key_type = sa.String(64)
    options = {}
    if context.get_context().dialect.name == "mysql" and not context.is_offline_mode():
        charset, collation = (
            op.get_bind()
            .execute(
                sa.text(
                    "SELECT CHARACTER_SET_NAME, COLLATION_NAME FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='users' AND COLUMN_NAME='user_key'"
                )
            )
            .one()
        )
        key_type = mysql.VARCHAR(64, charset=charset, collation=collation)
        options = MYSQL
    op.create_table(
        "mobile_accounts",
        sa.Column(
            "user_key",
            key_type,
            sa.ForeignKey("users.user_key", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(161), nullable=False),
        sa.Column("recovery_hash", sa.String(64), nullable=False),
        **options,
    )
    op.create_table(
        "mobile_sessions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "user_key",
            key_type,
            sa.ForeignKey("mobile_accounts.user_key", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("access_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("refresh_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("access_until", sa.BigInteger(), nullable=False),
        sa.Column("refresh_until", sa.BigInteger(), nullable=False),
        **options,
    )
    op.create_index("ix_mobile_sessions_user_key", "mobile_sessions", ["user_key"])
    op.create_table(
        "mobile_registrations",
        sa.Column("email", sa.String(254), primary_key=True),
        sa.Column("registration_id", sa.String(32), nullable=False),
        sa.Column("password_hash", sa.String(161), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
        sa.Column("sent_at", sa.BigInteger(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        **options,
    )
    op.create_index("ix_mobile_registrations_expires_at", "mobile_registrations", ["expires_at"])


def downgrade():
    op.drop_table("mobile_registrations")
    op.drop_table("mobile_sessions")
    op.drop_table("mobile_accounts")
