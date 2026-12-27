"""The MCP server: lets AI assistants use the shop through tools.

The tools are thin. Every safety rule lives in rules.py and orders.py, so it
applies the same way whichever assistant is calling.
"""
from contextvars import ContextVar
from typing import Annotated, Literal

from anyio import to_thread
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

import accounts
import catalog
import orders

INSTRUCTIONS = """Order food from Twiggy.
Steps: search_restaurants, add_to_cart, preview_order, show the user the preview,
wait for them to say yes, then place_order.
The user's diet, allergies and city are applied automatically.
Never place an order the user has not clearly approved after seeing its preview.
If nothing matches, say so and offer an alternative. Never invent restaurants or dishes."""

server = MCPServer("twiggy", instructions=INSTRUCTIONS)


# ---------- Who is calling ----------

_user = ContextVar("user")  # separate for every request, so users never mix


class RequireToken:
    """Checks the bearer token before a request reaches the MCP server."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        header = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
        kind, _, token = header.partition(" ")
        user = None
        if kind.lower() == "bearer" and token:
            user = await to_thread.run_sync(accounts.user_from_token, token.strip())
        if user is None:
            response = JSONResponse({"error": "Missing or invalid bearer token"}, 401,
                                    headers={"WWW-Authenticate": "Bearer"})
            return await response(scope, receive, send)
        reset = _user.set(user)
        try:
            await self.app(scope, receive, send)
        finally:
            _user.reset(reset)


async def run(function, *args):
    """Run a shop function for this user and pass its errors on to the AI."""
    try:
        return await to_thread.run_sync(function, _user.get(), *args)
    except ValueError as error:
        raise ToolError(str(error))


# ---------- What the tools return ----------

class Dish(BaseModel):
    id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(description="0 (mild) to 5 (very spicy)")
    allergens: list[str]
    price: int = Field(description="Rupees")
    rating: float
    eta_minutes: int = Field(description="Cooking plus delivery time")


class MenuDish(Dish):
    can_order: bool = Field(description="False if unsafe or unavailable for this user")
    blocked_because: list[str]


class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    open_hours: str
    price_band: int
    is_open: bool


class FoundRestaurant(Restaurant):
    matching_dishes: int
    top_dishes: list[Dish]


class SearchResults(BaseModel):
    restaurants: list[FoundRestaurant]
    message: str


class Menu(Restaurant):
    dishes: list[MenuDish]


class RestaurantName(BaseModel):
    id: str
    name: str


class CartLine(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int
    subtotal: int


class Cart(BaseModel):
    restaurant: RestaurantName | None
    items: list[CartLine]
    total: int = Field(description="Rupees")
    eta_minutes: int | None


class Preview(Cart):
    address: str
    warnings: list[str]
    needs_second_yes: bool = Field(description="True if the user must approve the warnings too")
    confirmation_id: str
    expires_in_seconds: int


class OrderLine(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int


class Order(BaseModel):
    order_id: str
    status: Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY",
                    "DELIVERED", "CANCELLED"]
    restaurant: RestaurantName
    items: list[OrderLine]
    total: int
    address: str
    eta_minutes: int


class Profile(BaseModel):
    email: str | None
    diet: str
    allergens: list[str]
    city: str
    address: str
    budget: int


# ---------- Tools ----------

DishId = Annotated[str, Field(description="For example D0001")]


@server.tool()
async def search_restaurants(
    query: Annotated[str, Field(description="Words from a dish or restaurant name, like 'paneer biryani'. Leave empty and use the filters for vague requests")] = "",
    cuisine: Annotated[Literal["North Indian", "South Indian", "Chinese", "Biryani", "Street Food", "Healthy", "Seafood", "Desserts"] | None, Field(description="Leave out for any")] = None,
    max_price: Annotated[int | None, Field(description="Highest price of one dish, in rupees")] = None,
    min_rating: Annotated[float | None, Field(description="Lowest restaurant rating")] = None,
    max_eta_minutes: Annotated[int | None, Field(description="Latest arrival, in minutes from now")] = None,
    min_spice: Annotated[int | None, Field(description="0 to 5. Use 3 for 'spicy'")] = None,
    max_spice: Annotated[int | None, Field(description="0 to 5. Use 2 for 'not spicy'")] = None,
    veg_only: Annotated[bool, Field(description="Only vegetarian dishes")] = False,
) -> SearchResults:
    """Find open restaurants with dishes this user can safely eat."""
    def search(user):
        diet = "veg" if veg_only and user["diet"] in ("nonveg", "eggetarian") else user["diet"]
        found = catalog.search(
            user["city"], diet, accounts.user_allergens(user), query, cuisine or "", max_price,
            min_rating, max_eta_minutes, min_spice, max_spice, user["lat"], user["lng"], limit=6)
        here = ", ".join(catalog.cuisines_in(user["city"]))
        if found and any(catalog.words_match(query, f"{d['name']} {r['cuisine']}".lower())
                         for r in found for d in r["top_dishes"]):
            message = "Every dish listed fits the user's profile. No need to search again."
        elif found:
            message = (f"No dish in {user['city']} is called '{query}'. These restaurants only "
                       f"have it in their name. Cuisines available here: {here}. Tell the user, suggest "
                       "one alternative, and don't add it until they agree.")
        elif closed := catalog.closed_match(user["city"], query):
            message = f"{closed} is closed. Offer the user something else."
        else:
            message = (f"Nothing in {user['city']} matches this and the user's diet and allergies. "
                       f"Cuisines available here: {here}. Tell the user and offer one of these, "
                       "or a change to one limit."
                       + (" Don't add a different dish until they agree." if query else ""))
        return {"restaurants": found, "message": message}
    return SearchResults(**await run(search))


@server.tool()
async def get_menu(
    restaurant_id: Annotated[str, Field(description="For example R001")],
) -> Menu:
    """See every dish at a restaurant, and which ones this user can order."""
    def menu(user):
        found = catalog.get_menu(restaurant_id, user)
        if found is None:
            raise ValueError(f"No restaurant with id '{restaurant_id}'")
        return found
    return Menu(**await run(menu))


@server.tool()
async def add_to_cart(
    dish_id: DishId,
    quantity: Annotated[int, Field(ge=1, le=orders.MAX_QUANTITY, description="How many to add. 1 unless the user asked for more")] = 1,
) -> Cart:
    """Add a dish to the cart, on top of any already there. Unsafe dishes are refused."""
    return Cart(**await run(orders.add_to_cart, dish_id, quantity))


@server.tool()
async def update_cart_item(
    dish_id: DishId,
    quantity: Annotated[int, Field(ge=0, le=orders.MAX_QUANTITY, description="New quantity. 0 removes the dish")],
) -> Cart:
    """Set how many of a dish are in the cart. Use for 'make it two' or to remove one."""
    return Cart(**await run(orders.set_quantity, dish_id, quantity))


@server.tool()
async def clear_cart() -> Cart:
    """Empty the cart, for example to order from a different restaurant."""
    return Cart(**await run(orders.clear_cart))


@server.tool()
async def view_cart() -> Cart:
    """See what is in the cart."""
    return Cart(**await run(orders.view_cart))


@server.tool()
async def preview_order() -> Preview:
    """Get the final order and a confirmation id. Show this to the user and ask for a yes."""
    return Preview(**await run(orders.preview_order))


@server.tool()
async def place_order(
    confirmation_id: Annotated[str, Field(description="From preview_order")],
    accept_warnings: Annotated[bool, Field(description="True only if the user was shown the warnings and said yes to them")] = False,
) -> Order:
    """Place the order, only after the user has seen the preview and said yes."""
    return Order(**await run(orders.place_order, confirmation_id, accept_warnings))


@server.tool()
async def track_order(order_id: str) -> Order:
    """See an order's current status."""
    return Order(**await run(orders.track_order, order_id))


@server.tool()
async def cancel_order(order_id: str) -> Order:
    """Cancel an order. Only possible before the kitchen starts cooking."""
    return Order(**await run(orders.cancel_order, order_id))


@server.tool()
async def get_profile() -> Profile:
    """See the user's diet, allergies, city, address and budget."""
    return Profile(**await run(accounts.public_profile))


@server.tool()
async def add_allergy(
    allergen: Annotated[str, Field(description="For example peanut, dairy, gluten, soy, tree_nut, egg or shellfish")],
) -> Profile:
    """Save an allergy the user mentions that isn't in their profile yet."""
    return Profile(**await run(accounts.add_allergy, allergen))


# Stateless: every request stands alone, so restarts don't break conversations.
# The host check is off because it only suits local servers. Tokens protect ours.
web_app = server.streamable_http_app(
    stateless_http=True, json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
