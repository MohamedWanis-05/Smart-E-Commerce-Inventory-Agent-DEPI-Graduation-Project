# 🛒 Smart E-Commerce & Inventory Agent

An end-to-end **Agentic AI** solution built for modern e-commerce brands. This system leverages multi-agent workflows, Retrieval-Augmented Generation (RAG), and structured JSON schema validation to automate inventory monitoring, streamline marketing copy creation, and deliver multi-modal customer support.

---

## ✨ Key Features

* **📦 Inventory & Sales Agent:** Monitors stock levels, analyzes sales patterns, and triggers automated reorder alerts using tool-calling capabilities.
* **✍️ Generative Marketing Agent:** Generates tailored product descriptions, social media captions, and ad copy aligned with custom brand identity guidelines.
* **💬 Multi-modal Customer Assistant:** Answers customer queries regarding sizes, specifications, and store policies using hybrid RAG and visual product context.
* **🛡️ Structured & Reliable Outputs:** Employs strict Pydantic/JSON schemas to ensure seamless integration with database APIs and merchant dashboards.

---

## 🛠️ Tech Stack

* **Frameworks:** LangGraph / CrewAI, LangChain
* **LLMs:** OpenAI GPT-4o / Claude 3.5 Sonnet
* **Vector DB:** Qdrant / Pinecone
* **Validation:** Pydantic (Structured Outputs)
* **Frontend:** Streamlit / Next.js
* **Backend:** Python 3.11+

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
