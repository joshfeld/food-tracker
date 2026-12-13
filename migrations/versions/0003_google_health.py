"""Google Health sync state

Adds the connected-account table, a queue of remote deletes to retry, and
per-entry sync columns on log_entry.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-13

"""
from alembic import op
import sqlalchemy as sa


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "google_auth",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("refresh_token", sa.String(), nullable=False),
        sa.Column("access_token", sa.String(), nullable=True),
        sa.Column("access_expires_at", sa.DateTime(), nullable=True),
        sa.Column("connected_at", sa.DateTime(), nullable=False),
        sa.Column("needs_reconnect", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "google_pending_delete",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=300), nullable=False, unique=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    with op.batch_alter_table("log_entry") as batch:
        batch.add_column(sa.Column("google_name", sa.String(length=300), nullable=True))
        batch.add_column(sa.Column("google_sync", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("google_error", sa.String(length=500), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("log_entry") as batch:
        batch.drop_column("google_error")
        batch.drop_column("google_sync")
        batch.drop_column("google_name")
    op.drop_table("google_pending_delete")
    op.drop_table("google_auth")
