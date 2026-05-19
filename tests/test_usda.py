from __future__ import annotations

import json
from pathlib import Path

from app.services.usda import _normalize_detail, _normalize_search_hit

FIX = Path(__file__).parent / "fixtures" / "usda"


def test_search_hit_already_per_100g():
    data = json.loads((FIX / "search_chicken.json").read_text())
    hit = data["foods"][0]
    food = _normalize_search_hit(hit)
    assert food.fdc_id == 171477
    assert food.kcal_per_100g == 165.0
    assert food.protein_per_100g == 31.02
    assert food.fat_per_100g == 3.57


def test_branded_detail_normalizes_to_per_100g():
    data = json.loads((FIX / "detail_branded.json").read_text())
    food = _normalize_detail(data)
    # Serving size = 170g, so per-100g = per-serving * (100/170) ≈ 0.588
    factor = 100.0 / 170.0
    assert abs(food.kcal_per_100g - 100 * factor) < 1e-6
    assert abs(food.protein_per_100g - 17 * factor) < 1e-6
    assert abs(food.sugar_per_100g - 6 * factor) < 1e-6
    assert food.fat_per_100g == 0.0
    assert food.brand == "Test Brand"
