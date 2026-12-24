"""Safety rules, in code. The AI cannot talk its way past these."""

DIETS = ("veg", "jain", "eggetarian", "nonveg")
ALLERGENS = ("dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish")

# Other words people use for the allergens in our data
ALLERGEN_WORDS = {
    "peanuts": ["peanut"], "groundnut": ["peanut"], "groundnuts": ["peanut"],
    "nut": ["peanut", "tree_nut"], "nuts": ["peanut", "tree_nut"],
    "tree nut": ["tree_nut"], "tree nuts": ["tree_nut"], "tree_nuts": ["tree_nut"],
    "cashew": ["tree_nut"], "almond": ["tree_nut"],
    "milk": ["dairy"], "lactose": ["dairy"], "wheat": ["gluten"],
    "soya": ["soy"], "eggs": ["egg"],
    "prawn": ["shellfish"], "prawns": ["shellfish"], "shrimp": ["shellfish"],
    "crab": ["shellfish"],
}

DIET_WORDS = {"vegetarian": "veg", "non-veg": "nonveg", "non veg": "nonveg",
              "non-vegetarian": "nonveg", "egg": "eggetarian"}


def clean_diet(word):
    word = word.strip().lower()
    word = DIET_WORDS.get(word, word)
    if word not in DIETS:
        raise ValueError(f"Unknown diet '{word}'. Choose from: {', '.join(DIETS)}")
    return word


def clean_allergens(words):
    """Turn user words into our allergen names. Rejects any we have no data on."""
    found = set()
    for word in words:
        word = word.strip().lower()
        if word in ALLERGENS:
            found.add(word)
        elif word in ALLERGEN_WORDS:
            found.update(ALLERGEN_WORDS[word])
        elif word:
            # Guessing could hurt someone, so refuse instead
            raise ValueError(f"We have no allergy data for '{word}'")
    return sorted(found)


def dish_problems(dish, diet, allergens):
    """Return the reasons this user can't have this dish. Empty list = safe."""
    if diet not in DIETS:
        raise ValueError(f"Unknown diet '{diet}'")

    problems = []
    if diet == "veg" and dish["veg_type"] != "veg":
        problems.append("not vegetarian")
    elif diet == "eggetarian" and dish["veg_type"] == "nonveg":
        problems.append("contains meat or fish")
    elif diet == "jain" and not dish["jain_friendly"]:
        problems.append("not Jain-friendly")

    for allergen in clean_allergens(allergens):
        if allergen in dish["allergens"].split(";"):
            problems.append(f"contains {allergen}")
    return problems
