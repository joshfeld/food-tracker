import datetime as _dt
from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional

from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class FoodSource(str, Enum):
    custom = "custom"
    usda = "usda"


class MealType(str, Enum):
    breakfast = "breakfast"
    lunch = "lunch"
    dinner = "dinner"
    snack = "snack"


class GoogleSync(str, Enum):
    pending = "pending"
    synced = "synced"
    failed = "failed"


class LogKind(str, Enum):
    food = "food"
    recipe = "recipe"


class Food(SQLModel, table=True):
    __tablename__ = "food"
    __table_args__ = (UniqueConstraint("fdc_id", name="uq_food_fdc_id"),)

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, max_length=200)
    brand: str | None = Field(default=None, max_length=200)
    source: FoodSource = Field(default=FoodSource.custom)
    fdc_id: int | None = Field(default=None, index=True)

    # macros stored per one serving
    kcal_per_serving: float = 0.0
    fat_per_serving: float = 0.0
    carbs_per_serving: float = 0.0
    protein_per_serving: float = 0.0
    sugar_per_serving: float = 0.0

    # optional metadata describing what 1 serving is
    serving_grams: float | None = None
    serving_label: str | None = Field(default=None, max_length=80)

    is_favorite: bool = Field(default=False, index=True)
    created_at: datetime = Field(default_factory=_utcnow)


class Recipe(SQLModel, table=True):
    __tablename__ = "recipe"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, max_length=200)
    servings: float = Field(default=1.0)
    notes: str | None = Field(default=None, max_length=2000)
    is_favorite: bool = Field(default=False, index=True)
    created_at: datetime = Field(default_factory=_utcnow)

    ingredients: List["RecipeIngredient"] = Relationship(
        back_populates="recipe",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class RecipeIngredient(SQLModel, table=True):
    __tablename__ = "recipe_ingredient"

    id: int | None = Field(default=None, primary_key=True)
    recipe_id: int = Field(foreign_key="recipe.id", index=True)
    food_id: int = Field(foreign_key="food.id", index=True)
    servings: float  # how many servings of the food are in this recipe

    recipe: Recipe | None = Relationship(back_populates="ingredients")
    food: Food | None = Relationship()
    # Log entries that left this ingredient out; removed along with it
    # (SQLite doesn't enforce FKs here, and its ids can be reused).
    omissions: List["LogEntryOmission"] = Relationship(
        back_populates="ingredient",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class LogEntry(SQLModel, table=True):
    __tablename__ = "log_entry"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'food' AND food_id IS NOT NULL AND recipe_id IS NULL) OR "
            "(kind = 'recipe' AND recipe_id IS NOT NULL AND food_id IS NULL)",
            name="ck_log_entry_kind_fk",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    date: _dt.date = Field(index=True)
    meal_type: MealType
    kind: LogKind
    food_id: int | None = Field(default=None, foreign_key="food.id")
    recipe_id: int | None = Field(default=None, foreign_key="recipe.id")
    quantity: float  # always in servings (of the food or recipe)
    created_at: datetime = Field(default_factory=_utcnow)

    # Google Health mirror state. google_name is the remote data point's
    # resource name; google_sync is None (never synced), or a GoogleSync value.
    google_name: str | None = Field(default=None, max_length=300)
    google_sync: str | None = Field(default=None, max_length=16)
    google_error: str | None = Field(default=None, max_length=500)

    food: Food | None = Relationship()
    recipe: Recipe | None = Relationship()
    # Recipe ingredients left out of this serving (recipe entries only)
    omissions: List["LogEntryOmission"] = Relationship(
        back_populates="log_entry",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class LogEntryOmission(SQLModel, table=True):
    """One recipe ingredient that was left out of a logged recipe serving."""

    __tablename__ = "log_entry_omission"
    __table_args__ = (
        UniqueConstraint("log_entry_id", "recipe_ingredient_id", name="uq_log_entry_omission"),
    )

    id: int | None = Field(default=None, primary_key=True)
    log_entry_id: int = Field(foreign_key="log_entry.id", index=True)
    recipe_ingredient_id: int = Field(foreign_key="recipe_ingredient.id", index=True)

    log_entry: LogEntry | None = Relationship(back_populates="omissions")
    ingredient: RecipeIngredient | None = Relationship(back_populates="omissions")


class DailyTarget(SQLModel, table=True):
    __tablename__ = "daily_target"
    __table_args__ = (UniqueConstraint("effective_from", name="uq_target_effective_from"),)

    id: int | None = Field(default=None, primary_key=True)
    effective_from: _dt.date = Field(index=True)
    kcal: float
    fat_g: float
    carbs_g: float
    protein_g: float
    sugar_g: float
    # Who wrote this row: TargetSource.manual (the form) or the weight plan.
    source: str = Field(default="manual", max_length=16)
    created_at: datetime = Field(default_factory=_utcnow)


class TargetSource(str, Enum):
    manual = "manual"
    plan = "plan"
    plan_break = "plan_break"  # a diet-break week at maintenance calories


class WeightEntry(SQLModel, table=True):
    """One weigh-in per day, always stored in kilograms."""

    __tablename__ = "weight_entry"

    id: int | None = Field(default=None, primary_key=True)
    date: _dt.date = Field(index=True, unique=True)
    weight_kg: float
    created_at: datetime = Field(default_factory=_utcnow)


class WeightPlan(SQLModel, table=True):
    """The weight-loss plan (at most one row). Weights and height are metric;
    `unit` only controls how they are entered and shown."""

    __tablename__ = "weight_plan"

    id: int | None = Field(default=None, primary_key=True)
    sex: str = Field(max_length=8)  # "male" | "female"
    birth_date: _dt.date
    height_cm: float
    activity_level: str = Field(max_length=16)
    unit: str = Field(default="lb", max_length=4)  # "lb" | "kg"
    start_date: _dt.date
    start_weight_kg: float
    goal_weight_kg: float
    goal_date: _dt.date
    protein_g_per_kg: float = 1.6
    fat_pct: float = 30.0
    sugar_pct: float = 10.0
    diet_breaks: bool = False
    diet_break_every_weeks: int = 3
    active: bool = True
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class GoogleAuth(SQLModel, table=True):
    """The single connected Google account (at most one row)."""

    __tablename__ = "google_auth"

    id: int | None = Field(default=None, primary_key=True)
    refresh_token: str
    access_token: str | None = None
    access_expires_at: datetime | None = None
    connected_at: datetime = Field(default_factory=_utcnow)
    needs_reconnect: bool = Field(default=False)


class GooglePendingDelete(SQLModel, table=True):
    """A remote nutrition log we failed to delete; retried on the next sync."""

    __tablename__ = "google_pending_delete"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(max_length=300, unique=True)
    last_error: str | None = Field(default=None, max_length=500)
    created_at: datetime = Field(default_factory=_utcnow)
