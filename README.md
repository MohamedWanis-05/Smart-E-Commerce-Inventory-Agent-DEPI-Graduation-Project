# 🛒 Smart E-Commerce & Inventory Agent

An end-to-end **Agentic AI** e-commerce platform. A multi-agent system built
with LangGraph helps customers find products and get support, and keeps the
store's inventory healthy. It uses Retrieval-Augmented Generation (RAG),
tool calling and structured outputs validated with Pydantic.

Documentation: [architecture](docs/architecture.md) · [API reference](docs/api.md)

---

## ✨ Key Features

* **🧭 Supervisor Agent:** Reads each customer message and routes it to the right agent.
* **🛍️ Sales Agent:** Recommends products from the catalog using semantic search (RAG over Qdrant).
* **💬 Support Agent:** Answers order-status, FAQ and returns questions, and opens return requests.
* **📦 Inventory Agent:** Monitors stock and sales velocity, raises low-stock alerts and drafts purchase orders.
* **✅ Human-in-the-loop:** Agent-created purchase orders start as `pending_approval`; only an admin can approve or reject them.
* **🛡️ Guardrails:** Rejects off-topic requests, prompt-injection attempts and access to other customers' orders.

---

## 🛠️ Tech Stack

* **Agents:** LangGraph, LangChain
* **LLM:** OpenAI, Groq or Gemini (chosen with `LLM_PROVIDER`)
* **Vector DB:** Qdrant
* **Database:** PostgreSQL 16, SQLAlchemy 2, Alembic
* **Backend:** Python 3.11+, FastAPI, Pydantic
* **Frontend:** React 19 / Vite 8
* **Infrastructure:** Docker Compose

## Sales Agent

The sales component requires Python 3.11 or newer. Set `OPENAI_API_KEY` in
your environment and point it at a populated Qdrant catalog.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:SALES_QDRANT_URL = "http://localhost:6333"
$env:SALES_QDRANT_COLLECTION = "products"
.\.venv\Scripts\python.exe -m backend.app.agents.sales_cli "عايز سماعة مريحة للمكالمات تحت ٣٠٠٠ جنيه مصري"
```

The factory defaults to `gpt-4o-mini` and `text-embedding-3-small`. Override
them with `SALES_MODEL` and `SALES_EMBEDDING_MODEL`. Set `QDRANT_API_KEY`
when the Qdrant server requires authentication.

### Integration contract

- **Catalog and RAG**. Index product name, description and features with the
  configured embedding model in an unnamed cosine vector. Include payload keys
  `id` (integer PostgreSQL product ID), `name`, `description`, `category`,
  `price` (number), `currency` (ISO code), `is_active` and `in_stock`
  (booleans), plus optional `image_url`. Refresh availability when stock changes.
  This adapter uses dense vector search. To integrate a team-owned hybrid
  retriever, pass a catalog with `search(query, intent) -> list[Product]`
  to `build_sales_agent`.
- **Supervisor and backend**. Create one graph with
  `backend.app.agents.sales.create_sales_agent()` and invoke it with
  `{"message": "...", "history": ["Customer: ...", "Assistant: ..."]}`.
  History is optional and ordered oldest first. The graph returns `agent`,
  `reply`, and up to three `products` with their IDs, catalog fields and reasons.
  The supervisor owns cross-agent routing and the API owns session IDs.
- **Acceptance checks**. Verify a budget-limited search, a follow-up refining
  earlier preferences, an empty result set, an ambiguous request and a return
  request. Verify that product IDs match the indexed catalog and that inactive,
  out-of-stock and over-budget items are excluded.

Run the local regression suite with
`python -m unittest discover -s tests -v`. It uses in-memory Qdrant and mocked
model responses, so it needs no API credentials.

## Database (PostgreSQL)

Requires Docker Desktop. From the repository root:

```powershell
copy .env.example .env
docker compose up -d                                   # PostgreSQL 16 + Qdrant
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m alembic upgrade head     # create / update the tables
.\.venv\Scripts\python.exe -m backend.app.db.seed      # demo catalog, sales history, accounts
```

Reseed with `python -m backend.app.db.seed --reset`. After changing a model in
`backend/app/models/`, create a migration with
`alembic revision --autogenerate -m "describe the change"`, review it, then run
`alembic upgrade head`. Migrations, not `schema.sql`, are the source of truth.

| Path | Contents |
|------|----------|
| `backend/app/core/config.py` | Settings (`DATABASE_URL`, `.env` loading) |
| `backend/app/db/session.py` | Engine, `session_scope()`, FastAPI `get_db()` |
| `backend/app/models/` | SQLAlchemy models for every Blueprint table |
| `backend/app/db/migrations/` | Alembic migrations |
| `backend/app/db/seed.py` | Demo data from `src/catalog.json` |
| `backend/app/db/inventory_port.py` | `PostgresInventoryPort` for the Inventory Agent |

Additions to the Blueprint schema, required by the Inventory Agent:
`inventory.quantity_reserved`, `products.currency`, `supplier_products`
(lead time, pack size, unit cost, preferred supplier) and `stock_alerts`.
Daily sales come from `inventory_transactions` rows with `reason = 'sale'`.

Run the Inventory Agent once against the database (without `OPENAI_API_KEY`
it uses the deterministic rules path):

```powershell
.\.venv\Scripts\python.exe -c "from backend.app.agents.inventory.service import run_inventory_review_sync as r; print(r().summary)"
```

Database and API tests run only when `TEST_DATABASE_URL` points at an empty,
disposable database (its data is wiped); see `tests/test_db.py` and
`tests/test_api.py`:

```powershell
docker exec souq-postgres createdb -U souq souq_test
$env:TEST_DATABASE_URL = "postgresql+psycopg://souq:souq_dev_password@localhost:5432/souq_test"
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

## Backend API

One FastAPI app serves everything. After the database steps above:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --port 8000
```

Open http://127.0.0.1:8000/docs to try every endpoint. Click **Authorize** and
paste the `access_token` from `POST /api/v1/auth/login`.

Demo accounts created by the seed:

| Email | Password | Role |
|-------|----------|------|
| `admin@souq.local` | `admin12345` | admin |
| `customer@souq.local` | `customer12345` | customer |

All routes are under `/api/v1` (Blueprint section 7):

| Area | Endpoints |
|------|-----------|
| Auth | `POST /auth/register`, `POST /auth/login`, `GET /auth/me` |
| Catalog | `GET /products` (`q`, `category`, `min_price`, `max_price`, `in_stock`, `limit`, `offset`), `GET /products/{id}`, `GET /categories` |
| Cart | `GET /cart`, `POST /cart/items`, `PATCH /cart/items/{id}`, `DELETE /cart/items/{id}` |
| Orders | `POST /orders` (from the cart), `GET /orders`, `GET /orders/{id}`, `POST /orders/{id}/cancel` |
| Returns | `POST /returns`, `GET /returns` |
| Chat (Supervisor) | `POST /chat`, `GET /chat/sessions`, `GET /chat/sessions/{id}/messages` |
| Support chat | `POST /support/chat` (signed in; order status, returns, store policies) |
| Admin: catalog | `POST /products`, `PATCH /products/{id}` |
| Admin: orders | `GET /admin/orders`, `PATCH /admin/orders/{id}/status`, `GET /admin/returns`, `PATCH /admin/returns/{id}` |
| Admin: inventory | `GET /inventory`, `POST /inventory/{product_id}/adjust`, `GET /inventory/alerts`, `POST /inventory/alerts/{id}/resolve` |
| Admin: agent | `POST /inventory/review` (runs the Inventory Agent now; `?wait=true` waits for the report), `GET /inventory/review` |
| Admin: purchase orders | `GET /purchase-orders?status=pending_approval`, `GET /purchase-orders/{id}`, `POST /purchase-orders/{id}/approve`, `/reject`, `/mark-ordered`, `/receive` |

Business rules worth knowing:

* Placing an order locks the stock rows, so two customers cannot buy the same
  last unit. Stock is deducted at checkout; cancelling puts it back.
* Order status: `pending -> confirmed -> processing -> shipped -> delivered`.
  Customers can cancel while `pending` or `confirmed`.
* Purchase orders from the agent start as `pending_approval`. Only an admin
  approves or rejects them. Receiving a PO adds the stock and closes the
  product's open alerts.
* The Inventory Agent also runs every `INVENTORY_INTERVAL_MINUTES` (default 60)
  inside the API process. Set `INVENTORY_ENABLED=false` to turn it off.
* Set `JWT_SECRET` in `.env` to a long random value outside local development.

## Choosing the LLM provider (OpenAI, Groq or Gemini)

All agents get their models from `backend/app/core/llm.py`, so `.env` switches
the whole system:

| `LLM_PROVIDER` | Key in `.env` | Chat model | Embeddings | Cost |
|----------------|---------------|------------|------------|------|
| `openai` (default) | `OPENAI_API_KEY` | gpt-4o-mini | text-embedding-3-small | paid credits |
| `groq` | `GROQ_API_KEY` | openai/gpt-oss-120b | none of its own: uses Gemini's | free tier (rate limited) |
| `gemini` | `GEMINI_API_KEY` | gemini-2.5-flash | gemini-embedding-001 | free tier (rate limited) |

Embeddings (semantic product and policy search in Qdrant) come from the chat
provider when it has them, otherwise from Gemini when `GEMINI_API_KEY` is set.
Force one with `EMBEDDING_PROVIDER=openai` or `gemini`. Without any embedding
provider, the Sales Agent and the policy search use their local keyword modes.

Recommended free setup, Groq for chat and Gemini for embeddings:

1. Create keys at https://console.groq.com/keys and https://aistudio.google.com/apikey
2. In `.env` (each key once):
   ```
   LLM_PROVIDER=groq
   GROQ_API_KEY=...
   GEMINI_API_KEY=...
   ```
3. Build the Qdrant indexes (again whenever the embedding model changes):
   ```powershell
   .\.venv\Scripts\python.exe -m backend.app.seed_catalog
   .\.venv\Scripts\python.exe -m backend.app.rag.seed_knowledge
   ```
4. Restart the API and check the first log lines, for example
   `LLM provider: groq chat=openai/gpt-oss-120b key=set | embeddings=gemini/gemini-embedding-001 key=set`
   and `agent modes: supervisor=llm sales=llm support=llm knowledge=qdrant inventory=llm`.

Optional overrides: `LLM_MODEL` (chat model for every agent), per-agent
`SALES_MODEL`, `SUPPORT_MODEL`, `SUPERVISOR_MODEL`, `INVENTORY_MODEL`,
`EMBEDDING_MODEL`, and `LLM_BASE_URL` / `LLM_API_KEY` for another
OpenAI-compatible chat provider. Structured outputs use function calling
outside OpenAI. Free tiers limit requests per minute: a full Inventory Agent
review calls the model for every product, so it can hit the limit; wait a
minute and run it again.

## Supervisor, guardrails and chat history

`POST /api/v1/chat` is the one chat endpoint for the storefront (FR-1). The
Supervisor (a LangGraph graph) checks the message, picks one agent and
returns its reply:

```json
POST /api/v1/chat
{"message": "I need noise-cancelling headphones under $200", "session_id": null}

{"session_id": "...", "agent": "sales", "reply": "...", "products": [...],
 "orders": [], "returns": [], "sources": [], "inventory": [], "guardrail": []}
```

Send the returned `session_id` with the next message to continue the
conversation. Signing in is optional: product questions work without it,
order and return questions need it.

| Route | When | Agent |
|-------|------|-------|
| `sales` | finding or comparing products | Sales Agent |
| `support` | orders, returns, shipping, payment, warranty, account | Support Agent (signed out: policy answers and a request to sign in) |
| `inventory` | stock levels, low stock, purchase orders; **admins only**, read-only | stock summary from the database |
| `greeting` / `off_topic` | hello / not about the store | short reply / polite refusal |

With `OPENAI_API_KEY` the route is chosen by an LLM (`SUPERVISOR_MODEL`,
default gpt-4o-mini); without it, or with `SUPERVISOR_MODE=local`, keyword
rules in English and Egyptian Arabic decide. If the LLM call fails, the rules
take over.

**Guardrails (FR-8)**, in `backend/app/agents/guardrails.py`:

* Card numbers (Luhn-valid) are masked before any agent or the database sees
  them, and the customer is told not to share them.
* Prompt-injection attempts and clearly off-topic requests are refused
  without calling an agent.
* Replies are checked on the way out: card numbers masked, very long replies
  cut, internal instructions never echoed.
* Agent-level limits stay in place: tools are bound to the signed-in user,
  tool rounds are capped, and purchase orders wait for an admin.

The `guardrail` list in the response shows which checks fired.

**Chat history (FR-7)** is saved in `chat_sessions` and `chat_messages`
(with the agent that answered and the product / order ids it used). The last
8 messages are passed to the agents as context. A signed-in user's sessions
are visible only to that user: `GET /chat/sessions` lists them.

At startup the API logs which mode every agent runs in, for example
`agent modes: supervisor=llm sales=llm support=llm knowledge=qdrant inventory=llm`.

## Support Agent

`POST /api/v1/support/chat` answers a signed-in customer's questions about
their orders, returns and the store policies (FR-3). Body:
`{"message": "Where is order 12?", "history": []}`. The reply includes the
orders and return requests it looked at and the policy sections it used:

```json
{"agent": "support", "reply": "...", "orders": [...], "returns": [...], "sources": [...]}
```

* **Tools:** `list_my_orders`, `get_order_status`, `search_policies`,
  `create_return_request`, `list_my_returns`. All are bound to the signed-in
  customer, so another customer's order is simply "not found".
* **Returns** go through the same rules as `POST /returns`: delivered orders,
  within 30 days, one open request per order.
* **With `OPENAI_API_KEY`** a LangGraph tool-calling loop picks the tools
  (`SUPPORT_MODEL`, default gpt-4o-mini; at most 5 tool rounds).
* **Without a key** (or `SUPPORT_MODE=local`) keyword rules answer in English
  or Egyptian Arabic, for example "فين الاوردر رقم 12" or "عايز ارجع طلب 12".

## Store knowledge base (RAG)

The Support Agent answers policy questions from the markdown files in
`backend/app/knowledge/policies/` (shipping, returns, orders and payment,
warranty and account). Each `## ` section is one searchable chunk; the
`<!-- keywords: ... -->` line under it adds search terms, including Egyptian
Arabic phrasings. Edit these files to change what the assistant says.

Two search backends share one interface:

* **Qdrant (semantic)**, used when `OPENAI_API_KEY` is set and the collection
  exists. Index it after `docker compose up -d`, and again after editing the
  policies:

  ```powershell
  .\.venv\Scripts\python.exe -m backend.app.rag.seed_knowledge
  ```

* **Local keyword search**, used with no API key, when Qdrant is unreachable,
  or with `KNOWLEDGE_MODE=local`. No setup needed.

The demo catalog in `src/catalog.json` has 30 products across Audio, Tech,
Outdoors and Home. The database seed, the Qdrant product index and the
storefront all read it, so product IDs match everywhere.

## React frontend

The storefront (`src/`) is a React + Vite app on top of the API. Everything a
customer or admin sees comes from the backend: products and live stock,
accounts, cart, orders, returns, the chat (Supervisor) and the shop dashboard.

| Screen | What it does | API |
|--------|--------------|-----|
| Shop | Live catalog and stock; search, categories, sorting; sold-out items cannot be added | `GET /products` |
| Bag | Works signed out (kept in the browser) and moves into the account on sign-in; checkout needs an account and reduces stock | `/cart`, `POST /orders` |
| Orders | The signed-in customer's orders with tracking steps, cancel (pending/confirmed), ask in chat, start a return | `/orders`, `/returns` |
| Chat | One conversation with the Supervisor; shows which agent answered, product and order cards, policy sources; the conversation is restored after a reload | `/chat`, `/chat/sessions/{id}/messages` |
| Sign in | Real login and registration (JWT kept in `localStorage`) | `/auth/*` |
| For your shop (admins) | Stock metrics, Run stock check (Inventory Agent), purchase orders to approve / reject / mark ordered / receive, open orders to move along, return requests | `/inventory*`, `/purchase-orders*`, `/admin/*` |

Product artwork, colours and ratings are design data in `src/catalog.json`,
matched to database products by id. `src/api.js` is the only file that calls
the backend; each screen is in `src/pages/`.

### Run it

Start the database and the API first (see **Database** and **Backend API**),
then in a second terminal:

```sh
npm ci
npm run dev
```

Open `http://localhost:5173`. Vite forwards every `/api` request to the API on
port 8000. Sign in with `customer@souq.local` / `customer12345`, or with
`admin@souq.local` / `admin12345` to open the dashboard. Without an LLM key
the agents run in their local modes, so the whole demo works offline.

For production, `npm run build` writes the static files to `dist/`; serve them
behind a web server that forwards `/api` to the FastAPI app.

### End-to-end tests

`tests/e2e/test_storefront.py` drives a real browser through the three demo
scenarios: a guest's bag moving into the account and an order reducing stock;
the assistant finding products, tracking an order and opening a return; and
the Inventory Agent drafting a purchase order that the admin approves and
receives. With the API (`INVENTORY_ENABLED=false`) and Vite running on a
freshly seeded database:

```powershell
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m backend.app.db.seed --reset
$env:E2E_BASE_URL = "http://127.0.0.1:5173"
.\.venv\Scripts\python.exe -m unittest tests.e2e.test_storefront -v
```

