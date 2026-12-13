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


def test_branded_detail_scales_per100g_to_label_serving():
    """Detail payloads report Branded foodNutrients per 100 g, just like search hits.

    The fixture is a trimmed real payload (Skippy peanut butter spread): 625 kcal
    per 100 g, 32 g serving, 200 kcal on the label.
    """
    data = json.loads((FIX / "detail_branded.json").read_text())
    food = _normalize_detail(data)
    assert food.serving_grams == 32.0
    assert food.serving_label == "2 Tbsp"
    assert food.brand == "Unilever Bestfoods North America"
    label = data["labelNutrients"]
    assert abs(food.kcal_per_serving - label["calories"]["value"]) < 1e-6
    assert abs(food.fat_per_serving - label["fat"]["value"]) < 0.1
    assert abs(food.carbs_per_serving - label["carbohydrates"]["value"]) < 0.1
    assert abs(food.protein_per_serving - label["protein"]["value"]) < 0.1
    assert abs(food.sugar_per_serving - label["sugars"]["value"]) < 0.1


def test_branded_detail_and_search_hit_agree():
    """Importing a food must give the same numbers the search result showed."""
    detail = json.loads((FIX / "detail_branded.json").read_text())
    hit = {
        **{k: detail[k] for k in ("fdcId", "description", "dataType", "servingSize", "servingSizeUnit")},
        "foodNutrients": [
            {"nutrientNumber": n["nutrient"]["number"], "value": n["amount"]} for n in detail["foodNutrients"]
        ],
    }
    a, b = _normalize_detail(detail), _normalize_search_hit(hit)
    assert a.serving_grams == b.serving_grams
    assert abs(a.kcal_per_serving - b.kcal_per_serving) < 1e-9
    assert abs(a.protein_per_serving - b.protein_per_serving) < 1e-9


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


# ---- Foundation foods ----
# USDA's newer "Foundation" entries use different nutrient numbers than SR Legacy /
# Branded: energy comes as Atwater factors (958/957) instead of 208, total sugars as
# 269.3 instead of 269, and fat sometimes only as NLEA fat (298). Some entries have
# no energy at all. The fixtures are trimmed copies of real FoodData Central payloads.


def _detail(name):
    return _normalize_detail(json.loads((FIX / name).read_text()))


def test_foundation_detail_uses_atwater_specific_energy():
    food = _detail("detail_foundation_chicken.json")
    assert food.fdc_id == 2646171
    assert food.has_energy is True
    assert abs(food.kcal_per_serving - 149.306475) < 1e-6  # 958, preferred over 957 (144.07)
    assert food.protein_per_serving == 18.6125
    assert food.fat_per_serving == 7.916
    assert food.serving_grams == 100.0


def test_foundation_detail_reads_total_sugars():
    food = _detail("detail_foundation_potato.json")
    assert abs(food.kcal_per_serving - 73.373425) < 1e-6
    assert food.sugar_per_serving == 0.6639  # nutrient 269.3
    assert food.carbs_per_serving == 16.27


def test_foundation_search_hits_use_atwater_energy():
    data = json.loads((FIX / "search_foundation.json").read_text())
    thigh, breast = (_normalize_search_hit(h) for h in data["foods"])
    assert thigh.kcal_per_serving == 149.0
    assert breast.kcal_per_serving == 112.0
    assert thigh.has_energy and breast.has_energy


def test_foundation_food_without_energy_is_flagged_and_reads_nlea_fat():
    oil = _detail("detail_foundation_olive_oil.json")
    assert oil.has_energy is False
    assert oil.kcal_per_serving == 0.0
    assert oil.fat_per_serving == 93.7  # nutrient 298, no 204 present

    mayo = _detail("detail_foundation_mayo.json")  # only protein is reported
    assert mayo.has_energy is False


def test_standard_energy_wins_over_atwater_and_kilojoules():
    hit = {
        "fdcId": 1, "description": "x", "dataType": "SR Legacy",
        "foodNutrients": [
            {"nutrientNumber": "958", "value": 120.0},
            {"nutrientNumber": "268", "value": 999.0},
            {"nutrientNumber": "208", "value": 100.0},
        ],
    }
    assert _normalize_search_hit(hit).kcal_per_serving == 100.0


def test_energy_falls_back_to_kilojoules():
    hit = {
        "fdcId": 1, "description": "x", "dataType": "Foundation",
        "foodNutrients": [{"nutrientNumber": "268", "value": 418.4}],
    }
    food = _normalize_search_hit(hit)
    assert food.has_energy is True
    assert abs(food.kcal_per_serving - 100.0) < 1e-9
