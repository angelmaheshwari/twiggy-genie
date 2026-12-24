"""Carts, order preview, placing orders, tracking and cancelling."""
import json
import secrets
import time

import accounts
import catalog
import db
import rules

LARGE_ORDER = 2000          # rupees: above this, ask the user a second time
CONFIRMATION_SECONDS = 600  # a preview is valid for 10 minutes
MAX_QUANTITY = 50

# Simulator: seconds after placing the order -> new status (sped up for demos)
TIMELINE = [(0, "PLACED"), (15, "ACCEPTED"), (60, "PREPARING"),
            (120, "OUT_FOR_DELIVERY"), (240, "DELIVERED")]


# ---------- Cart ----------

def read_cart(conn, user):
    """The user's cart, with prices and names straight from the database."""
    rows = [dict(r) for r in conn.execute(
        """SELECT dishes.*, quantity, restaurants.name AS restaurant_name,
                  is_open, city, restaurants.lat, restaurants.lng
           FROM cart_items
           JOIN dishes ON dishes.id = cart_items.dish_id
           JOIN restaurants ON restaurants.id = dishes.restaurant_id
           WHERE user_id = ? ORDER BY dishes.id""", (user["id"],))]
    if not rows:
        return {"restaurant": None, "items": [], "total": 0, "eta_minutes": None}, rows

    travel = catalog.travel_minutes(rows[0], user["lat"], user["lng"])
    cart = {
        "restaurant": {"id": rows[0]["restaurant_id"], "name": rows[0]["restaurant_name"]},
        "items": [{"dish_id": r["id"], "name": r["name"], "price": r["price"],
                   "quantity": r["quantity"], "subtotal": r["price"] * r["quantity"]}
                  for r in rows],
        "total": sum(r["price"] * r["quantity"] for r in rows),
        "eta_minutes": max(r["prep_minutes"] for r in rows) + travel,
    }
    return cart, rows


def check_dish(dish, user):
    """Stop with an error if this user must not order this dish."""
    if not dish["is_open"]:
        raise ValueError(f"{dish['restaurant_name']} is closed")
    if dish["city"] != user["city"]:
        raise ValueError(f"{dish['restaurant_name']} doesn't deliver to {user['city']}")
    problems = rules.dish_problems(dish, user["diet"], accounts.user_allergens(user))
    if problems:
        raise ValueError(f"Can't order {dish['name']}: {', '.join(problems)}")


def view_cart(user):
    with db.transaction() as conn:
        return read_cart(conn, user)[0]


def add_to_cart(user, dish_id, quantity=1):
    if quantity < 1:
        raise ValueError("Quantity must be at least 1")
    with db.transaction() as conn:
        dish = conn.execute(
            """SELECT dishes.*, restaurants.name AS restaurant_name, is_open, city
               FROM dishes JOIN restaurants ON restaurants.id = dishes.restaurant_id
               WHERE dishes.id = ?""", (dish_id,)).fetchone()
        if dish is None:
            raise ValueError(f"No dish with id '{dish_id}'")
        check_dish(dish, user)

        cart, _ = read_cart(conn, user)
        if cart["items"] and cart["restaurant"]["id"] != dish["restaurant_id"]:
            raise ValueError(
                f"Your cart has food from {cart['restaurant']['name']}. "
                "One order can only be from one restaurant, so clear the cart first")

        already = sum(i["quantity"] for i in cart["items"] if i["dish_id"] == dish_id)
        if already + quantity > MAX_QUANTITY:
            raise ValueError(f"At most {MAX_QUANTITY} of one dish")
        conn.execute(
            """INSERT INTO cart_items VALUES (?, ?, ?)
               ON CONFLICT (user_id, dish_id) DO UPDATE SET quantity = excluded.quantity""",
            (user["id"], dish_id, already + quantity))
        return read_cart(conn, user)[0]


def set_quantity(user, dish_id, quantity):
    """Change how many of a dish are in the cart. 0 removes it."""
    if not 0 <= quantity <= MAX_QUANTITY:
        raise ValueError(f"Quantity must be between 0 and {MAX_QUANTITY}")
    with db.transaction() as conn:
        if quantity == 0:
            changed = conn.execute(
                "DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?",
                (user["id"], dish_id))
        else:
            changed = conn.execute(
                "UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?",
                (quantity, user["id"], dish_id))
        if changed.rowcount == 0:
            raise ValueError("That dish isn't in your cart")
        return read_cart(conn, user)[0]


def clear_cart(user):
    with db.transaction() as conn:
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
        return read_cart(conn, user)[0]


# ---------- Preview and place ----------

def checked_summary(conn, user):
    """Re-check every rule, then describe exactly what would be ordered."""
    cart, rows = read_cart(conn, user)
    if not rows:
        raise ValueError("Your cart is empty")
    for row in rows:
        check_dish(row, user)  # the profile may have changed since adding

    warnings = []
    if cart["total"] > LARGE_ORDER:
        warnings.append(f"This order is ₹{cart['total']}, above ₹{LARGE_ORDER}")
    if cart["total"] > user["budget"]:
        warnings.append(f"This order is ₹{cart['total']}, above your budget of ₹{user['budget']}")
    return cart | {"address": user["address"], "warnings": warnings}


def preview_order(user):
    """Show the order and create the confirmation id needed to place it."""
    with db.transaction() as conn:
        summary = checked_summary(conn, user)
        confirmation_id = "CONF-" + secrets.token_urlsafe(16)
        conn.execute(
            """INSERT INTO confirmations (id, user_id, snapshot, expires_at)
               VALUES (?, ?, ?, ?)""",
            (confirmation_id, user["id"], json.dumps(summary),
             time.time() + CONFIRMATION_SECONDS))
    return summary | {"confirmation_id": confirmation_id,
                      "expires_in_seconds": CONFIRMATION_SECONDS,
                      "needs_second_yes": bool(summary["warnings"])}


def place_order(user, confirmation_id, accept_warnings=False):
    """Place the order. Impossible without a valid id from preview_order."""
    with db.transaction() as conn:
        saved = conn.execute(
            "SELECT * FROM confirmations WHERE id = ? AND user_id = ?",
            (confirmation_id, user["id"])).fetchone()
        if saved is None:
            raise ValueError("Invalid confirmation id. Call preview_order first")
        if saved["used"]:
            raise ValueError("This confirmation id was already used")
        if saved["expires_at"] < time.time():
            raise ValueError("This preview has expired. Preview the order again")

        summary = checked_summary(conn, user)
        if json.loads(saved["snapshot"]) != summary:
            raise ValueError("The order changed after the preview. Preview it again")
        if summary["warnings"] and not accept_warnings:
            raise ValueError("Ask the user to confirm again: " + "; ".join(summary["warnings"]))

        # "AND used = 0" means two requests at once can't both succeed
        claimed = conn.execute(
            "UPDATE confirmations SET used = 1 WHERE id = ? AND used = 0",
            (confirmation_id,))
        if claimed.rowcount == 0:
            raise ValueError("This confirmation id was already used")

        order_id = "ORD-" + secrets.token_hex(5).upper()
        conn.execute(
            """INSERT INTO orders (id, user_id, restaurant_id, total, address,
                                   eta_minutes, placed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (order_id, user["id"], summary["restaurant"]["id"], summary["total"],
             summary["address"], summary["eta_minutes"], time.time()))
        conn.executemany(
            "INSERT INTO order_items VALUES (?, ?, ?, ?, ?)",
            [(order_id, i["dish_id"], i["name"], i["price"], i["quantity"])
             for i in summary["items"]])
        conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
    return track_order(user, order_id)


# ---------- Track and cancel ----------

def current_status(order):
    """The simulator: works out the status from the time since ordering."""
    if order["cancelled"]:
        return "CANCELLED"
    seconds = time.time() - order["placed_at"]
    return [status for start, status in TIMELINE if seconds >= start][-1]


def find_order(conn, user, order_id):
    order = conn.execute("SELECT * FROM orders WHERE id = ? AND user_id = ?",
                         (order_id, user["id"])).fetchone()
    if order is None:
        raise ValueError("You have no order with that id")
    return order


def describe_order(conn, order):
    items = conn.execute(
        "SELECT dish_id, name, price, quantity FROM order_items WHERE order_id = ?",
        (order["id"],))
    restaurant = conn.execute("SELECT name FROM restaurants WHERE id = ?",
                              (order["restaurant_id"],)).fetchone()
    return {"order_id": order["id"], "status": current_status(order),
            "restaurant": {"id": order["restaurant_id"], "name": restaurant["name"]},
            "items": [dict(i) for i in items], "total": order["total"],
            "address": order["address"], "eta_minutes": order["eta_minutes"]}


def track_order(user, order_id):
    with db.transaction() as conn:
        return describe_order(conn, find_order(conn, user, order_id))


def list_orders(user):
    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY placed_at DESC LIMIT 20",
            (user["id"],)).fetchall()
        return [describe_order(conn, row) for row in rows]


def cancel_order(user, order_id):
    """Allowed only until the kitchen starts cooking."""
    with db.transaction() as conn:
        status = current_status(find_order(conn, user, order_id))
        if status not in ("PLACED", "ACCEPTED"):
            raise ValueError(f"Too late to cancel: the order is {status}")
        conn.execute("UPDATE orders SET cancelled = 1 WHERE id = ?", (order_id,))
        return describe_order(conn, find_order(conn, user, order_id))
