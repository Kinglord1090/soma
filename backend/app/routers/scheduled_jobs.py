"""Create and manage one-time and recurring scheduled runs."""
from datetime import datetime, timezone

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Chat, ScheduledJob, User
from app.routers.auth import get_current_user
from app.schemas import ScheduledJobCreateIn, ScheduledJobOut

router = APIRouter(prefix="/api/scheduled-jobs", tags=["scheduled-jobs"])

_WEEKDAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


def _to_out(job: ScheduledJob) -> ScheduledJobOut:
    return ScheduledJobOut(
        id=job.id, prompt=job.prompt, schedule_expr=job.schedule_expr,
        run_at=job.run_at.isoformat() if job.run_at else None,
        end_at=job.end_at.isoformat() if job.end_at else None,
        schedule_description=job.schedule_description, enabled=job.enabled,
        next_trigger_at=job.next_trigger_at.isoformat() if job.next_trigger_at else None,
    )


def _build_cron_expr(body: ScheduledJobCreateIn) -> str:
    """The actual cron creator this whole endpoint exists for — never
    accepts a raw cron string from the client (or, before this, from an
    LLM asked to write one from natural language, which had no reliable
    way to know the current date to compute a correct expression from a
    relative request in the first place). Every field here is a plain,
    unambiguous structured value (a frequency, an hour/minute already
    converted to UTC by the client from whatever the user picked
    locally, a day-of-week list, a day-of-month number) — this function
    just assembles them into the five cron fields, with no room for the
    kind of "did the model actually mean UTC or local time" ambiguity a
    free-form cron string written by a model would carry."""
    if body.hour_utc is None or body.minute_utc is None:
        raise HTTPException(422, "hour_utc and minute_utc are required for a recurring schedule")
    minute, hour = body.minute_utc, body.hour_utc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise HTTPException(422, "hour_utc must be 0-23 and minute_utc must be 0-59")

    if body.frequency == "daily":
        return f"{minute} {hour} * * *"
    if body.frequency == "weekly":
        if not body.days_of_week:
            raise HTTPException(422, "days_of_week is required for a weekly schedule")
        if any(not (0 <= d <= 6) for d in body.days_of_week):
            raise HTTPException(422, "days_of_week must each be 0 (Sun) through 6 (Sat)")
        return f"{minute} {hour} * * {','.join(str(d) for d in sorted(set(body.days_of_week)))}"
    if body.frequency == "monthly":
        if body.day_of_month is None or not (1 <= body.day_of_month <= 28):
            # Days 29-31 don't exist in every month and cron skips those months, so "monthly" would become "most months".
            raise HTTPException(422, "day_of_month must be 1-28 (to guarantee it exists in every month)")
        return f"{minute} {hour} {body.day_of_month} * *"
    raise HTTPException(422, "frequency must be 'daily', 'weekly', or 'monthly'")


def _describe(body: ScheduledJobCreateIn, cron_expr: str | None) -> str:
    if body.schedule_description.strip():
        return body.schedule_description.strip()
    if body.mode == "once":
        return f"once at {body.run_at}"
    time_str = f"{body.hour_utc:02d}:{body.minute_utc:02d} UTC"
    if body.frequency == "daily":
        return f"daily at {time_str}"
    if body.frequency == "weekly":
        days = ", ".join(_WEEKDAY_NAMES[d] for d in sorted(set(body.days_of_week or [])))
        return f"weekly on {days} at {time_str}"
    if body.frequency == "monthly":
        return f"monthly on day {body.day_of_month} at {time_str}"
    return cron_expr or ""


@router.get("", response_model=list[ScheduledJobOut])
async def list_jobs(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(ScheduledJob).where(ScheduledJob.user_id == user.id))
    return [_to_out(j) for j in result.scalars().all()]


@router.post("", response_model=ScheduledJobOut)
async def create_job(body: ScheduledJobCreateIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not body.prompt.strip():
        raise HTTPException(422, "prompt cannot be empty")

    schedule_expr = None
    run_at = None
    end_at = None
    now = datetime.now(timezone.utc)

    # Validate everything before writing anything, so a rejected schedule never leaves a half-created chat.
    if body.mode == "once":
        if not body.run_at:
            raise HTTPException(422, "run_at is required for a one-time schedule")
        try:
            run_at = datetime.fromisoformat(body.run_at)
        except ValueError:
            raise HTTPException(422, "run_at must be a valid ISO datetime")
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=timezone.utc)
        if run_at <= now:
            raise HTTPException(422, "run_at must be in the future")
        next_at = run_at
    elif body.mode == "recurring":
        schedule_expr = _build_cron_expr(body)
        if body.end_at:
            try:
                end_at = datetime.fromisoformat(body.end_at)
            except ValueError:
                raise HTTPException(422, "end_at must be a valid ISO datetime")
            if end_at.tzinfo is None:
                end_at = end_at.replace(tzinfo=timezone.utc)
            if end_at <= now:
                raise HTTPException(422, "end_at must be in the future")
        next_at = croniter(schedule_expr, now).get_next(datetime)
    else:
        raise HTTPException(422, "mode must be 'once' or 'recurring'")

    # Every job gets its own chat, so its runs are browsable like any other chat.
    chat = Chat(user_id=user.id, title=f"Scheduled: {body.schedule_description.strip() or body.prompt[:60]}")
    db.add(chat)
    await db.flush()

    job = ScheduledJob(
        user_id=user.id, chat_id=chat.id, prompt=body.prompt,
        schedule_expr=schedule_expr, run_at=run_at, end_at=end_at,
        schedule_description=_describe(body, schedule_expr),
        next_trigger_at=next_at,
    )
    db.add(job)
    await db.commit()
    return _to_out(job)


@router.post("/{job_id}/toggle", response_model=ScheduledJobOut)
async def toggle_job(job_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    job = await db.get(ScheduledJob, job_id)
    if not job or job.user_id != user.id:
        raise HTTPException(404, "job not found")
    job.enabled = not job.enabled
    await db.commit()
    return _to_out(job)


@router.delete("/{job_id}")
async def delete_job(job_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    job = await db.get(ScheduledJob, job_id)
    if not job or job.user_id != user.id:
        raise HTTPException(404, "job not found")
    await db.delete(job)
    await db.commit()
    return {"ok": True}
