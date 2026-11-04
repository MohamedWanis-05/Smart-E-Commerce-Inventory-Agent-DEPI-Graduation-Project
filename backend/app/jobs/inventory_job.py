"""
inventory_job.py
================
WHAT THIS FILE DOES
    Runs the Inventory Agent automatically every hour (Blueprint 9.8) using
    APScheduler inside the API process, and exposes run_now() for the admin
    "refresh" button (UC-05 trigger).

PIPELINE
    FastAPI startup -> start_scheduler() -> every 60 min -> run_inventory_job()
        -> InventoryAgent.run_cycle() -> alerts + PO drafts in the DB
    Admin clicks refresh -> POST /admin/inventory/refresh -> run_now()

    A scheduler failure is logged and simply retried on the next run.
"""
from __future__ import annotations

import logging
from typing import Callable

from ..agents.inventory.agent import CycleReport, InventoryAgent

log = logging.getLogger("inventory_job")


def run_inventory_job(agent_factory: Callable[[], InventoryAgent]) -> CycleReport | None:
    """One scheduled run. Never raises, so the scheduler keeps going."""
    try:
        report = agent_factory().run_cycle()
        log.info("inventory cycle: checked=%s alerts=%s drafts=%s skipped=%s",
                 report.products_checked, report.alerts_created,
                 report.drafts_created, len(report.skipped))
        return report
    except Exception:
        log.exception("inventory cycle failed; will retry next run")
        return None


def run_now(agent_factory: Callable[[], InventoryAgent]) -> CycleReport | None:
    """Manual trigger used by the admin refresh endpoint."""
    return run_inventory_job(agent_factory)


def start_scheduler(agent_factory: Callable[[], InventoryAgent]):
    """Start the hourly job. Call once from FastAPI's lifespan/startup."""
    # Imported here so unit tests do not need APScheduler installed.
    from apscheduler.schedulers.background import BackgroundScheduler

    scheduler = BackgroundScheduler()
    scheduler.add_job(run_inventory_job, "interval", hours=1,
                      args=[agent_factory], id="inventory_cycle",
                      max_instances=1, coalesce=True)   # never overlap runs
    scheduler.start()
    return scheduler
