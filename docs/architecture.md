# Architecture

Smart E-Commerce & Inventory Agent is an online store whose customer service
and stock management are handled by AI agents. A customer shops, orders and
asks questions in one chat; the shop owner gets purchase orders drafted for
them and only has to approve them.

## Overview

```mermaid
flowchart LR
    subgraph Browser
        UI[React storefront<br/>Shop · Bag · Orders · Chat · Dashboard]
    end

    subgraph API[FastAPI backend /api/v1]
        REST[REST endpoints<br/>auth · products · cart · orders · returns · admin]
        CHAT[POST /chat]
        SUP[Supervisor]
        GR[Guardrails]
        SALES[Sales Agent]
        SUPPORT[Support Agent]
        INV[Inventory Agent]
        JOB[APScheduler job<br/>every 60 min]
    end

    PG[(PostgreSQL 16)]
    QD[(Qdrant<br/>products + policies)]
    LLM[[LLM provider<br/>OpenAI · Groq · Gemini]]

    UI -- JSON + JWT --> REST
    UI --> CHAT --> GR --> SUP
    SUP --> SALES & SUPPORT & INV
    SALES --> QD
    SUPPORT --> QD
    SUPPORT --> PG
    INV --> PG
    JOB --> INV
    REST --> PG
    SUP & SALES & SUPPORT & INV -.-> LLM
```

| Layer | Technology | Folder |
|-------|------------|--------|
| Frontend | React 19, Vite | `src/` |
| API | FastAPI, Pydantic, JWT (PyJWT), PBKDF2 passwords | `backend/app/api/` |
| Business logic | Plain Python services, one per area | `backend/app/services/` |
| Data | SQLAlchemy 2, Alembic migrations, PostgreSQL 16 | `backend/app/models/`, `backend/app/db/` |
| Agents | LangGraph, LangChain chat models | `backend/app/agents/` |
| Retrieval (RAG) | Qdrant vector store, provider embeddings | `backend/app/rag/`, `backend/app/knowledge/` |
| Scheduling | APScheduler inside the API process | `backend/app/jobs/` |
| Local services | Docker Compose (PostgreSQL, Qdrant) | `docker-compose.yml` |

## Request flow

**Shopping (no AI involved).** The React app calls the REST endpoints through
`src/api.js`. Vite forwards `/api` to the API on port 8000. Signing in returns
a JWT that the browser sends as `Authorization: Bearer …`. Placing an order
locks the stock rows (`SELECT … FOR UPDATE`), checks availability, writes the
order and an `inventory_transactions` row per item, and empties the cart in one
database transaction, so two customers can never buy the last unit twice.

**Chat.** Every chat message goes to `POST /api/v1/chat`:

1. **Input guardrail** masks card numbers (Luhn check) and refuses prompt
   injection and off-topic requests before any model sees the text.
2. **Supervisor** (LangGraph) classifies the message: `sales`, `support`,
   `inventory` (admins only), `greeting` or `off_topic`. It uses the LLM with
   structured output, and falls back to keyword rules if the model fails.
3. The chosen **agent** answers (see below).
4. **Output guardrail** checks the reply (masks card numbers, blocks leaked
   internal instructions, caps the length) before it is returned.
5. Both messages are saved to `chat_sessions` / `chat_messages`; the reply
   carries the agent name plus structured cards (`products`, `orders`,
   `returns`, `sources`, `inventory`) that the storefront renders.

## Agents

| Agent | Shown in the storefront as | Job | Tools / data |
|-------|----------------------------|-----|--------------|
| Supervisor | Concierge | Routes each message and handles greetings and refusals | LLM router, rules fallback |
| Sales | Finder | Product questions, recommendations within a budget, comparisons | Semantic search over products in Qdrant, live stock from PostgreSQL |
| Support | Helper | Order tracking, cancellations, returns, store policies | Tool-calling loop: `list_my_orders`, `get_order_status`, `list_my_returns`, `create_return_request`, `search_policies` (RAG). Tools are bound to the signed-in user, so a customer can never read another customer's orders |
| Inventory | Keeper | Watches stock and drafts purchase orders | Sales velocity, days of cover, supplier lead time, reorder points |

**Inventory Agent cycle.** Every hour (or when the admin clicks *Run stock
check*) the agent reads stock levels and recent sales, raises `stock_alerts`
for products that will run out, and drafts a purchase order to the product's
supplier. A drafted PO always starts as `pending_approval`; the agent cannot
approve, order or receive anything. That is the human-in-the-loop step:

```mermaid
stateDiagram-v2
    [*] --> pending_approval: Inventory Agent drafts
    pending_approval --> approved: admin approves
    pending_approval --> cancelled: admin rejects
    approved --> ordered: sent to supplier
    approved --> cancelled
    ordered --> received: goods arrived (stock increases, alert resolved)
    approved --> received
```

Each agent has a deterministic local mode (keyword search, rule-based routing,
rule-based stock review). It is used when no LLM key is set or the model call
fails, so the demo and the test suite run offline.

## Order and return lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> confirmed
    pending --> cancelled
    confirmed --> processing
    confirmed --> cancelled
    processing --> shipped
    processing --> cancelled
    shipped --> delivered
    delivered --> returned: return completed
```

Customers can cancel while an order is `pending` or `confirmed`; cancelling
puts the stock back. A return can be requested for a delivered order within
30 days (the same window as `knowledge/policies/returns.md`), and goes
`requested → approved → completed` (or `rejected`). Completing it marks the
order `returned` and restocks the items.

## Data model

```mermaid
erDiagram
    users ||--o{ orders : places
    users ||--|| carts : has
    carts ||--o{ cart_items : contains
    orders ||--o{ order_items : contains
    orders ||--o{ return_requests : "may have"
    categories ||--o{ products : groups
    products ||--|| inventory : "stock row"
    products ||--o{ inventory_transactions : "stock history"
    products ||--o{ stock_alerts : raises
    suppliers ||--o{ supplier_products : offers
    suppliers ||--o{ purchase_orders : receives
    purchase_orders ||--o{ purchase_order_items : contains
    users ||--o{ chat_sessions : opens
    chat_sessions ||--o{ chat_messages : contains
```

`inventory` keeps `quantity_on_hand`, `quantity_reserved`, `reorder_point` and
`reorder_quantity`. Every change (sale, cancellation, return, received PO,
manual adjustment) is written to `inventory_transactions`, which is also the
sales history the Inventory Agent reads.

## Knowledge base (RAG)

Store policies live as Markdown in `backend/app/knowledge/policies/`
(shipping, returns, orders and payment, warranty and account).
`python -m backend.app.rag.seed_knowledge` splits them by heading, embeds the
chunks and stores them in Qdrant next to the product vectors. The Support
Agent retrieves the closest chunks and must answer only from them; the reply
lists the chunks it used as `sources`.

## Security

- Passwords: PBKDF2-SHA256, 390,000 iterations. Sessions: signed JWT, 24 h.
- Roles: `customer` and `admin`; every admin route depends on `require_admin`.
- Agents get tools scoped to the current user and never see the database
  directly. Purchase orders need an admin to move past `pending_approval`.
- Guardrails run on every chat input and output.
- Secrets (`JWT_SECRET`, LLM keys) come only from the environment or `.env`,
  which is git-ignored. The app refuses model names that look like pasted
  keys, and never logs keys.

## LLM providers

`backend/app/core/llm.py` builds every chat and embedding model.
`LLM_PROVIDER` selects OpenAI, Groq or Gemini; each agent can override its model
(`SALES_MODEL`, `SUPPORT_MODEL`, `SUPERVISOR_MODEL`, `INVENTORY_MODEL`).
Embeddings can come from a different provider (`EMBEDDING_PROVIDER`), which is
how the team runs Groq for chat with Gemini embeddings. Changing the embedding
model means re-seeding Qdrant.

## Testing

| Suite | What it covers | Command |
|-------|----------------|---------|
| Unit and API tests (`tests/`) | Services, endpoints, guardrails, supervisor routing, agents in local mode, against a real PostgreSQL test database | `python -m unittest discover -s tests` with `TEST_DATABASE_URL` set |
| End-to-end (`tests/e2e/`) | Three demo scenarios in a real browser against the running API and storefront | see README, *End-to-end tests* |
