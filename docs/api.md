# API reference

Base URL: `http://127.0.0.1:8000/api/v1`. The interactive version of this page
(Swagger UI, generated from the code) is at `http://127.0.0.1:8000/docs`.

- Requests and responses are JSON. Prices are decimal strings (`"149.99"`).
- **Auth:** call `/auth/login`, then send `Authorization: Bearer <access_token>`.
  🔒 = signed-in user, 🛡️ = admin only.
- **Errors:** `{"detail": "..."}` with `400` invalid request, `401` not signed
  in, `403` not an admin, `404` not found, `409` conflict (not enough stock,
  wrong status, return window over), `422` validation error.

Demo accounts after `python -m backend.app.db.seed`:
`admin@souq.local` / `admin12345` and `customer@souq.local` / `customer12345`.

## Auth

| Method | Path | Body | Returns |
|--------|------|------|---------|
| POST | `/auth/register` | `{email, password (min 8), full_name}` | `TokenResponse` (signed in straight away) |
| POST | `/auth/login` | `{email, password}` | `TokenResponse` |
| GET 🔒 | `/auth/me` | | `User` |

`TokenResponse` = `{access_token, token_type: "bearer", expires_in, user}`;
`User` = `{id, email, full_name, role: "customer" | "admin", created_at}`.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "customer@souq.local", "password": "customer12345"}'
```

## Catalog

| Method | Path | Notes |
|--------|------|-------|
| GET | `/categories` | `[{id, name, slug, description}]` |
| GET | `/products` | Query: `q` (name, description, SKU), `category` (slug or name), `min_price`, `max_price`, `in_stock`, `limit` (1–100, default 20), `offset`. Returns `{items, total, limit, offset}` |
| GET | `/products/{id}` | `Product` |
| POST 🛡️ | `/products` | `{sku, name, price, description?, currency?, image_url?, category_id?, initial_stock?, reorder_point?, reorder_quantity?}` |
| PATCH 🛡️ | `/products/{id}` | Any of `name, description, price, image_url, category_id, is_active` |

`Product` = `{id, sku, name, description, price, currency, image_url, is_active,
category, in_stock, stock_available}`.

## Cart 🔒

| Method | Path | Body |
|--------|------|------|
| GET | `/cart` | |
| POST | `/cart/items` | `{product_id, quantity = 1}`; adding an existing product increases its quantity |
| PATCH | `/cart/items/{item_id}` | `{quantity}` |
| DELETE | `/cart/items/{item_id}` | |

All return the cart: `{id, items: [{id, product_id, name, unit_price, quantity,
line_total, stock_available, image_url}], item_count, subtotal}`. Asking for
more than is in stock returns `409`.

## Orders and returns 🔒

| Method | Path | Body / notes |
|--------|------|--------------|
| POST | `/orders` | `{shipping_address?, notes?}`. Turns the cart into an order, reserves stock, empties the cart. `409` if an item ran out |
| GET | `/orders` | The user's orders, newest first |
| GET | `/orders/{id}` | One of the user's orders |
| POST | `/orders/{id}/cancel` | Only while `pending` or `confirmed`; stock goes back |
| GET | `/returns` | The user's return requests |
| POST | `/returns` | `{order_id, reason?}`. Order must be `delivered`, within 30 days, with no open return |

`Order` = `{id, user_id, status, total_amount, shipping_address, notes,
items: [{product_id, name, quantity, unit_price, line_total}], created_at,
updated_at}`. Order status: `pending → confirmed → processing → shipped →
delivered`, plus `cancelled` and `returned`.

`Return` = `{id, order_id, user_id, reason, status, created_at, updated_at}`;
status `requested → approved → completed`, or `rejected`.

## Chat

| Method | Path | Body / notes |
|--------|------|--------------|
| POST | `/chat` | `{message (1–2000 chars), session_id?}`. Works signed out (products and policies only); signed in it can also use the user's orders and returns, and admins can reach the Inventory Agent |
| GET 🔒 | `/chat/sessions` | `[{id, title, started_at, last_message_at}]` |
| GET 🔒 | `/chat/sessions/{id}/messages` | `[{id, role: "user" \| "assistant", content, agent_name, details, created_at}]` |

Leave `session_id` out to start a conversation and send back the returned one
to continue it. The reply:

```json
{
  "session_id": "3f0c…",
  "agent": "sales",
  "reply": "Here are two headphones under $150 …",
  "products": [{"id": 1, "name": "Wireless Headphones", "price": "149.99", "...": "..."}],
  "orders": [],
  "returns": [],
  "sources": [],
  "inventory": [],
  "guardrail": []
}
```

`agent` is `sales`, `support`, `inventory`, `supervisor` (greetings, unclear
requests) or `guardrail` (refused or cleaned input). `sources` are the policy
chunks a Support answer was based on; `guardrail` lists events such as
`card_number_masked` or `prompt_injection`.

`POST /support/chat` 🔒 (`{message, history?}`) talks to the Support Agent
directly, without the Supervisor or saved history. `POST /api/sales/chat`
(`{message, history?}`, no `/v1`) does the same for the Sales Agent. Both are
kept for testing single agents.

## Admin: orders and returns 🛡️

| Method | Path | Body / notes |
|--------|------|--------------|
| GET | `/admin/orders` | Query `status` |
| PATCH | `/admin/orders/{id}/status` | `{status}`; only the next step in the lifecycle or `cancelled` (before shipping) |
| GET | `/admin/returns` | Query `status` |
| PATCH | `/admin/returns/{id}` | `{status: "approved" \| "rejected" \| "completed"}`; `completed` restocks and marks the order `returned` |

## Admin: inventory and purchase orders 🛡️

| Method | Path | Body / notes |
|--------|------|--------------|
| GET | `/inventory` | Per product: `{product_id, sku, name, quantity_on_hand, quantity_reserved, available, reorder_point, reorder_quantity, is_low, open_alerts, open_purchase_orders, updated_at}` |
| POST | `/inventory/{product_id}/adjust` | `{change (+/-), notes?}`; recorded as an inventory transaction |
| GET | `/inventory/alerts` | Query `status` = `open` (default) or `resolved`; empty for all |
| POST | `/inventory/alerts/{id}/resolve` | `204` |
| POST | `/inventory/review` | Runs the Inventory Agent now. Returns `202` and runs in the background (poll the GET); `?wait=true` waits for the report. `409` if one is already running |
| GET | `/inventory/review` | `{running, last_report}` |
| GET | `/purchase-orders` | Query `status`, e.g. `pending_approval` |
| GET | `/purchase-orders/{id}` | |
| POST | `/purchase-orders/{id}/approve` | `pending_approval → approved` |
| POST | `/purchase-orders/{id}/reject` | `{reason?}`; `pending_approval` or `approved` → `cancelled` |
| POST | `/purchase-orders/{id}/mark-ordered` | `approved → ordered` |
| POST | `/purchase-orders/{id}/receive` | `ordered` (or `approved`) → `received`; stock goes up and the products' open alerts close |

`PurchaseOrder` = `{id, status, supplier_id, supplier_name, total_amount,
created_by (`"agent"` when the Inventory Agent drafted it), notes, items: [{product_id, name,
quantity, unit_cost, line_total}], created_at, approved_by, approved_at,
updated_at}`.

## Other

`GET /health` (no `/api/v1`) returns `{"status": "ok"}`.
