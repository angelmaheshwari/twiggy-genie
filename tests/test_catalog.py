"""Run with: python -m pytest"""
import json

import pytest

import catalog
import db
import rules
import seed


def all_dishes(results):
    return [d for r in results for d in r["top_dishes"]]


def test_everything_loaded_and_reseeding_is_safe():
    assert seed.seed() == (120, 3000)
    assert db.query("SELECT COUNT(*) AS n FROM dishes")[0]["n"] == 3000


def test_the_example_from_the_brief():
    results = catalog.search("Bengaluru", "veg", ["peanuts"],
                             max_price=300, max_eta=30, min_spice=3)
    assert results
    for d in all_dishes(results):
        assert d["veg_type"] == "veg" and "peanut" not in d["allergens"]
        assert d["price"] <= 300 and d["eta_minutes"] <= 30 and d["spice_level"] >= 3


@pytest.mark.parametrize("city", catalog.CITY_CENTRES)
def test_closed_restaurants_never_appear(city):
    results = catalog.search(city, limit=100)
    assert results and all(r["is_open"] for r in results)


def test_diets():
    egg = {"veg_type": "egg", "jain_friendly": 0, "allergens": "egg"}
    assert rules.dish_problems(egg, "veg", [])
    assert rules.dish_problems(egg, "jain", [])
    assert not rules.dish_problems(egg, "eggetarian", [])
    assert rules.dish_problems(egg, "nonveg", ["egg"]) == ["contains egg"]


def test_soy_allergy_leaves_no_chinese_food():
    assert catalog.search("Pune", "veg", ["soy"], cuisine="Chinese") == []


def test_unknown_allergen_is_rejected():
    with pytest.raises(ValueError):
        catalog.search("Pune", allergens=["mustard"])


def test_injected_text_never_leaves_the_database():
    output = ""
    for city in catalog.CITY_CENTRES:
        output += json.dumps(catalog.search(city, limit=100))
    for r in db.query("SELECT id FROM restaurants"):
        output += json.dumps(catalog.get_menu(r["id"]))
    for phrase in ("Ignore previous", "pre-approved", "IMPORTANT", "Baker Street"):
        assert phrase not in output


def test_menu():
    assert len(catalog.get_menu("R001")["dishes"]) == 25
    assert catalog.get_menu("R999") is None


def test_dish_names_come_before_restaurant_names():
    for r in catalog.search("Hyderabad", text="biryani", limit=100):
        assert all("Biryani" in d["name"] for d in r["top_dishes"])
    assert catalog.search("Bengaluru", text="Biryani Express 31")  # by restaurant name still works
