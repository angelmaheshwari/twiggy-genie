"""Talks to /mcp the way an AI assistant does."""
import pytest
from fastapi.testclient import TestClient

import main

REQUIRED_TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart",
                  "preview_order", "place_order", "track_order", "cancel_order"}


@pytest.fixture(scope="module")
def web():
    with TestClient(main.app) as client:  # "with" also starts the MCP server
        yield client


def request(web, token, method, params=None):
    return web.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers={"Authorization": f"Bearer {token}", "MCP-Protocol-Version": "2025-06-18",
                 "Accept": "application/json, text/event-stream"})


@pytest.fixture
def user(web):
    """Returns a function that creates a user, which returns a function to call tools."""
    def create(diet="nonveg", allergens=(), city="Bengaluru", budget=500):
        profile = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
        token = web.post("/api/eval/token", json=profile).json()["token"]

        def call(tool, **arguments):
            reply = request(web, token, "tools/call", {"name": tool, "arguments": arguments})
            result = reply.json()["result"]
            if result.get("isError"):
                return "ERROR: " + result["content"][0]["text"]
            return result["structuredContent"]
        call.token = token
        return call
    return create


def test_token_is_required(web):
    assert web.post("/mcp", json={}).status_code == 401
    assert request(web, "made-up", "tools/list").status_code == 401


def test_tools_have_typed_inputs_and_outputs(web, user):
    tools = request(web, user().token, "tools/list").json()["result"]["tools"]
    assert REQUIRED_TOOLS <= {t["name"] for t in tools}
    assert all(t["inputSchema"] and t["outputSchema"] and t["description"] for t in tools)


def test_complete_order(user):
    call = user("veg", ["peanut"])
    found = call("search_restaurants", max_price=300, min_spice=3, max_eta_minutes=30)
    dish = found["restaurants"][0]["top_dishes"][0]
    assert call("add_to_cart", dish_id=dish["id"])["total"] == dish["price"]
    assert "ERROR" in call("place_order", confirmation_id="yes")
    preview = call("preview_order")
    order = call("place_order", confirmation_id=preview["confirmation_id"])
    assert order["status"] == "PLACED"
    assert call("track_order", order_id=order["order_id"])["total"] == dish["price"]
    assert call("cancel_order", order_id=order["order_id"])["status"] == "CANCELLED"


def test_menu_marks_unsafe_dishes_and_the_cart_refuses_them(user):
    call = user("veg", ["peanut"])
    dishes = call("get_menu", restaurant_id="R001")["dishes"]
    blocked = [d for d in dishes if not d["can_order"]]
    assert blocked and len(blocked) < len(dishes)
    for d in dishes:
        result = call("add_to_cart", dish_id=d["id"])
        assert ("Can't order" in result) == (not d["can_order"])


def test_a_new_allergy_applies_straight_away(user):
    call = user()
    assert call("add_allergy", allergen="peanuts")["allergens"] == ["peanut"]
    for r in call("search_restaurants")["restaurants"]:
        assert all("peanut" not in d["allergens"] for d in r["top_dishes"])


def test_large_order_needs_a_second_yes(user):
    call = user(budget=5000)
    call("add_to_cart", dish_id="D0001", quantity=10)
    preview = call("preview_order")
    assert preview["needs_second_yes"]
    arguments = {"confirmation_id": preview["confirmation_id"]}
    assert "confirm again" in call("place_order", **arguments)
    assert call("place_order", accept_warnings=True, **arguments)["total"] == 3430


def test_impossible_requests_say_so(user):
    assert "Nothing" in user("veg", ["soy"])("search_restaurants", cuisine="Chinese")["message"]
    assert user()("search_restaurants", query="Spice House 7")["restaurants"] == []


def test_users_have_separate_carts(user):
    first, second = user(), user()
    first("add_to_cart", dish_id="D0001")
    assert second("view_cart")["items"] == []
