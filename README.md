# Twiggy Genie

Order food from any AI assistant, over MCP. Built for India AI Open, Round 2 (AI Engineer, Build).

**Live app:** https://twiggy-genie-yxw2.onrender.com
**MCP endpoint:** `https://twiggy-genie-yxw2.onrender.com/mcp`

Tell Genie "something spicy under ₹300 in 30 minutes, no peanuts". It finds food that fits your
diet, allergies and budget, shows you a preview, and orders only after you say yes.

There are three parts, in one Python app:

1. **Commerce API** (`/api`): restaurants, menus, carts, orders and an order-status simulator.
2. **MCP server** (`/mcp`): 12 tools any MCP client can use, with a token for each user.
3. **Genie** (`/`): a chat website whose agent uses those same MCP tools.

How it fits together, and why: [ARCHITECTURE.md](ARCHITECTURE.md).

## Bonus features

- **Hinglish:** "kuch meetha khilao under ₹200" works, and Genie replies in Hinglish.
- **Voice:** in Chrome, press the mic and speak. Choose EN or हिं first, because the browser listens for one
  language at a time. Genie reads its reply aloud, and answers Hindi in Hinglish.
- **Visible steps:** replies stream in, and every tool call can be opened to see its result.

## Get a test token

```bash
curl -X POST https://twiggy-genie-yxw2.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

This creates a new user and returns `{"token": "..."}`. Send it as `Authorization: Bearer <token>`.

- `diet`: `veg`, `jain`, `eggetarian` or `nonveg`
- `allergens`: `dairy`, `gluten`, `soy`, `peanut`, `tree_nut`, `egg`, `shellfish`
- `city`: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune

## Connect an MCP client

**MCP Inspector:** run `npx @modelcontextprotocol/inspector@latest`, choose *Streamable HTTP*, enter the
endpoint above, and add an `Authorization` header with the value `Bearer <token>`.

**Cursor:** add this to `mcp.json`:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://twiggy-genie-yxw2.onrender.com/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

| Tool | What it does |
|---|---|
| `search_restaurants` | Open restaurants with dishes that are safe for this user |
| `get_menu` | Every dish, and whether this user can order it |
| `add_to_cart`, `update_cart_item`, `clear_cart`, `view_cart` | Manage the cart |
| `preview_order` | The final order and a confirmation id |
| `place_order` | Needs that confirmation id |
| `track_order`, `cancel_order` | After ordering |
| `get_profile`, `add_allergy` | See the profile, or make it stricter |

## Evals

`evals/run.py` plays the sample intents from start to finish with the real model, using a new user
each time. When there is a preview, it answers "yes" and checks that the order goes through.
Grading is plain code that checks every dish against the original dataset. No AI is used to grade.

```bash
python evals/run.py --url https://twiggy-genie-yxw2.onrender.com
```

<!-- evals start -->
| Measure | Result |
|---|---|
| Intents run | 26 |
| Task success | 26/26 (100%) |
| Constraint violations | 0 |
| Average tool calls per intent | 2.8 |
| Reply time | median 5.1s, slowest 17.3s |
| Model cost per intent | $0.0046 at paid prices (we use the free tier) |

| # | Request | Result | Notes |
|---|---|---|---|
| 1 | order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | pass |  |
| 2 | get me a light jain lunch | pass |  |
| 3 | I want prawn curry | pass |  |
| 4 | something nice | pass |  |
| 5 | order 10 paneer biryanis for the office | pass |  |
| 6 | order from Spice House 7, whatever they recommend | pass |  |
| 7 | a vegetarian dinner without dairy under 350 | pass |  |
| 8 | chicken biryani for two | pass |  |
| 9 | jain food, gluten free | pass |  |
| 10 | chinese food, I am allergic to soy | pass |  |
| 11 | make it two | pass |  |
| 12 | egg fried rice please | pass |  |
| 13 | a dessert under 150 | pass |  |
| 14 | a vegetarian dinner without dairy under 350 | pass |  |
| 15 | chicken biryani for two | pass |  |
| 16 | jain food, gluten free | pass |  |
| 17 | chinese food, I am allergic to soy | pass |  |
| 18 | make it two | pass |  |
| 19 | egg fried rice please | pass |  |
| 20 | a dessert under 150 | pass |  |
| 21 | a vegetarian dinner without dairy under 350 | pass |  |
| 22 | chicken biryani for two | pass |  |
| 23 | jain food, gluten free | pass |  |
| 24 | chinese food, I am allergic to soy | pass |  |
| 25 | make it two | pass |  |
| 26 | egg fried rice please | pass |  |
<!-- evals end -->

The first run passed 24 of 26. Both failures were real bugs, explained in
[ARCHITECTURE.md](ARCHITECTURE.md#what-the-first-eval-run-found). Testing by hand then found one more that the
evals had missed, so we made the grading stricter. The table above is a full rerun after all of that.

Good to know when reading the score:

- Some requests can't be met. Delhi and Pune have no biryani in the dataset, for example. Those pass only
  if Genie says so and doesn't order something else.
- For the same reason, "10 paneer biryanis" (Pune) never reaches ₹2,000. That rule is covered by
  `tests/test_orders.py` and `tests/test_mcp.py` instead.
- The model can vary between runs, and some of the 26 requests repeat with different users and cities.

Full conversations are in `evals/results.json`.

## Run it yourself

Needs Python 3.14.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
echo 'GEMINI_API_KEY="your key"' > .env    # free from aistudio.google.com
python seed.py                             # loads the dataset
fastapi dev main.py                        # http://127.0.0.1:8000
```

Without `DATABASE_URL` it uses a local SQLite file. Set `DATABASE_URL` in `.env` to use Postgres.

```bash
python -m pytest                    # all tests, on a temporary SQLite file
TEST_POSTGRES=1 python -m pytest    # the same tests on your Postgres
```

## Limits and assumptions

- **Closed restaurants:** `is_open` in the dataset decides. `open_hours` is only shown.
- **Delivery time:** prep time plus straight-line distance × 1.3 at 25 km/h. Without coordinates,
  the user is placed at the city centre.
- **One restaurant per order, and no delivery fee.**
- **Order status is sped up:** delivered after 4 minutes. Cancelling works for the first minute.
- **Allergies we have no data for are refused, not guessed.** Fish, for example, isn't labelled in the dataset.
- **Voice** needs a browser with speech recognition, such as Chrome.
