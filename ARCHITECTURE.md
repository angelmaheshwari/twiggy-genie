# Architecture

```mermaid
flowchart LR
    Browser["Genie website"] -->|chat, cart| API["FastAPI app"]
    API --> Agent["Genie agent<br/>agent.py"]
    Agent <-->|which tool next?| LLM["Gemini Flash-Lite"]
    Agent -->|MCP + user's token| MCP["MCP server<br/>mcp_server.py"]
    Other["Claude, Cursor,<br/>MCP Inspector"] -->|MCP + user's token| MCP
    MCP --> Shop["Shop and rules<br/>orders.py, catalog.py, rules.py"]
    API --> Shop
    Shop --> DB[("Postgres")]
```

Everything runs as one web service, so there is one thing to deploy and one link.

| File | Job |
|---|---|
| `rules.py` | Decides whether a dish is safe for a user. The only place that does. |
| `catalog.py` | Search, menus, delivery time |
| `orders.py` | Cart, preview, placing, status, cancelling |
| `accounts.py` | Passwords, profiles, tokens |
| `mcp_server.py` | The tools, their input and output types, and the token check |
| `agent.py` | The loop between the model and the tools, plus the "real yes" check |
| `db.py`, `seed.py` | Tables, connections, loading the dataset |
| `main.py`, `static/index.html` | Web addresses and the chat page |

## Data model

```mermaid
erDiagram
    restaurants ||--o{ dishes : serves
    users ||--o{ tokens : "logs in with"
    users ||--o{ cart_items : has
    dishes ||--o{ cart_items : "is in"
    users ||--o{ confirmations : "is shown"
    users ||--o{ orders : places
    restaurants ||--o{ orders : receives
    orders ||--|{ order_items : contains
    users ||--o| chats : has
```

| Table | What it holds | Worth knowing |
|---|---|---|
| `restaurants`, `dishes` | The dataset | Descriptions are stored but never sent to a model |
| `users` | Login and profile: diet, allergens, budget, city, address | Password is a salted scrypt hash |
| `tokens` | Who a bearer token belongs to, and when it expires | Only a hash of the token |
| `cart_items` | One row per user and dish | Prices always come from `dishes`, never from the caller |
| `confirmations` | A copy of each preview, its expiry, and whether it was used | This is what `place_order` checks |
| `orders`, `order_items` | Placed orders | Names and prices are copied, so old orders never change |
| `chats` | Each user's conversation with Genie | Saved as JSON, and the model's memory between messages |

## The main idea: the model suggests, the code decides

A prompt is a request, and a model can ignore it, misread it or be tricked. So the prompt makes
Genie pleasant to use, but every rule that protects the user is ordinary code.

| Risk | What stops it |
|---|---|
| Dish with the user's allergen, or outside their diet | `rules.dish_problems` runs when searching, adding, previewing **and** placing |
| Order the user never approved | `place_order` needs a confirmation id. Genie also checks the user's own words for a yes |
| Hidden instructions in restaurant descriptions | Descriptions are never sent to any model or client |
| Expensive surprise | Above ₹2,000, or over budget, `place_order` refuses until the user agrees a second time |
| Going over a limit the user stated ("under ₹200") | `order_limit` reads the amount from the user's message, and a preview above it is refused |
| The model carrying on after showing a preview | After a preview, Genie's model can only talk. It gets no more tools until the user replies |
| A model removing an allergy | There is no tool for it. `add_allergy` can only make the profile stricter |
| Reaching someone else's cart or order | Every query includes the user id, which comes from the token and never from the model |

## Why the confirmation id lives in code

`preview_order` saves exactly what the user was shown and returns a random id. `place_order` works
only if that id:

1. belongs to this user,
2. is less than 10 minutes old,
3. hasn't been used, and
4. still matches the cart, prices, address and delivery time.

The id is marked as used in the same database transaction that creates the order, so clicking twice
makes one order. This protects users of any assistant, including ones whose prompts we don't control.

An id proves that a preview happened, but not that a person saw it: an assistant could call preview
and place back to back. For Genie, `order_problem` in `agent.py` closes that gap. The preview must
come from an earlier message, and the user's latest message must clearly say yes. "Yes, but make it
two" doesn't count.

## When Genie asks and when it acts

- **Acts** if there is anything to search with: a dish, cuisine, price, time or kind of meal.
  Mistakes are cheap here, because nothing is ordered without a preview.
- **Asks one question** if there is nothing to search with ("something nice"), or if the user refers
  to something that isn't there ("make it two" with an empty cart).

This choice is in the prompt, because it is about helpfulness. If the model gets it wrong, the user
is mildly annoyed but not harmed.

## Trade-offs

| Choice | What we gain | What it costs |
|---|---|---|
| Rules in code | Works for every AI client, and can be tested | More code than a longer prompt |
| A small, free model | No cost, quick replies | Makes more mistakes, so the code has to catch them |
| One web service for everything | One thing to deploy, one link | The parts can't be scaled separately |
| Free hosting | No cost | It sleeps when idle, so a scheduled ping keeps it awake |
| Search filters in Python, not SQL | One safety function used everywhere | Loads a whole city's menu each time. Fine for 3,000 dishes, not for millions |
| Status calculated from time | No background job, survives restarts | It can't react to real events, such as a delay |

## Other choices

- **Descriptions are removed, not filtered.** Filtering needs a guess about what an attack looks like.
  We build what the model sees from structured fields, so there is nothing to guess.
- **Genie is a real MCP client.** It connects to `/mcp` like Claude would, so it tests the same path.
- **The MCP server is stateless.** Each request carries its own token, so restarts lose nothing.
- **Order status is calculated, not stored.** It comes from the time since ordering, so no background
  job is needed and it stays right after a restart.
- **Passwords** are hashed with scrypt and a random salt. **Tokens** are stored only as hashes.
- **Two models.** If one is out of free requests, Genie switches to the other.
- **One loop, no agent framework.** It is short enough to read and explain in full.

## What the first eval run found

The first run passed 24 of 26 with no constraint violations. Both failures were "chicken biryani for two".

- **#22: the user could never order.** The food cost ₹572 with a ₹500 budget, so it needed a second yes.
  The model set `accept_warnings` on the first yes. Our check refused, but its message didn't contain the
  words the next check looks for, so the second yes was refused too, in a loop. Now that refusal counts as
  the first ask, and the model must talk to the user after it instead of retrying. Two guardrails were each
  right alone and wrong together, which only an end-to-end test could show.
- **#15: a dish nobody asked for.** Delhi has no biryani. Genie said so, but put Butter Chicken in the cart
  before the user agreed. Search results now tell the model to suggest an alternative and wait.

Testing by hand found a third problem the evals had missed: a ₹187 order with no warning needed two yeses. The
model claimed a warning had been accepted, and `order_problem` believed it instead of reading the preview. It now
reads the preview, and the evals fail Genie if it asks twice without a reason.

## With more time

- Real addresses turned into coordinates, instead of the city centre.
- A rate limit on sign-up and on test tokens.
- OAuth for the MCP server, so assistants can connect without copying a token.
