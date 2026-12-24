"""The web server: turns web addresses into function calls."""
from fastapi import FastAPI, HTTPException

import catalog

app = FastAPI(title="Twiggy Genie")


@app.get("/")
def home():
    return {"message": "Twiggy Genie is running"}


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
    try:
        return catalog.search(
            city, diet, allergens.split(","), text, cuisine, max_price,
            min_rating, max_eta, min_spice, max_spice)
    except ValueError as error:
        raise HTTPException(400, str(error))


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str):
    result = catalog.get_menu(restaurant_id)
    if result is None:
        raise HTTPException(404, "Restaurant not found")
    return result
