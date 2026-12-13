"""Recipe ingredients left out of a logged serving

Adds log_entry_omission: one row per recipe ingredient that a recipe log
entry did not include.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-13

"""
from alembic import op
import sqlalchemy as sa


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "log_entry_omission",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("log_entry_id", sa.Integer(), sa.ForeignKey("log_entry.id"), nullable=False),
        sa.Column(
            "recipe_ingredient_id",
            sa.Integer(),
            sa.ForeignKey("recipe_ingredient.id"),
            nullable=False,
        ),
        sa.UniqueConstraint("log_entry_id", "recipe_ingredient_id", name="uq_log_entry_omission"),
    )
    op.create_index("ix_log_entry_omission_log_entry_id", "log_entry_omission", ["log_entry_id"])
    op.create_index(
        "ix_log_entry_omission_recipe_ingredient_id", "log_entry_omission", ["recipe_ingredient_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_log_entry_omission_recipe_ingredient_id", table_name="log_entry_omission")
    op.drop_index("ix_log_entry_omission_log_entry_id", table_name="log_entry_omission")
    op.drop_table("log_entry_omission")
