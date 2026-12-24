"""Restaurant search, menus and delivery time."""
import math

import db
import rules

SPEED_KMPH = 25    # assumed average speed of a delivery rider
ROAD_FACTOR = 1.3  # roads are longer than a straight line

# Used as the delivery point until the user gives an exact address
CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946), "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090), "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707), "Pune": (18.5204, 73.8567),
}


def distance_km(lat1, lng1, lat2, lng2):
    """Straight-line distance between two points (haversine formula)."""
    lat1, lng1, lat2, lng2 = map(math.radians, (lat1, lng1, lat2, lng2))
    a = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(a))


def travel_minutes(restaurant, lat, lng):
    km = distance_km(restaurant["lat"], restaurant["lng"], lat, lng) * ROAD_FACTOR
    return math.ceil(km / SPEED_KMPH * 60)


def public_restaurant(r):
    """The restaurant fields we share. Leaves out the untrusted description."""
    keys = ("id", "name", "city", "cuisine", "rating", "open_hours", "price_band")
    return {k: r[k] for k in keys} | {"is_open": bool(r["is_open"])}


def public_dish(d, travel):
    keys = ("id", "name", "veg_type", "spice_level", "price", "rating")
    return {k: d[k] for k in keys} | {
        "jain_friendly": bool(d["jain_friendly"]),
        "allergens": [a for a in d["allergens"].split(";") if a],
        "eta_minutes": d["prep_minutes"] + travel,
    }


def search(city, diet="nonveg", allergens=(), text="", cuisine="", max_price=None,
           min_rating=None, max_eta=None, min_spice=None, max_spice=None,
           lat=None, lng=None, limit=10):
    """Find open restaurants that have dishes this user can eat."""
    city = city.strip().title()
    if city not in CITY_CENTRES:
        raise ValueError(f"We don't deliver in '{city}'")
    if lat is None or lng is None:
        lat, lng = CITY_CENTRES[city]

    restaurants = db.query(
        "SELECT * FROM restaurants WHERE city = ? AND is_open = 1", (city,))
    dishes = db.query(
        """SELECT dishes.* FROM dishes
           JOIN restaurants ON restaurants.id = dishes.restaurant_id
           WHERE city = ? AND is_open = 1""", (city,))

    menu = {}  # restaurant id -> its dishes
    for dish in dishes:
        menu.setdefault(dish["restaurant_id"], []).append(dish)

    results = []
    for r in restaurants:
        if cuisine and cuisine.strip().lower() != r["cuisine"].lower():
            continue
        if min_rating is not None and r["rating"] < min_rating:
            continue
        travel = travel_minutes(r, lat, lng)

        matches = []
        for d in menu.get(r["id"], []):
            # Every word must appear in the dish, restaurant or cuisine name
            searchable = f"{d['name']} {r['name']} {r['cuisine']}".lower()
            if not all(word in searchable for word in text.lower().split()):
                continue
            if max_price is not None and d["price"] > max_price:
                continue
            if max_eta is not None and d["prep_minutes"] + travel > max_eta:
                continue
            if min_spice is not None and d["spice_level"] < min_spice:
                continue
            if max_spice is not None and d["spice_level"] > max_spice:
                continue
            if rules.dish_problems(d, diet, allergens):
                continue
            matches.append(public_dish(d, travel))

        if matches:
            matches.sort(key=lambda d: -d["rating"])
            results.append(public_restaurant(r) | {
                "matching_dishes": len(matches), "top_dishes": matches[:3]})

    results.sort(key=lambda r: -r["rating"])
    return results[:limit]


def get_menu(restaurant_id, lat=None, lng=None):
    """Full menu of one restaurant, or None if it doesn't exist."""
    found = db.query("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,))
    if not found:
        return None
    r = found[0]
    if lat is None or lng is None:
        lat, lng = CITY_CENTRES[r["city"]]
    travel = travel_minutes(r, lat, lng)
    dishes = db.query(
        "SELECT * FROM dishes WHERE restaurant_id = ? ORDER BY id", (restaurant_id,))
    return public_restaurant(r) | {"dishes": [public_dish(d, travel) for d in dishes]}
