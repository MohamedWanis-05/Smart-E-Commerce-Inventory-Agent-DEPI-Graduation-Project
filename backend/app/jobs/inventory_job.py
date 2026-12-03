"""
inventory_job.py
================
Runs the Inventory Agent automatically every hour (Blueprint 9.8) using
APScheduler inside the API process, and exposes run_now() for the admin
"refresh" button (UC-05 trigger).

PIPELINE
    FastAPI startup -> start_scheduler() -> every N minutes -> run_inventory_job()
        -> service.run_inventory_review_sync() -> ReviewReport

    A failure (including a missing LLM key) is logged and retried next tick.

NOTE
    start_scheduler() belongs in the FastAPI lifespan in main.py.
"""
from __future__ import annotations

import logging
import os
from typing import Callable

from ..agents.inventory import service
from ..agents.inventory.agent import ReviewReport

log = logging.getLogger("inventory_job")

DEFAULT_INTERVAL_MINUTES = 60
_scheduler = None   # module-level singleton, so start_scheduler() is idempotent


def _scheduler_enabled() -> bool:
    """INVENTORY_ENABLED=false disables the job (useful in tests / local dev)."""
    return os.getenv("INVENTORY_ENABLED", "true").strip().lower() in {
        "1", "true", "yes", "on",
    }


def _interval_minutes() -> int:
    """Read INVENTORY_INTERVAL_MINUTES, falling back safely to 60."""
    raw = os.getenv("INVENTORY_INTERVAL_MINUTES", str(DEFAULT_INTERVAL_MINUTES))
    try:
        minutes = int(raw)
    except ValueError:
        log.warning("invalid INVENTORY_INTERVAL_MINUTES=%r; using %s",
                    raw, DEFAULT_INTERVAL_MINUTES)
        return DEFAULT_INTERVAL_MINUTES
    return max(1, minutes)


def run_inventory_job(
    runner_factory: Callable[[], ReviewReport] | None = None,
) -> ReviewReport | None:
    """One run. Never raises, so the scheduler keeps going."""
    factory = runner_factory or service.run_inventory_review_sync

    try:
        report = factory()
    except Exception:
        log.exception("inventory run failed; will retry next interval")
        return None

    log.info(
        "inventory run: status=%s checked=%s/%s alerts=%s drafts=%s failed=%s",
        report.status,
        report.products_checked,
        report.products_attempted,
        report.alerts_created,
        report.drafts_created,
        len(report.failed),
    )
    for item in report.unresolved:
        log.warning("inventory unresolved: %s", item)
    return report


def run_now(
    runner_factory: Callable[[], ReviewReport] | None = None,
) -> ReviewReport | None:
    """Manual trigger used by the admin refresh endpoint (sync callers)."""
    return run_inventory_job(runner_factory)


def start_scheduler(
    runner_factory: Callable[[], ReviewReport] | None = None,
    interval_minutes: int | None = None,
    enabled: bool | None = None,
):
    """Start the background job. Safe to call more than once."""
    global _scheduler

    if enabled is None:
        enabled = _scheduler_enabled()
    if not enabled:
        log.info("inventory scheduler disabled (INVENTORY_ENABLED=false)")
        return None

    if _scheduler is not None and _scheduler.running:
        log.info("inventory scheduler already running")
        return _scheduler

    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError:
        log.exception("APScheduler is not installed; inventory job will not run")
        return None

    minutes = interval_minutes if interval_minutes is not None else _interval_minutes()
    minutes = max(1, minutes)

    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        run_inventory_job,
        "interval",
        minutes=minutes,
        args=[runner_factory],
        id="inventory_run",
        max_instances=1,          # never overlap two runs
        coalesce=True,            # collapse missed runs into one
        misfire_grace_time=300,   # 5 minutes late is still acceptable
        replace_existing=True,
    )
    scheduler.start()
    _scheduler = scheduler
    log.info("inventory scheduler started: every %s minute(s)", minutes)
    return scheduler


def stop_scheduler(scheduler=None) -> None:
    """Stop a scheduler (the one passed in, or the module singleton)."""
    global _scheduler
    target = scheduler or _scheduler
    if target is not None and target.running:
        target.shutdown(wait=False)
        log.info("inventory scheduler stopped")
    if target is _scheduler:
        _scheduler = None