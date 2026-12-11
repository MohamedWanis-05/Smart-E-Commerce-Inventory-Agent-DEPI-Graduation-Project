"""
main.py
=======
The FastAPI application.

    uvicorn backend.app.main:app --reload

Routes live under /api/v1 (Blueprint section 7). Interactive docs: /docs.
The older Sales chat route /api/sales/chat is still served for the frontend.
On startup the Inventory Agent scheduler starts (see jobs/inventory_job.py).
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import auth, cart, chat, inventory, orders, products, support
from .core import llm
from .core.config import agent_mode, get_settings
from .agents.inventory.factory import describe_mode as inventory_mode
from .rag.knowledge_base import describe_mode as knowledge_mode
from .jobs import inventory_job
from .sales_api import router as sales_router, sales_mode
from .services.errors import DomainError

# App logs (agents, scheduler) at LOG_LEVEL, default INFO. Uvicorn keeps its own.
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(),
                    format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("api")
API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.using_dev_jwt_secret:
        log.warning("JWT_SECRET is not set; using the development secret")
    log.info("LLM provider: %s", llm.describe())
    log.info("agent modes: supervisor=%s sales=%s support=%s knowledge=%s inventory=%s "
             "(llm = uses the provider above, local = no API key needed)",
             agent_mode("SUPERVISOR_MODE"), sales_mode(),
             agent_mode("SUPPORT_MODE"), knowledge_mode(), inventory_mode())
    # Inventory Agent every INVENTORY_INTERVAL_MINUTES (default 60).
    # INVENTORY_ENABLED=false turns it off.
    scheduler = inventory_job.start_scheduler()
    try:
        yield
    finally:
        inventory_job.stop_scheduler(scheduler)


def create_app() -> FastAPI:
    app = FastAPI(title="Smart E-Commerce & Inventory Agent API", version="1.0.0",
                  lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_origins,
                       allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

    @app.exception_handler(DomainError)
    async def domain_error(_: Request, exc: DomainError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.get("/health", tags=["health"])
    def health():
        return {"status": "ok"}

    for module in (auth, products, cart, orders, inventory, support, chat):
        app.include_router(module.router, prefix=API_PREFIX)
    app.include_router(sales_router)
    return app


app = create_app()
