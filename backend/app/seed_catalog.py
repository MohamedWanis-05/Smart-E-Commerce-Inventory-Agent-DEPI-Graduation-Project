"""Index the storefront demo catalog in a dedicated Qdrant collection."""

import json
import os
from pathlib import Path

from qdrant_client import models

from .agents.sales import create_embeddings, create_qdrant_client


def seed(client, embeddings, collection):
    catalog = Path(__file__).resolve().parents[2] / "src" / "catalog.json"
    rows = json.loads(catalog.read_text(encoding="utf-8"))
    vectors = embeddings.embed_documents([
        f"{row['name']} ({row['category']}): {row['description']}" for row in rows
    ])
    if client.collection_exists(collection):
        size = client.get_collection(collection).config.params.vectors.size
        if size != len(vectors[0]):
            # The embedding model changed (e.g. OpenAI -> Gemini): rebuild the demo index.
            client.delete_collection(collection)
    if not client.collection_exists(collection):
        client.create_collection(
            collection,
            vectors_config=models.VectorParams(size=len(vectors[0]), distance=models.Distance.COSINE),
        )
    points = []
    for row, vector in zip(rows, vectors, strict=True):
        payload = {key: row[key] for key in (
            "name", "category", "description", "price", "currency", "is_active", "in_stock",
        )}
        payload["id"] = row["catalogId"]
        points.append(models.PointStruct(id=payload["id"], vector=vector, payload=payload))
    client.upsert(collection, points, wait=True)
    return len(points)


if __name__ == "__main__":
    from .core.config import get_settings
    get_settings()   # load .env
    collection = os.getenv("SALES_QDRANT_COLLECTION", "")
    if collection != "sales_demo":
        raise SystemExit("Set SALES_QDRANT_COLLECTION=sales_demo to seed the demo catalog.")
    client = create_qdrant_client()
    try:
        count = seed(client, create_embeddings(), collection)
        print(f"Indexed {count} demo products in {collection}")
    finally:
        client.close()
