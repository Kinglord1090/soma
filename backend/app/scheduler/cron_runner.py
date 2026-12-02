"""Background loop that starts scheduled jobs when they come due."""
import asyncio
from datetime import datetime, timezone

from croniter import croniter
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal
from app.models import Run, RunTrigger, ScheduledJob

settings = get_settings()


async def _trigger_job(job: ScheduledJob) -> None:
    from app.runtime.engine import spawn_run

    async with SessionLocal() as db:
        run = Run(chat_id=job.chat_id, prompt=job.prompt, trigger=RunTrigger.scheduled, scheduled_job_id=job.id)
        db.add(run)
        job.last_triggered_at = datetime.now(timezone.utc)

        if job.schedule_expr is None:
            # A one-time job fires once and then disables itself.
            job.enabled = False
            job.next_trigger_at = None
        else:
            candidate = croniter(job.schedule_expr, job.last_triggered_at).get_next(datetime)
            if job.end_at and candidate > job.end_at:
                job.enabled = False
                job.next_trigger_at = None
            else:
                job.next_trigger_at = candidate

        await db.commit()
        run_id = run.id

    spawn_run(run_id, job.user_id, job.chat_id)


async def cron_loop() -> None:
    while True:
        try:
            async with SessionLocal() as db:
                now = datetime.now(timezone.utc)
                result = await db.execute(select(ScheduledJob).where(ScheduledJob.enabled == True))
                jobs = result.scalars().all()
                for job in jobs:
                    if job.next_trigger_at is None:
                        if job.schedule_expr is not None:
                            job.next_trigger_at = croniter(job.schedule_expr, now).get_next(datetime)
                        continue
                    if job.next_trigger_at <= now:
                        await _trigger_job(job)
                await db.commit()
        except Exception as e:
            print(f"[cron_loop] error: {e}")
        await asyncio.sleep(settings.scheduler_poll_interval_seconds)
