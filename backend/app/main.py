"""
main.py
=======
The FastAPI application.

    uvicorn backend.app.main:app --reload

Routes live under /api/v1 (Blueprint section 7). Interactive docs: /docs.
The older Sales chat route /api/sales/chat is still served for the frontend.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api import auth, cart, orders, products
from .core.config import get_settings
from .sales_api import router as sales_router
from .services.errors import DomainError

log = logging.getLogger("api")
API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(app: FastAPI):
    if get_settings().using_dev_jwt_secret:
        log.warning("JWT_SECRET is not set; using the development secret")
    yield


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

    for module in (auth, products, cart, orders):
        app.include_router(module.router, prefix=API_PREFIX)
    app.include_router(sales_router)
    return app


app = create_app()
