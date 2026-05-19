"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-05-19

"""
from alembic import op
import sqlalchemy as sa
import sqlmodel  # noqa: F401


revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "food",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("brand", sa.String(length=200), nullable=True),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="custom"),
        sa.Column("fdc_id", sa.Integer(), nullable=True),
        sa.Column("kcal_per_100g", sa.Float(), nullable=False, server_default="0"),
        sa.Column("fat_per_100g", sa.Float(), nullable=False, server_default="0"),
        sa.Column("carbs_per_100g", sa.Float(), nullable=False, server_default="0"),
        sa.Column("protein_per_100g", sa.Float(), nullable=False, server_default="0"),
        sa.Column("sugar_per_100g", sa.Float(), nullable=False, server_default="0"),
        sa.Column("serving_grams", sa.Float(), nullable=True),
        sa.Column("serving_label", sa.String(length=80), nullable=True),
        sa.Column("is_favorite", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("fdc_id", name="uq_food_fdc_id"),
    )
    op.create_index("ix_food_name", "food", ["name"])
    op.create_index("ix_food_fdc_id", "food", ["fdc_id"])
    op.create_index("ix_food_is_favorite", "food", ["is_favorite"])

    op.create_table(
        "recipe",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("servings", sa.Float(), nullable=False, server_default="1"),
        sa.Column("notes", sa.String(length=2000), nullable=True),
        sa.Column("is_favorite", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_recipe_name", "recipe", ["name"])
    op.create_index("ix_recipe_is_favorite", "recipe", ["is_favorite"])

    op.create_table(
        "recipe_ingredient",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("recipe_id", sa.Integer(), sa.ForeignKey("recipe.id"), nullable=False),
        sa.Column("food_id", sa.Integer(), sa.ForeignKey("food.id"), nullable=False),
        sa.Column("grams", sa.Float(), nullable=False),
    )
    op.create_index("ix_recipe_ingredient_recipe_id", "recipe_ingredient", ["recipe_id"])
    op.create_index("ix_recipe_ingredient_food_id", "recipe_ingredient", ["food_id"])

    op.create_table(
        "log_entry",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("meal_type", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("food_id", sa.Integer(), sa.ForeignKey("food.id"), nullable=True),
        sa.Column("recipe_id", sa.Integer(), sa.ForeignKey("recipe.id"), nullable=True),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "(kind = 'food' AND food_id IS NOT NULL AND recipe_id IS NULL) OR "
            "(kind = 'recipe' AND recipe_id IS NOT NULL AND food_id IS NULL)",
            name="ck_log_entry_kind_fk",
        ),
    )
    op.create_index("ix_log_entry_date", "log_entry", ["date"])

    op.create_table(
        "daily_target",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("kcal", sa.Float(), nullable=False),
        sa.Column("fat_g", sa.Float(), nullable=False),
        sa.Column("carbs_g", sa.Float(), nullable=False),
        sa.Column("protein_g", sa.Float(), nullable=False),
        sa.Column("sugar_g", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("effective_from", name="uq_target_effective_from"),
    )
    op.create_index("ix_daily_target_effective_from", "daily_target", ["effective_from"])


def downgrade() -> None:
    op.drop_table("daily_target")
    op.drop_table("log_entry")
    op.drop_table("recipe_ingredient")
    op.drop_table("recipe")
    op.drop_table("food")
