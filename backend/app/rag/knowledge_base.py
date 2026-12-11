"""
knowledge_base.py
=================
RAG over the store's policies and FAQ (Blueprint FR-3, used by the Support Agent).

SOURCE
    backend/app/knowledge/policies/*.md. Each "## " section is one chunk.
    An optional "<!-- keywords: a, b -->" line lists extra search terms,
    including Arabic / Egyptian phrasings, for the local keyword search.

TWO BACKENDS, SAME INTERFACE  .search(query, k) -> list[dict]
    QdrantKnowledgeBase   semantic search (OpenAI embeddings + Qdrant). Used
                          when an API key is set and the collection is seeded.
    LocalKnowledgeBase    keyword scoring in memory. No key, no network; used
                          for demos, tests, and as the fallback.

Seed the Qdrant collection with:  python -m backend.app.rag.seed_knowledge
"""
from __future__ import annotations

import logging
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

log = logging.getLogger("rag.knowledge")

KNOWLEDGE_DIR = Path(__file__).resolve().parents[1] / "knowledge" / "policies"
DEFAULT_COLLECTION = "knowledge"
_KEYWORDS = re.compile(r"<!--\s*keywords:(.*?)-->", re.S | re.I)
_ID_NAMESPACE = uuid.UUID("5f1c0c1e-9a7e-4d0f-8a55-2b8c3f4e6d70")


@dataclass(frozen=True)
class KnowledgeChunk:
    id: str           # stable UUID derived from source + title (Qdrant point id)
    source: str       # file stem, e.g. "returns"
    document: str     # the file's "# " title
    title: str        # the section's "## " title
    text: str
    keywords: tuple[str, ...]

    def to_result(self, score: float) -> dict:
        return {"id": self.id, "source": self.source, "document": self.document,
                "title": self.title, "text": self.text, "score": round(score, 3)}

    def embedding_text(self) -> str:
        return f"{self.document} - {self.title}\n{self.text}"


def load_chunks(directory: Path = KNOWLEDGE_DIR) -> list[KnowledgeChunk]:
    chunks: list[KnowledgeChunk] = []
    for path in sorted(directory.glob("*.md")):
        document, title, lines = path.stem, None, []

        def flush():
            if title is None:
                return
            body = "\n".join(lines)
            keywords = tuple(k.strip() for m in _KEYWORDS.findall(body)
                             for k in m.split(",") if k.strip())
            text = " ".join(_KEYWORDS.sub("", body).split())
            if text:
                chunks.append(KnowledgeChunk(
                    id=str(uuid.uuid5(_ID_NAMESPACE, f"{path.stem}/{title}")),
                    source=path.stem, document=document, title=title, text=text,
                    keywords=keywords))

        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                flush()
                title, lines = line[3:].strip(), []
            elif line.startswith("# "):
                document = line[2:].strip()
            else:
                lines.append(line)
        flush()
    return chunks


class KnowledgeBase(Protocol):
    def search(self, query: str, k: int = 3) -> list[dict]: ...


# -----------------------------------------------------------------------------
# Local keyword search (no API key)
# -----------------------------------------------------------------------------
_ARABIC_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟـ]")
_STOPWORDS = {
    "the", "a", "an", "is", "are", "i", "my", "me", "to", "of", "for", "and", "or", "in",
    "on", "it", "do", "does", "can", "you", "your", "we", "what", "how", "with", "be",
    "this", "that", "have", "if", "at", "by", "from", "about", "please", "want",
    "انا", "عايز", "عاوز", "ممكن", "هل", "في", "من", "على", "عن", "لو", "ايه", "اللي",
    "و", "يا", "ده", "دي", "انت", "بتاع", "بتاعي", "الي", "مع",
    # Question words: too common to rank on. Multi-word keywords such as
    # "كام يوم" still match as phrases.
    "كام", "امتى", "ازاي", "فين", "ليه",
}


def normalize(text: str) -> str:
    """Lower-case and fold Arabic letter variants so spellings match."""
    text = _ARABIC_DIACRITICS.sub("", text.lower())
    return (text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            .replace("ة", "ه").replace("ى", "ي"))


def _tokens(text: str) -> set[str]:
    words = set(re.findall(r"\w+", normalize(text))) - _STOPWORDS
    # Arabic definite article: "الشحن" should also match "شحن".
    return words | {w[2:] for w in words if w.startswith("ال") and len(w) > 4}


class LocalKnowledgeBase:
    def __init__(self, chunks: list[KnowledgeChunk] | None = None):
        self.chunks = chunks if chunks is not None else load_chunks()
        self._index = [(chunk, _tokens(" ".join(chunk.keywords)), _tokens(chunk.title),
                        _tokens(chunk.text),
                        [normalize(k) for k in chunk.keywords if " " in k])
                       for chunk in self.chunks]

    def search(self, query: str, k: int = 3) -> list[dict]:
        q = _tokens(query)
        q_text = normalize(query)
        scored = []
        for chunk, keywords, title, body, phrases in self._index:
            score = (3 * len(q & keywords) + 2 * len(q & title) + len(q & body)
                     + 4 * sum(1 for p in phrases if p in q_text))
            if score:
                scored.append((score, chunk))
        scored.sort(key=lambda item: -item[0])
        return [chunk.to_result(score) for score, chunk in scored[:k]]


# -----------------------------------------------------------------------------
# Qdrant semantic search
# -----------------------------------------------------------------------------
class QdrantKnowledgeBase:
    def __init__(self, client, embeddings, collection: str = DEFAULT_COLLECTION,
                 min_score: float = 0.25):
        self.client, self.embeddings = client, embeddings
        self.collection, self.min_score = collection, min_score

    def search(self, query: str, k: int = 3) -> list[dict]:
        hits = self.client.query_points(collection_name=self.collection,
                                        query=self.embeddings.embed_query(query),
                                        with_payload=True, limit=k)
        return [{**point.payload, "id": str(point.id), "score": round(point.score, 3)}
                for point in hits.points if point.score >= self.min_score]


def seed(client, embeddings, collection: str = DEFAULT_COLLECTION,
         chunks: list[KnowledgeChunk] | None = None) -> int:
    """Rebuild the collection from the markdown files (it is small)."""
    from qdrant_client import models

    chunks = chunks if chunks is not None else load_chunks()
    vectors = embeddings.embed_documents([c.embedding_text() for c in chunks])
    if client.collection_exists(collection):
        client.delete_collection(collection)
    client.create_collection(collection, vectors_config=models.VectorParams(
        size=len(vectors[0]), distance=models.Distance.COSINE))
    client.upsert(collection, [
        models.PointStruct(id=c.id, vector=v, payload={
            "source": c.source, "document": c.document, "title": c.title, "text": c.text})
        for c, v in zip(chunks, vectors, strict=True)], wait=True)
    return len(chunks)


def _has_api_key() -> bool:
    """Semantic search needs an embedding provider (see core/llm.py)."""
    from ..core.llm import embeddings_configured
    return embeddings_configured()


def describe_mode() -> str:
    """'qdrant' or 'local', as create_knowledge_base will try first (for logs)."""
    if os.getenv("KNOWLEDGE_MODE", "").lower() == "local" or not _has_api_key():
        return "local"
    return "qdrant"


def create_knowledge_base() -> KnowledgeBase:
    """Qdrant when possible, otherwise the local keyword search.

    KNOWLEDGE_MODE=local forces the local search.
    """
    if os.getenv("KNOWLEDGE_MODE", "").lower() == "local" or not _has_api_key():
        return LocalKnowledgeBase()
    collection = os.getenv("KNOWLEDGE_QDRANT_COLLECTION", DEFAULT_COLLECTION)
    try:
        from ..agents.sales import create_embeddings, create_qdrant_client
        client = create_qdrant_client()
        if not client.collection_exists(collection):
            log.warning("Qdrant collection %r not found; run "
                        "`python -m backend.app.rag.seed_knowledge`. Using local search.",
                        collection)
            return LocalKnowledgeBase()
        return QdrantKnowledgeBase(client, create_embeddings(), collection)
    except Exception as exc:
        log.warning("Qdrant unavailable (%s); using local knowledge search",
                    exc.__class__.__name__)
        return LocalKnowledgeBase()
