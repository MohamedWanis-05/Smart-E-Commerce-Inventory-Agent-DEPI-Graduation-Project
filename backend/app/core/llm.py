"""
llm.py
======
One place that builds the chat models and embeddings for every agent, so the
whole system can switch provider from .env.

    LLM_PROVIDER=openai   OPENAI_API_KEY   gpt-4o-mini / text-embedding-3-small   (default)
    LLM_PROVIDER=gemini   GEMINI_API_KEY   gemini-2.5-flash / gemini-embedding-001 (free tier)

Gemini is reached through its OpenAI-compatible endpoint, so the agents keep
using the LangChain OpenAI classes.

Overrides (optional):
    LLM_API_KEY, LLM_BASE_URL         any OpenAI-compatible provider
    LLM_MODEL                         chat model for every agent
    <AGENT>_MODEL                     e.g. SALES_MODEL, SUPPORT_MODEL (wins over LLM_MODEL)
    EMBEDDING_MODEL                   embeddings (SALES_EMBEDDING_MODEL still works)

Changing the embedding model changes the vector size: re-run both Qdrant
seeds (python -m backend.app.seed_catalog, python -m backend.app.rag.seed_knowledge).
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    key_env: str
    base_url: str | None
    chat_model: str
    embedding_model: str


PROVIDERS = {
    "openai": Provider("OPENAI_API_KEY", None, "gpt-4o-mini", "text-embedding-3-small"),
    "gemini": Provider("GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai/",
                       "gemini-2.5-flash", "gemini-embedding-001"),
}


def provider_name() -> str:
    name = os.getenv("LLM_PROVIDER", "").strip().lower() or "openai"
    if name not in PROVIDERS:
        raise ValueError(f"LLM_PROVIDER must be one of {', '.join(PROVIDERS)}, not {name!r}")
    return name


def _provider() -> Provider:
    return PROVIDERS[provider_name()]


def api_key() -> str | None:
    return (os.getenv("LLM_API_KEY", "").strip()
            or os.getenv(_provider().key_env, "").strip() or None)


def base_url() -> str | None:
    return os.getenv("LLM_BASE_URL", "").strip() or _provider().base_url


def is_configured() -> bool:
    """True when an API key for the selected provider is set."""
    try:
        return api_key() is not None
    except ValueError:
        return False


def is_openai() -> bool:
    return provider_name() == "openai" and base_url() is None


def chat_model_name(agent_env: str | None = None) -> str:
    return ((os.getenv(agent_env, "").strip() if agent_env else "")
            or os.getenv("LLM_MODEL", "").strip() or _provider().chat_model)


def chat_model(agent_env: str | None = None, **kwargs):
    """ChatOpenAI for the selected provider. agent_env names the per-agent
    model override, e.g. "SALES_MODEL"."""
    from langchain_openai import ChatOpenAI

    kwargs.setdefault("temperature", 0)
    url = base_url()
    if url:
        kwargs["base_url"] = url
    return ChatOpenAI(model=chat_model_name(agent_env), api_key=api_key(), **kwargs)


def structured(model, schema):
    """model.with_structured_output that works on every provider: OpenAI's
    strict JSON schema mode, function calling elsewhere (Gemini supports it)."""
    if is_openai():
        return model.with_structured_output(schema)
    return model.with_structured_output(schema, method="function_calling")


def embedding_model_name() -> str:
    return (os.getenv("EMBEDDING_MODEL", "").strip()
            or os.getenv("SALES_EMBEDDING_MODEL", "").strip() or _provider().embedding_model)


def embeddings():
    from langchain_openai import OpenAIEmbeddings

    kwargs = {"model": embedding_model_name(), "api_key": api_key()}
    url = base_url()
    if url:
        kwargs["base_url"] = url
        # LangChain sends OpenAI token ids by default; other providers want text.
        kwargs["check_embedding_ctx_length"] = False
    return OpenAIEmbeddings(**kwargs)


def describe() -> str:
    """For the startup log, without the key."""
    try:
        name = provider_name()
    except ValueError as exc:
        return f"invalid ({exc})"
    return (f"{name} chat={chat_model_name()} embeddings={embedding_model_name()} "
            f"key={'set' if is_configured() else 'missing'}")
