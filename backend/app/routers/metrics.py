"""Aggregated usage and success numbers for the metrics page."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.memory.library import MdLibrary
from app.models import Chat, PlanVersion, Run, ScheduledJob, SkillRecord, TaskRecord, ToolCall, User, UserSettings
from app.routers.auth import get_current_user

router = APIRouter(prefix="/api/metrics", tags=["metrics"])
settings = get_settings()


async def _cost_rates(db: AsyncSession, user_id: str) -> tuple[float, float, bool, float]:
    from app.routers.settings import _PROVIDER_KEY_DEFAULTS

    row = await db.get(UserSettings, user_id)
    v = (row.values if row else {}) or {}
    prefix = "azure" if v.get("provider") == "azure" else "local"

    def rate(key: str):
        return v.get(f"{prefix}_{key}", v.get(key, _PROVIDER_KEY_DEFAULTS[key]))

    return rate("input_cost_per_1m"), rate("output_cost_per_1m"), rate("convert_cost_to_inr"), rate("usd_to_inr_rate")


@router.get("/summary")
async def summary(days: int = 14, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    run_ids = select(Run.id).join(Chat, Run.chat_id == Chat.id).where(Chat.user_id == user.id)
    task_ids = select(TaskRecord.id).where(TaskRecord.run_id.in_(run_ids))
    tasks = (await db.execute(select(TaskRecord).where(TaskRecord.run_id.in_(run_ids)))).scalars().all()
    runs = (await db.execute(select(Run).where(Run.id.in_(run_ids)))).scalars().all()
    tool_calls = (await db.execute(select(ToolCall).where(ToolCall.task_id.in_(task_ids)))).scalars().all()
    plan_versions = (await db.execute(select(PlanVersion).where(PlanVersion.run_id.in_(run_ids)))).scalars().all()
    skills = (await db.execute(select(SkillRecord))).scalars().all()
    scheduled_jobs = (await db.execute(select(ScheduledJob).where(ScheduledJob.user_id == user.id))).scalars().all()

    total_prompt_tokens = sum(t.prompt_tokens for t in tasks)
    total_completion_tokens = sum(t.completion_tokens for t in tasks)
    total_prompt_tokens += sum(r.planning_prompt_tokens for r in runs)
    total_completion_tokens += sum(r.planning_completion_tokens for r in runs)
    input_rate, output_rate, convert_to_inr, usd_to_inr_rate = await _cost_rates(db, user.id)
    estimated_cost_usd = (total_prompt_tokens / 1_000_000) * input_rate + (total_completion_tokens / 1_000_000) * output_rate

    task_status_counts = defaultdict(int)
    for t in tasks:
        task_status_counts[t.status.value] += 1

    total_clarification_pauses = sum(
        len([e for e in t.clarification_log if e.get("kind") == "clarification"]) for t in tasks
    )

    avg_retry_count = sum(t.retry_count for t in tasks) / len(tasks) if tasks else 0
    avg_repair_attempts = sum(t.repair_attempts for t in tasks) / len(tasks) if tasks else 0

    run_status_counts = defaultdict(int)
    for r in runs:
        run_status_counts[r.status.value] += 1
    confidences = [r.confidence_rate for r in runs if r.confidence_rate is not None]
    avg_confidence_rate = sum(confidences) / len(confidences) if confidences else None

    tool_agg = defaultdict(lambda: {"count": 0, "success": 0})
    for tc in tool_calls:
        tool_agg[tc.tool_name]["count"] += 1
        if tc.success:
            tool_agg[tc.tool_name]["success"] += 1
    top_tools = sorted(
        [{"tool": name, "count": v["count"], "success_rate": (v["success"] / v["count"]) if v["count"] else 0}
         for name, v in tool_agg.items()],
        key=lambda x: x["count"], reverse=True,
    )[:10]

    replans_triggered = sum(1 for pv in plan_versions if pv.version_index > 1)

    retrospects_written = len(MdLibrary(settings.retrospects_dir).list_files())

    since = datetime.now(timezone.utc) - timedelta(days=days)
    daily = defaultdict(lambda: {"prompt_tokens": 0, "completion_tokens": 0, "tasks": 0})
    for t in tasks:
        created = t.created_at
        if created and created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if created and created >= since:
            day = t.created_at.date().isoformat()
            daily[day]["prompt_tokens"] += t.prompt_tokens
            daily[day]["completion_tokens"] += t.completion_tokens
            daily[day]["tasks"] += 1
    tokens_over_time = [{"date": d, **v} for d, v in sorted(daily.items())]

    return {
        "total_prompt_tokens": total_prompt_tokens,
        "total_completion_tokens": total_completion_tokens,
        "total_tokens": total_prompt_tokens + total_completion_tokens,
        "estimated_cost_usd": round(estimated_cost_usd, 4),
        "estimated_cost_inr": round(estimated_cost_usd * usd_to_inr_rate, 2),
        "convert_cost_to_inr": convert_to_inr,
        "usd_to_inr_rate": usd_to_inr_rate,
        "tasks": {"total": len(tasks), "by_status": dict(task_status_counts)},
        "runs": {"total": len(runs), "by_status": dict(run_status_counts), "avg_confidence_rate": avg_confidence_rate},
        "clarifications": {"total_pauses_resolved": total_clarification_pauses},
        "avg_retry_count": avg_retry_count,
        "avg_repair_attempts": avg_repair_attempts,
        "top_tools": top_tools,
        "replans_triggered": replans_triggered,
        "skills": {
            "approved": sum(1 for s in skills if s.approved),
            "pending_approval": sum(1 for s in skills if not s.approved),
        },
        "retrospects_written": retrospects_written,
        "scheduled_jobs": {"total": len(scheduled_jobs), "enabled": sum(1 for j in scheduled_jobs if j.enabled)},
        "tokens_over_time": tokens_over_time,
    }
