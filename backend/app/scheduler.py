"""APScheduler jobs for autonomous periodic agent runs."""
from __future__ import annotations

import logging
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.database import SessionLocal
from app.services import forecasting, insights

logger = logging.getLogger("bizpilot.scheduler")
_scheduler: Optional[BackgroundScheduler] = None


def refresh_forecasts_job() -> None:
    db = SessionLocal()
    try:
        forecasting.generate_forecasts(db, days_ahead=3)
        insights.generate_all(db)
        db.commit()
        logger.info("Scheduled forecast + insight refresh completed")
    except Exception:  # pragma: no cover
        db.rollback()
        logger.exception("Scheduled insight refresh failed")
    finally:
        db.close()


def daily_briefing_job() -> None:
    from app.agents.operations_agent import OperationsAgent

    db = SessionLocal()
    try:
        OperationsAgent(db).daily_briefing()
        logger.info("Scheduled daily briefing generated")
    except Exception:  # pragma: no cover
        db.rollback()
        logger.exception("Scheduled daily briefing failed")
    finally:
        db.close()


def start_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    _scheduler = BackgroundScheduler(timezone="UTC")
    _scheduler.add_job(
        refresh_forecasts_job,
        IntervalTrigger(hours=6),
        id="refresh_forecasts",
        replace_existing=True,
        max_instances=1,
    )
    _scheduler.add_job(
        daily_briefing_job,
        CronTrigger(hour=7, minute=0),
        id="daily_briefing",
        replace_existing=True,
        max_instances=1,
    )
    _scheduler.start()
    logger.info("Scheduler started with %s jobs", len(_scheduler.get_jobs()))
    return _scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
