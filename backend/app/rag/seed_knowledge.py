"""
Index the store policies (backend/app/knowledge/policies/*.md) in Qdrant.

    python -m backend.app.rag.seed_knowledge

Needs an LLM API key for embeddings (OPENAI_API_KEY, or GEMINI_API_KEY with
LLM_PROVIDER=gemini) and a Qdrant server (docker compose up -d)
or SALES_QDRANT_PATH for embedded Qdrant. Re-run after editing the policies.
"""
import os

from ..agents.sales import create_embeddings, create_qdrant_client
from .knowledge_base import DEFAULT_COLLECTION, seed


def main() -> None:
    from ..core.config import get_settings
    get_settings()   # load .env
    collection = os.getenv("KNOWLEDGE_QDRANT_COLLECTION", DEFAULT_COLLECTION)
    client = create_qdrant_client()
    try:
        count = seed(client, create_embeddings(), collection)
        print(f"Indexed {count} policy sections in Qdrant collection {collection!r}")
    finally:
        client.close()


if __name__ == "__main__":
    main()
