from __future__ import annotations

import json
from pathlib import Path

from app.services.usda import _normalize_detail, _normalize_search_hit

FIX = Path(__file__).parent / "fixtures" / "usda"


def test_sr_legacy_search_hit_defaults_to_100g_serving():
    data = json.loads((FIX / "search_chicken.json").read_text())
    food = _normalize_search_hit(data["foods"][0])
    assert food.fdc_id == 171477
    assert food.serving_grams == 100.0
    assert food.serving_label is None
    assert food.kcal_per_serving == 165.0
    assert food.protein_per_serving == 31.02
    assert food.fat_per_serving == 3.57


def test_branded_detail_uses_label_serving_size():
    data = json.loads((FIX / "detail_branded.json").read_text())
    food = _normalize_detail(data)
    # The fixture is a yogurt: 170 g serving, 100 kcal labeled per serving.
    # We should store macros as-reported with serving_grams = 170.
    assert food.serving_grams == 170.0
    assert food.kcal_per_serving == 100.0
    assert food.protein_per_serving == 17.0
    assert food.sugar_per_serving == 6.0
    assert food.fat_per_serving == 0.0
    assert food.brand == "Test Brand"


def test_branded_search_hit_scales_per100g_up_to_label_serving():
    """Search hits report per-100g for Branded items; we must scale to the labeled serving."""
    data = json.loads((FIX / "search_branded.json").read_text())
    food = _normalize_search_hit(data["foods"][0])
    # 42 g serving, payload values were per 100 g, so each macro should be 0.42x.
    assert food.serving_grams == 42.0
    assert food.serving_label == "1 cup"
    assert abs(food.kcal_per_serving - 410 * 0.42) < 1e-6
    assert abs(food.fat_per_serving - 8 * 0.42) < 1e-6
    assert abs(food.protein_per_serving - 7 * 0.42) < 1e-6
