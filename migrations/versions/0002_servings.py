"""switch to serving-based macros and ingredient quantities

Renames `food.*_per_100g` to `food.*_per_serving`, sets `serving_grams = 100`
for any existing food row (so the old per-100g values now represent one serving),
and converts `recipe_ingredient.grams` to `recipe_ingredient.servings` by
dividing by 100 (matching the new "1 serving = 100g" convention for legacy rows).

Revision ID: 0002
Revises: 0001
Create Date: 2026-05-19

"""
from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Rename food.<macro>_per_100g -> <macro>_per_serving (values unchanged).
    with op.batch_alter_table("food") as batch:
        batch.alter_column("kcal_per_100g", new_column_name="kcal_per_serving")
        batch.alter_column("fat_per_100g", new_column_name="fat_per_serving")
        batch.alter_column("carbs_per_100g", new_column_name="carbs_per_serving")
        batch.alter_column("protein_per_100g", new_column_name="protein_per_serving")
        batch.alter_column("sugar_per_100g", new_column_name="sugar_per_serving")

    # 2. Existing rows had per-100g values; declare one serving = 100 g so the
    #    numeric macros remain correct under the new semantics.
    op.execute("UPDATE food SET serving_grams = 100 WHERE serving_grams IS NULL")

    # 3. recipe_ingredient.grams -> servings. Add the new column, fill it from
    #    grams/100, then drop grams.
    with op.batch_alter_table("recipe_ingredient") as batch:
        batch.add_column(sa.Column("servings", sa.Float(), nullable=True))
    op.execute("UPDATE recipe_ingredient SET servings = grams / 100.0")
    with op.batch_alter_table("recipe_ingredient") as batch:
        batch.alter_column("servings", nullable=False)
        batch.drop_column("grams")


def downgrade() -> None:
    with op.batch_alter_table("recipe_ingredient") as batch:
        batch.add_column(sa.Column("grams", sa.Float(), nullable=True))
    op.execute("UPDATE recipe_ingredient SET grams = servings * 100.0")
    with op.batch_alter_table("recipe_ingredient") as batch:
        batch.alter_column("grams", nullable=False)
        batch.drop_column("servings")

    with op.batch_alter_table("food") as batch:
        batch.alter_column("kcal_per_serving", new_column_name="kcal_per_100g")
        batch.alter_column("fat_per_serving", new_column_name="fat_per_100g")
        batch.alter_column("carbs_per_serving", new_column_name="carbs_per_100g")
        batch.alter_column("protein_per_serving", new_column_name="protein_per_100g")
        batch.alter_column("sugar_per_serving", new_column_name="sugar_per_100g")
