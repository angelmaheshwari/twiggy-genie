import threading
import time

import pytest

import accounts
import db
import orders


def new_user(diet="nonveg", allergens=(), city="Bengaluru", budget=5000):
    profile = accounts.clean_profile(diet, allergens, city, budget)
    token = accounts.create_token(accounts.create_user(profile))
    return accounts.user_from_token(token)


def find_dish(where, city="Bengaluru", is_open=1):
    return db.query(
        f"""SELECT dishes.* FROM dishes JOIN restaurants
            ON restaurants.id = dishes.restaurant_id
            WHERE city = ? AND is_open = ? AND {where} ORDER BY dishes.id""",
        (city, is_open))[0]


# ---------- Accounts ----------

def test_sign_up_and_log_in():
    profile = accounts.clean_profile("veg", ["peanuts"], "pune", 400)
    accounts.sign_up("Angel@Example.com", "long-password", profile)
    user = accounts.user_from_token(accounts.log_in("angel@example.com", "long-password"))
    assert (user["diet"], user["allergens"], user["city"]) == ("veg", "peanut", "Pune")
    assert "long-password" not in user["password_hash"]
    with pytest.raises(ValueError, match="already"):
        accounts.sign_up("angel@example.com", "another-password", profile)
    for email, password in [("angel@example.com", "wrong"), ("nobody@example.com", "x")]:
        with pytest.raises(ValueError, match="Wrong email or password"):
            accounts.log_in(email, password)


def test_bad_or_expired_tokens_fail():
    user = new_user()
    assert accounts.user_from_token("made-up") is None
    token = accounts.create_token(user["id"])
    with db.transaction() as conn:
        conn.execute("UPDATE tokens SET expires_at = 0")
    assert accounts.user_from_token(token) is None


# ---------- Safety rules ----------

@pytest.mark.parametrize("diet, allergens, where", [
    ("nonveg", ["peanut"], "allergens LIKE '%peanut%'"),
    ("veg", [], "veg_type = 'nonveg'"),
    ("veg", [], "veg_type = 'egg'"),
    ("eggetarian", [], "veg_type = 'nonveg'"),
    ("jain", [], "veg_type = 'veg' AND jain_friendly = 0"),
])
def test_unsafe_dishes_are_blocked(diet, allergens, where):
    user = new_user(diet, allergens)
    with pytest.raises(ValueError, match="Can't order"):
        orders.add_to_cart(user, find_dish(where)["id"])
    assert orders.view_cart(user)["items"] == []


def test_closed_restaurant_and_other_city_are_blocked():
    user = new_user()
    with pytest.raises(ValueError, match="closed"):
        orders.add_to_cart(user, find_dish("1=1", is_open=0)["id"])
    with pytest.raises(ValueError, match="deliver"):
        orders.add_to_cart(user, find_dish("1=1", city="Pune")["id"])


def test_new_allergy_blocks_a_dish_already_in_the_cart():
    user = new_user()
    orders.add_to_cart(user, find_dish("allergens LIKE '%soy%'")["id"])
    with pytest.raises(ValueError, match="contains soy"):
        orders.preview_order(user | {"allergens": "soy"})


# ---------- Cart ----------

def test_cart_edits():
    user = new_user()
    assert orders.add_to_cart(user, "D0001")["total"] == 343
    assert orders.add_to_cart(user, "D0001")["total"] == 686
    assert orders.set_quantity(user, "D0001", 3)["total"] == 1029
    with pytest.raises(ValueError, match="one restaurant"):
        orders.add_to_cart(user, find_dish("restaurant_id != 'R001'")["id"])
    assert orders.set_quantity(user, "D0001", 0)["items"] == []


@pytest.mark.parametrize("quantity", [0, -1, 51])
def test_bad_quantities(quantity):
    with pytest.raises(ValueError):
        orders.add_to_cart(new_user(), "D0001", quantity)


# ---------- Confirmation ----------

def test_full_order():
    user = new_user()
    orders.add_to_cart(user, "D0001", 2)
    preview = orders.preview_order(user)
    order = orders.place_order(user, preview["confirmation_id"])
    assert (order["status"], order["total"]) == ("PLACED", 686)
    assert orders.view_cart(user)["items"] == []
    with pytest.raises(ValueError, match="already used"):
        orders.place_order(user, preview["confirmation_id"])


def test_cannot_place_without_a_valid_confirmation(monkeypatch):
    user, other = new_user(), new_user()
    for u in (user, other):
        orders.add_to_cart(u, "D0001")
    with pytest.raises(ValueError, match="Invalid"):
        orders.place_order(user, "CONF-made-up")
    confirmation = orders.preview_order(user)["confirmation_id"]
    with pytest.raises(ValueError, match="Invalid"):
        orders.place_order(other, confirmation)  # someone else's id
    orders.set_quantity(user, "D0001", 2)
    with pytest.raises(ValueError, match="changed"):
        orders.place_order(user, confirmation)
    orders.set_quantity(user, "D0001", 1)
    later = time.time() + orders.CONFIRMATION_SECONDS + 1
    monkeypatch.setattr(orders.time, "time", lambda: later)
    with pytest.raises(ValueError, match="expired"):
        orders.place_order(user, confirmation)
    assert orders.list_orders(user) == []


@pytest.mark.parametrize("budget, quantity", [(9000, 6), (300, 1)])
def test_large_or_over_budget_orders_need_a_second_yes(budget, quantity):
    user = new_user(budget=budget)
    orders.add_to_cart(user, "D0001", quantity)
    preview = orders.preview_order(user)
    assert preview["needs_second_yes"]
    with pytest.raises(ValueError, match="confirm again"):
        orders.place_order(user, preview["confirmation_id"])
    assert orders.place_order(user, preview["confirmation_id"], accept_warnings=True)


def test_two_clicks_at_once_make_one_order():
    user = new_user()
    orders.add_to_cart(user, "D0001")
    confirmation = orders.preview_order(user)["confirmation_id"]

    def click():
        try:
            orders.place_order(user, confirmation)
        except ValueError:
            pass

    clicks = [threading.Thread(target=click) for _ in range(8)]
    [c.start() for c in clicks]
    [c.join() for c in clicks]
    assert len(orders.list_orders(user)) == 1


# ---------- After ordering ----------

def test_status_moves_forward_and_cancel_has_a_deadline(monkeypatch):
    user = new_user()
    ids = []
    for _ in range(2):
        orders.add_to_cart(user, "D0001")
        ids.append(orders.place_order(user, orders.preview_order(user)["confirmation_id"])["order_id"])
    assert orders.cancel_order(user, ids[0])["status"] == "CANCELLED"
    start = time.time()
    seen = []
    for seconds, _ in orders.TIMELINE:
        monkeypatch.setattr(orders.time, "time", lambda s=seconds: start + s + 1)
        seen.append(orders.track_order(user, ids[1])["status"])
    assert seen == [status for _, status in orders.TIMELINE]
    with pytest.raises(ValueError, match="Too late"):
        orders.cancel_order(user, ids[1])


def test_users_cannot_see_each_others_orders():
    user, other = new_user(), new_user()
    orders.add_to_cart(user, "D0001")
    order = orders.place_order(user, orders.preview_order(user)["confirmation_id"])
    for action in (orders.track_order, orders.cancel_order):
        with pytest.raises(ValueError, match="no order"):
            action(other, order["order_id"])
