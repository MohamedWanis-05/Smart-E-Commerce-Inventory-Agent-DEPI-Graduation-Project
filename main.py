"""Vercel entry point for the API and built Vite storefront."""
import os
from pathlib import Path

from fastapi.staticfiles import StaticFiles

if os.getenv("VERCEL"):
    os.environ["INVENTORY_ENABLED"] = "false"
    if not os.getenv("JWT_SECRET") or not os.getenv("DATABASE_URL"):
        raise RuntimeError("Configure JWT_SECRET and DATABASE_URL in Vercel.")

from backend.app.main import app

dist = Path(__file__).resolve().parent / "dist"
if dist.is_dir():
    # Register last so that /api, /health and /docs keep their routes.
    app.mount("/", StaticFiles(directory=dist, html=True), name="storefront")
