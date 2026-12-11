"""
llm.py
======
One place that builds the chat models and embeddings for every agent, so the
whole system can switch provider from .env.

    LLM_PROVIDER=openai   OPENAI_API_KEY   gpt-4o-mini / text-embedding-3-small   (default)
    LLM_PROVIDER=gemini   GEMINI_API_KEY   gemini-2.5-flash / gemini-embedding-001 (free tier)
    LLM_PROVIDER=groq     GROQ_API_KEY     openai/gpt-oss-120b / no embeddings (free tier)

Embeddings come from EMBEDDING_PROVIDER (openai or gemini). By default it is
the chat provider when that one has embeddings, else gemini when
GEMINI_API_KEY is set. So "LLM_PROVIDER=groq" plus a Gemini key gives Groq
chat with Gemini embeddings, both free. Without any embedding provider the
Sales Agent and the policy search fall back to their local keyword modes.

Gemini and Groq are reached through their OpenAI-compatible endpoints, so the
agents keep using the LangChain OpenAI classes.

Overrides (optional):
    LLM_API_KEY, LLM_BASE_URL         chat: any OpenAI-compatible provider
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
    embedding_model: str | None   # None: the provider has no embeddings API


PROVIDERS = {
    "openai": Provider("OPENAI_API_KEY", None, "gpt-4o-mini", "text-embedding-3-small"),
    "gemini": Provider("GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai/",
                       "gemini-2.5-flash", "gemini-embedding-001"),
    "groq": Provider("GROQ_API_KEY", "https://api.groq.com/openai/v1",
                     "openai/gpt-oss-120b", None),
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


def _checked_model(env_name: str, value: str) -> str:
    """A model name never contains spaces or '='. If it does, two .env lines
    were probably joined (e.g. "LLM_MODEL=xGROQ_API_KEY=..."), and printing the
    value could leak a key, so refuse it without showing it."""
    if any(ch in value for ch in "= \t"):
        raise ValueError(f"{env_name} in .env looks broken (contains '=' or a space): "
                         "put every setting on its own line")
    return value


def chat_model_name(agent_env: str | None = None) -> str:
    for env_name in ([agent_env] if agent_env else []) + ["LLM_MODEL"]:
        value = os.getenv(env_name, "").strip()
        if value:
            return _checked_model(env_name, value)
    return _provider().chat_model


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


def embedding_provider_name() -> str | None:
    """The provider used for embeddings, or None when none is available."""
    name = os.getenv("EMBEDDING_PROVIDER", "").strip().lower()
    if name:
        if name not in PROVIDERS or PROVIDERS[name].embedding_model is None:
            raise ValueError(f"EMBEDDING_PROVIDER must be openai or gemini, not {name!r}")
        return name
    chat = provider_name()
    if PROVIDERS[chat].embedding_model is not None:
        return chat
    if os.getenv("GEMINI_API_KEY", "").strip():
        return "gemini"
    return None


def _embedding_key(name: str) -> str | None:
    if name == provider_name() and os.getenv("LLM_API_KEY", "").strip():
        return os.getenv("LLM_API_KEY").strip()
    return os.getenv(PROVIDERS[name].key_env, "").strip() or None


def embeddings_configured() -> bool:
    try:
        name = embedding_provider_name()
    except ValueError:
        return False
    return name is not None and _embedding_key(name) is not None


def embedding_model_name() -> str | None:
    try:
        name = embedding_provider_name()
    except ValueError:
        return None
    if name is None:
        return None
    for env_name in ("EMBEDDING_MODEL", "SALES_EMBEDDING_MODEL"):
        value = os.getenv(env_name, "").strip()
        if value:
            return _checked_model(env_name, value)
    return PROVIDERS[name].embedding_model


def embeddings():
    from langchain_openai import OpenAIEmbeddings

    name = embedding_provider_name()
    if name is None:
        raise RuntimeError("No embedding provider: set GEMINI_API_KEY (free) or "
                           "OPENAI_API_KEY, or EMBEDDING_PROVIDER")
    kwargs = {"model": embedding_model_name(), "api_key": _embedding_key(name)}
    url = PROVIDERS[name].base_url
    if url:
        kwargs["base_url"] = url
        # LangChain sends OpenAI token ids by default; other providers want text.
        kwargs["check_embedding_ctx_length"] = False
    return OpenAIEmbeddings(**kwargs)


def describe() -> str:
    """For the startup log, without the key."""
    try:
        name = provider_name()
        chat_model_name()
        embedding_model_name()
    except ValueError as exc:
        return f"invalid ({exc})"
    try:
        emb = embedding_provider_name()
    except ValueError as exc:
        emb = f"invalid ({exc})"
    emb_text = (f"{emb}/{embedding_model_name()} key={'set' if embeddings_configured() else 'missing'}"
                if emb else "none (local search)")
    return (f"{name} chat={chat_model_name()} key={'set' if is_configured() else 'missing'} | "
            f"embeddings={emb_text}")
