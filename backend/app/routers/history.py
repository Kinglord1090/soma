"""Read-only history of runs, tasks and tool calls."""
from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Chat, PlanVersion, Run, TaskRecord, User
from app.routers.auth import get_current_user

router = APIRouter(prefix="/api/history", tags=["history"])


def _serialize_task(t: TaskRecord) -> dict:
    return {
        "task_index": t.task_index,
        "description": t.description,
        "depends_on": t.depends_on,
        "execution_mode": t.execution_mode,
        "success_criteria": t.success_criteria,
        "status": t.status.value,
        "result": t.result,
        "error": t.error,
        "retry_count": t.retry_count,
        "repair_attempts": t.repair_attempts,
        "split_from": t.split_from,
        "prompt_tokens": t.prompt_tokens,
        "completion_tokens": t.completion_tokens,
        "pending_input": t.pending_input,
        "clarification_log": t.clarification_log,
        "tool_calls": [{"skill": tc.tool_name, "arguments": tc.arguments, "success": tc.success, "output": tc.output} for tc in t.tool_calls],
        "validations": [{"passed": v.passed, "reason": v.reason} for v in t.validation_attempts],
    }


async def _serialize_run(db: AsyncSession, run: Run) -> dict:
    result = await db.execute(select(PlanVersion).where(PlanVersion.run_id == run.id).order_by(PlanVersion.version_index))
    plan_versions = result.scalars().all()
    prompt_tokens = completion_tokens = 0
    pv_out = []
    for pv in plan_versions:
        tresult = await db.execute(select(TaskRecord).where(TaskRecord.plan_version_id == pv.id).order_by(TaskRecord.task_index))
        tasks = tresult.scalars().all()
        for t in tasks:
            prompt_tokens += t.prompt_tokens
            completion_tokens += t.completion_tokens
        pv_out.append({"version_index": pv.version_index, "reason": pv.reason, "tasks": [_serialize_task(t) for t in tasks]})

    prompt_tokens += run.planning_prompt_tokens
    completion_tokens += run.planning_completion_tokens

    return {
        "id": run.id,
        "status": run.status.value,
        "user_prompt": run.prompt,
        "final_answer": run.final_answer,
        "error": None,
        "confidence_rate": run.confidence_rate,
        "estimated_cost_usd": 0.0,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "planning_prompt_tokens": run.planning_prompt_tokens,
        "planning_completion_tokens": run.planning_completion_tokens,
        "created_at": run.created_at.isoformat(),
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "plan_versions": pv_out,
        "retrospect_file_number": None,
        "retrieved_retrospects": [],
    }


def _runs_of(user: User):
    return select(Run).join(Chat, Run.chat_id == Chat.id).where(Chat.user_id == user.id)


@router.get("/runs")
async def list_runs(chat_id: str | None = None, limit: int = 30, offset: int = 0,
                    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    stmt = _runs_of(user).order_by(Run.created_at.desc()).limit(limit).offset(offset)
    if chat_id:
        stmt = stmt.where(Run.chat_id == chat_id)
    result = await db.execute(stmt)
    return [await _serialize_run(db, r) for r in result.scalars().all()]


@router.get("/runs/{run_id}")
async def get_run(run_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    run = (await db.execute(_runs_of(user).where(Run.id == run_id))).scalars().first()
    if not run:
        return None
    return await _serialize_run(db, run)


@router.get("/search")
async def search(q: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    like = f"%{q}%"
    result = await db.execute(_runs_of(user).where(or_(Run.prompt.ilike(like), Run.final_answer.ilike(like))).limit(30))
    runs = result.scalars().all()
    messages = []
    for r in runs:
        if q.lower() in r.prompt.lower():
            messages.append({"id": f"{r.id}-user", "role": "user", "content": r.prompt})
        if r.final_answer and q.lower() in r.final_answer.lower():
            messages.append({"id": f"{r.id}-assistant", "role": "assistant", "content": r.final_answer})
    return {"runs": [{"id": r.id, "user_prompt": r.prompt} for r in runs], "messages": messages}
