"""
service.py
==========
Application-facing facade for the Inventory Agent.

Used by:
    * FastAPI endpoints  -> await run_inventory_review()
    * APScheduler thread -> run_inventory_review_sync()
    * admin "refresh"    -> await run_inventory_review()

The last report is kept in memory only (no inventory_runs table).
"""
from __future__ import annotations

import asyncio
import logging
import weakref
from typing import Any

from ...services.inventory_service import InventoryDataPort
from .agent import ReviewReport
from .factory import create_inventory_runner

log = logging.getLogger("inventory_agent.service")

_last_run: dict[str, Any] | None = None

# asyncio primitives cannot be shared across event loops, and the scheduler
# calls asyncio.run() (a new loop) on every tick. One lock per live loop.
_locks: "weakref.WeakKeyDictionary[Any, asyncio.Lock]" = weakref.WeakKeyDictionary()


def _lock() -> asyncio.Lock:
    return _locks.setdefault(asyncio.get_running_loop(), asyncio.Lock())


def get_last_run() -> dict[str, Any] | None:
    """The last finished report (JSON-ready), or None if nothing ran yet."""
    return _last_run


def _remember(report: ReviewReport) -> None:
    global _last_run
    _last_run = report.to_dict()


async def run_inventory_review(
    port: InventoryDataPort | None = None,
) -> ReviewReport:
    """Run one full review. Overlapping callers wait for the current run."""
    async with _lock():
        runner = create_inventory_runner(port)
        report = await runner.arun()
        _remember(report)
        return report


def run_inventory_review_sync(
    port: InventoryDataPort | None = None,
) -> ReviewReport:
    """Blocking wrapper for worker threads (APScheduler)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        try:
            return asyncio.run(run_inventory_review(port))
        finally:
            # The loop is gone; drop its lock so a reused id cannot alias it.
            _locks.clear()
    raise RuntimeError(
        "run_inventory_review_sync() cannot be called inside a running event "
        "loop; use 'await run_inventory_review()' instead."
    )