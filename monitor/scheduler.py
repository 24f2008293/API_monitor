"""Scheduling: one APScheduler job per enabled API, each on its own interval.

Jobs run concurrently on the asyncio event loop, so one hanging API cannot
block the others. max_instances=1 stops a job from piling up if a check is
still running when the next one is due.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from .checker import run_check
from .db import SessionLocal
from .models import MonitoredApi

log = logging.getLogger("monitor.scheduler")

scheduler = AsyncIOScheduler()


def _job_id(api_id: int) -> str:
    return f"check-api-{api_id}"


async def _scheduled_check(api_id: int) -> None:
    try:
        await run_check(api_id)
    except Exception:  # already logged in run_check; keep the scheduler alive
        pass


def schedule_api(api: MonitoredApi, first_run_in_seconds: float = 2) -> None:
    """Create, update or remove the job for one API to match its settings."""
    job_id = _job_id(api.id)
    if not api.enabled:
        unschedule_api(api.id)
        return
    scheduler.add_job(
        _scheduled_check,
        trigger=IntervalTrigger(seconds=api.interval_seconds),
        args=[api.id],
        id=job_id,
        name=f"check {api.name}",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=30,
        next_run_time=datetime.now() + timedelta(seconds=first_run_in_seconds),
    )
    log.info("Scheduled %s every %ss", api.name, api.interval_seconds)


def unschedule_api(api_id: int) -> None:
    if scheduler.get_job(_job_id(api_id)):
        scheduler.remove_job(_job_id(api_id))


def start_scheduler() -> None:
    with SessionLocal() as session:
        apis = session.scalars(select(MonitoredApi).where(MonitoredApi.enabled.is_(True))).all()
        for index, api in enumerate(apis):
            schedule_api(api, first_run_in_seconds=2 + index * 0.2)
    if not scheduler.running:
        scheduler.start()
    log.info("Scheduler started with %d API(s)", len(apis))


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)


def next_run_time(api_id: int):
    job = scheduler.get_job(_job_id(api_id))
    return job.next_run_time if job else None
