"""USDA FoodData Central API client.

Normalizes both Foundation/SR-Legacy foods (already per-100g) and Branded foods
(per-serving) into a common per-100g representation.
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
    kcal_per_100g: float
    fat_per_100g: float
    carbs_per_100g: float
    protein_per_100g: float
    sugar_per_100g: float


def _gram_factor(serving_size: float | None, serving_unit: str | None) -> float | None:
    """Return multiplier such that (per-serving value) * factor = per-100g value.

    For 50g serving: factor = 100/50 = 2.0
    Returns None if we can't convert (non-gram units like fl oz).
    """
    if not serving_size or serving_size <= 0:
        return None
    unit = (serving_unit or "").strip().lower()
    if unit in {"g", "gram", "grams"}:
        return 100.0 / serving_size
    return None


def _extract_nutrients(food_json: dict[str, Any]) -> dict[str, float]:
    """Pull the 5 macros out of a FoodData Central food detail payload.

    Handles both schemas:
    - Foundation / SR Legacy: foodNutrients[].nutrient.number, .amount (per 100g)
    - Branded: foodNutrients[].nutrient.number, .amount (per serving)
    - Survey: labelNutrients (rare)
    """
    out: dict[str, float] = {}
    for n in food_json.get("foodNutrients") or []:
        number = None
        amount = None
        # SR / Foundation / Branded shape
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


def _normalize_detail(food_json: dict[str, Any]) -> UsdaFood:
    fdc_id = int(food_json["fdcId"])
    name = food_json.get("description") or food_json.get("lowercaseDescription") or "Unknown"
    brand = food_json.get("brandOwner") or food_json.get("brandName")
    data_type = food_json.get("dataType", "")

    raw = _extract_nutrients(food_json)

    # Decide whether values are per-100g or per-serving
    factor = 1.0
    if data_type == "Branded":
        f = _gram_factor(food_json.get("servingSize"), food_json.get("servingSizeUnit"))
        if f is not None:
            factor = f

    return UsdaFood(
        fdc_id=fdc_id,
        name=name,
        brand=brand,
        kcal_per_100g=raw.get(NUTRIENT_KCAL, 0.0) * factor,
        fat_per_100g=raw.get(NUTRIENT_FAT, 0.0) * factor,
        carbs_per_100g=raw.get(NUTRIENT_CARBS, 0.0) * factor,
        protein_per_100g=raw.get(NUTRIENT_PROTEIN, 0.0) * factor,
        sugar_per_100g=raw.get(NUTRIENT_SUGAR, 0.0) * factor,
    )


def _normalize_search_hit(hit: dict[str, Any]) -> UsdaFood:
    """Search results already give per-100g values via foodNutrients[].value."""
    raw = _extract_nutrients(hit)
    return UsdaFood(
        fdc_id=int(hit["fdcId"]),
        name=hit.get("description") or "Unknown",
        brand=hit.get("brandOwner") or hit.get("brandName"),
        kcal_per_100g=raw.get(NUTRIENT_KCAL, 0.0),
        fat_per_100g=raw.get(NUTRIENT_FAT, 0.0),
        carbs_per_100g=raw.get(NUTRIENT_CARBS, 0.0),
        protein_per_100g=raw.get(NUTRIENT_PROTEIN, 0.0),
        sugar_per_100g=raw.get(NUTRIENT_SUGAR, 0.0),
    )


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
