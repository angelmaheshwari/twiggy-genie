"""The web server: turns web addresses into function calls."""
import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from starlette.routing import Route

import accounts
import agent
import catalog
import mcp_server
import orders


@asynccontextmanager
async def lifespan(app):
    """Keep the MCP server running for as long as the website is."""
    async with mcp_server.server.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
app.router.routes.append(Route("/mcp", endpoint=mcp_server.RequireToken(mcp_server.web_app)))
bearer = HTTPBearer(auto_error=False)  # reads "Authorization: Bearer <token>"


@app.exception_handler(ValueError)
def show_error(request, error):
    """Our functions raise ValueError when a request breaks a rule."""
    return JSONResponse({"error": str(error)}, status_code=400)


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """Find out who is calling. Every private route uses this."""
    user = accounts.user_from_token(credentials.credentials) if credentials else None
    if user is None:
        raise HTTPException(401, "Log in first")
    return user


# ---------- What requests must look like ----------

class Profile(BaseModel):
    diet: str = "nonveg"
    allergens: list[str] = []
    city: str
    budget: int = 500
    address: str = ""
    lat: float | None = None
    lng: float | None = None


class SignUp(Profile):
    email: str
    password: str


class LogIn(BaseModel):
    email: str
    password: str


class CartItem(BaseModel):
    dish_id: str
    quantity: int = 1


class ChatMessage(BaseModel):
    text: str


class PlaceOrder(BaseModel):
    confirmation_id: str
    accept_warnings: bool = False


# ---------- Accounts ----------

@app.get("/")
def home():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/health")
def health():
    return {"message": "Twiggy Genie is running"}


@app.post("/api/signup")
def signup(body: SignUp):
    profile = accounts.clean_profile(**body.model_dump(exclude={"email", "password"}))
    return {"token": accounts.sign_up(body.email, body.password, profile)}


@app.post("/api/login")
def login(body: LogIn):
    return {"token": accounts.log_in(body.email, body.password)}


@app.post("/api/eval/token")
def eval_token(body: Profile):
    """Creates a fresh test user. The contest's automated tests call this."""
    profile = accounts.clean_profile(**body.model_dump())
    return {"token": accounts.create_token(accounts.create_user(profile))}


@app.get("/api/profile")
def get_profile(user=Depends(current_user)):
    return accounts.public_profile(user)


@app.put("/api/profile")
def put_profile(body: Profile, user=Depends(current_user)):
    profile = accounts.clean_profile(**body.model_dump())
    accounts.update_profile(user, profile)
    return accounts.public_profile(user | profile)


# ---------- Restaurants ----------

@app.get("/api/restaurants")
def search_restaurants(
    city: str,
    diet: str = "nonveg",
    allergens: str = "",  # separated by commas, for example "peanut,dairy"
    text: str = "",
    cuisine: str = "",
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
):
    return catalog.search(
        city, diet, allergens.split(","), text, cuisine, max_price,
        min_rating, max_eta, min_spice, max_spice)


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str):
    result = catalog.get_menu(restaurant_id)
    if result is None:
        raise HTTPException(404, "Restaurant not found")
    return result


# ---------- Cart ----------

@app.get("/api/cart")
def view_cart(user=Depends(current_user)):
    return orders.view_cart(user)


@app.post("/api/cart")
def add_to_cart(body: CartItem, user=Depends(current_user)):
    return orders.add_to_cart(user, body.dish_id, body.quantity)


@app.put("/api/cart")
def set_quantity(body: CartItem, user=Depends(current_user)):
    return orders.set_quantity(user, body.dish_id, body.quantity)


@app.delete("/api/cart")
def clear_cart(user=Depends(current_user)):
    return orders.clear_cart(user)


# ---------- Orders ----------

@app.post("/api/orders/preview")
def preview_order(user=Depends(current_user)):
    return orders.preview_order(user)


@app.post("/api/orders")
def place_order(body: PlaceOrder, user=Depends(current_user)):
    return orders.place_order(user, body.confirmation_id, body.accept_warnings)


@app.get("/api/orders")
def list_orders(user=Depends(current_user)):
    return orders.list_orders(user)


@app.get("/api/orders/{order_id}")
def track_order(order_id: str, user=Depends(current_user)):
    return orders.track_order(user, order_id)


@app.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: str, user=Depends(current_user)):
    return orders.cancel_order(user, order_id)


# ---------- Genie ----------

@app.get("/api/chat")
def chat_history(user=Depends(current_user)):
    """What the user and Genie have said, without the tool calls in between."""
    return [{"role": m["role"], "text": m["content"]} for m in agent.load_history(user)
            if m["role"] in ("user", "assistant") and m.get("content")]


@app.delete("/api/chat")
def new_chat(user=Depends(current_user)):
    """Start again, with an empty cart."""
    agent.save_history(user, [])
    orders.clear_cart(user)
    return {"ok": True}


@app.post("/api/chat")
async def chat(body: ChatMessage, user=Depends(current_user),
               credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    """Send Genie a message. Replies with one JSON event per line as things happen."""
    text = body.text.strip()[:2000]
    if not text:
        raise ValueError("Type a message first")
    history = await asyncio.to_thread(agent.load_history, user)
    events = asyncio.Queue()
    # Genie is an MCP client, exactly like Claude Desktop would be
    mcp_url = f"http://127.0.0.1:{os.getenv('PORT', '8000')}/mcp"

    async def work():
        try:
            messages = await agent.run_turn(
                mcp_url, credentials.credentials, history, text, events.put_nowait)
            await asyncio.to_thread(agent.save_history, user, messages)
        except agent.Busy as error:
            events.put_nowait({"type": "error", "text": str(error)})
        except Exception:
            logging.exception("Chat failed")
            events.put_nowait({"type": "error", "text": "Something went wrong. Please try again."})
        finally:
            events.put_nowait(None)  # tells the stream below to stop

    async def stream():
        task = asyncio.create_task(work())
        while (event := await events.get()) is not None:
            yield json.dumps(event) + "\n"
        await task

    return StreamingResponse(stream(), media_type="application/x-ndjson")
