"""USDA FoodData Central API client.

Normalizes USDA's different data types into a serving-natural representation:
each `UsdaFood` exposes per-serving macros along with the grams in that serving.

- **Foundation / SR Legacy / Survey**: USDA reports macros per 100 g and has no
  retail serving size. We default to `serving_grams = 100` and store the
  per-100g values as the per-serving values.
- **Branded**: USDA reports macros per the product's labeled serving (e.g.,
  170 g of yogurt) along with `servingSize` + `servingSizeUnit`. When the unit
  is grams, we use that as `serving_grams` and store the per-serving macros
  directly. When the unit is not grams (e.g., fl oz), we can't safely convert,
  so we fall back to the 100 g default — leaving the macros as USDA reported
  them, which the user can rescale by editing the food.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.config import get_settings

BASE_URL = "https://api.nal.usda.gov/fdc/v1"

# USDA nutrient numbers (the stable identifier across data types)
NUTRIENT_KCAL = "208"
NUTRIENT_FAT = "204"
NUTRIENT_CARBS = "205"
NUTRIENT_PROTEIN = "203"
NUTRIENT_SUGAR = "269"


@dataclass
class UsdaFood:
    fdc_id: int
    name: str
    brand: str | None
    kcal_per_serving: float
    fat_per_serving: float
    carbs_per_serving: float
    protein_per_serving: float
    sugar_per_serving: float
    serving_grams: float
    serving_label: str | None


def _serving_grams(serving_size: float | None, serving_unit: str | None) -> float | None:
    """Return the gram weight of one serving, or None if the unit isn't grams."""
    if not serving_size or serving_size <= 0:
        return None
    unit = (serving_unit or "").strip().lower()
    if unit in {"g", "gram", "grams"}:
        return float(serving_size)
    return None


def _extract_nutrients(food_json: dict[str, Any]) -> dict[str, float]:
    """Pull the 5 macros out of a FoodData Central food payload (detail or search)."""
    out: dict[str, float] = {}
    for n in food_json.get("foodNutrients") or []:
        number = None
        amount = None
        # SR / Foundation / Branded detail shape
        nutrient = n.get("nutrient")
        if isinstance(nutrient, dict):
            number = str(nutrient.get("number") or "")
            amount = n.get("amount")
        # Search-result shape
        if number is None or amount is None:
            number = str(n.get("nutrientNumber") or "")
            amount = n.get("value")
        if not number or amount is None:
            continue
        try:
            out[number] = max(0.0, float(amount))
        except (TypeError, ValueError):
            continue
    return out


def _build(food_json: dict[str, Any], raw: dict[str, float]) -> UsdaFood:
    """Build a UsdaFood from raw nutrient values + the JSON's serving metadata.

    `raw` is expected to be in serving-natural form: for Branded foods these are
    per the product's labeled serving; for non-Branded these are per 100 g.
    """
    fdc_id = int(food_json["fdcId"])
    name = food_json.get("description") or food_json.get("lowercaseDescription") or "Unknown"
    brand = food_json.get("brandOwner") or food_json.get("brandName")
    data_type = food_json.get("dataType", "")

    serving_grams: float = 100.0
    serving_label: str | None = None
    if data_type == "Branded":
        size = _serving_grams(food_json.get("servingSize"), food_json.get("servingSizeUnit"))
        if size is not None:
            serving_grams = size
            household = food_json.get("householdServingFullText")
            serving_label = household.strip() if isinstance(household, str) and household.strip() else f"{size:g} g"

    return UsdaFood(
        fdc_id=fdc_id,
        name=name,
        brand=brand,
        kcal_per_serving=raw.get(NUTRIENT_KCAL, 0.0),
        fat_per_serving=raw.get(NUTRIENT_FAT, 0.0),
        carbs_per_serving=raw.get(NUTRIENT_CARBS, 0.0),
        protein_per_serving=raw.get(NUTRIENT_PROTEIN, 0.0),
        sugar_per_serving=raw.get(NUTRIENT_SUGAR, 0.0),
        serving_grams=serving_grams,
        serving_label=serving_label,
    )


def _normalize_detail(food_json: dict[str, Any]) -> UsdaFood:
    """Parse a /food/{id} payload."""
    return _build(food_json, _extract_nutrients(food_json))


def _normalize_search_hit(hit: dict[str, Any]) -> UsdaFood:
    """Parse a /foods/search hit.

    Search hits report macros per 100 g for both Branded and non-Branded foods
    (USDA documents this), so for Branded items we need to scale up to the
    labeled serving size before building.
    """
    raw = _extract_nutrients(hit)
    data_type = hit.get("dataType", "")
    if data_type == "Branded":
        size = _serving_grams(hit.get("servingSize"), hit.get("servingSizeUnit"))
        if size is not None and size > 0:
            scale = size / 100.0
            raw = {k: v * scale for k, v in raw.items()}
    return _build(hit, raw)


class UsdaClient:
    def __init__(self, api_key: str | None = None, timeout: float = 10.0):
        self.api_key = api_key or get_settings().fdc_api_key
        self._client = httpx.AsyncClient(base_url=BASE_URL, timeout=timeout)

    async def search(self, query: str, page_size: int = 25) -> list[UsdaFood]:
        if not query.strip():
            return []
        r = await self._client.get(
            "/foods/search",
            params={
                "api_key": self.api_key,
                "query": query,
                "pageSize": page_size,
                "dataType": "Foundation,SR Legacy,Branded",
            },
        )
        r.raise_for_status()
        data = r.json()
        return [_normalize_search_hit(h) for h in data.get("foods", [])]

    async def get(self, fdc_id: int) -> UsdaFood:
        r = await self._client.get(f"/food/{fdc_id}", params={"api_key": self.api_key})
        r.raise_for_status()
        return _normalize_detail(r.json())

    async def aclose(self) -> None:
        await self._client.aclose()
