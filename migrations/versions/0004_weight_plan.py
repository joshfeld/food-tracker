"""Weight-loss plan

Adds weigh-ins, the weight plan, and a `source` column on daily_target so
targets written by the plan can be told apart from ones set by hand.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-13

"""
from alembic import op
import sqlalchemy as sa


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "weight_entry",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("weight_kg", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_weight_entry_date", "weight_entry", ["date"], unique=True)
    op.create_table(
        "weight_plan",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sex", sa.String(length=8), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=False),
        sa.Column("height_cm", sa.Float(), nullable=False),
        sa.Column("activity_level", sa.String(length=16), nullable=False),
        sa.Column("unit", sa.String(length=4), nullable=False, server_default="lb"),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("start_weight_kg", sa.Float(), nullable=False),
        sa.Column("goal_weight_kg", sa.Float(), nullable=False),
        sa.Column("goal_date", sa.Date(), nullable=False),
        sa.Column("protein_g_per_kg", sa.Float(), nullable=False, server_default="1.6"),
        sa.Column("fat_pct", sa.Float(), nullable=False, server_default="30"),
        sa.Column("sugar_pct", sa.Float(), nullable=False, server_default="10"),
        sa.Column("diet_breaks", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("diet_break_every_weeks", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    with op.batch_alter_table("daily_target") as batch:
        batch.add_column(
            sa.Column("source", sa.String(length=16), nullable=False, server_default="manual")
        )


def downgrade() -> None:
    with op.batch_alter_table("daily_target") as batch:
        batch.drop_column("source")
    op.drop_table("weight_plan")
    op.drop_index("ix_weight_entry_date", table_name="weight_entry")
    op.drop_table("weight_entry")
