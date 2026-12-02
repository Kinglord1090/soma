"""Tools that look at SOMA's own state: tasks and runs."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chat, Run, TaskRecord, TaskStatus
from app.agents.prompt_format import to_markdown
from app.tools.base import ToolResult


async def _owned_run(db: AsyncSession, run_id: str, user_id: str | None) -> Run | None:
    """The run, if it belongs to the calling user (user_id None means no restriction)."""
    run = await db.get(Run, run_id)
    if run is None:
        return None
    chat = await db.get(Chat, run.chat_id)
    return run if chat and (user_id is None or chat.user_id == user_id) else None


async def get_task_info(db: AsyncSession, task_id: str | None = None, run_id: str | None = None, user_id: str | None = None) -> ToolResult:
    if task_id:
        task = await db.get(TaskRecord, task_id)
        if not task or not await _owned_run(db, task.run_id, user_id):
            return ToolResult(False, "", f"no task found with id {task_id}")
        return ToolResult(True, (
            f"task #{task.task_index} [{task.status}]\n"
            f"description: {task.description}\n"
            f"success_criteria: {task.success_criteria}\n"
            f"result: {task.result}\n"
            f"error: {task.error}\n"
            f"clarification_log:\n{to_markdown(task.clarification_log)}"
        ))
    if run_id:
        run = await _owned_run(db, run_id, user_id)
        if not run:
            return ToolResult(False, "", f"no run found with id {run_id}")
        tasks = (await db.execute(select(TaskRecord).where(TaskRecord.run_id == run_id).order_by(TaskRecord.task_index))).scalars().all()
        lines = [f"run {run.id} [{run.status.value}] prompt: {run.prompt}", f"confidence_rate: {run.confidence_rate}", f"final_answer: {run.final_answer}", "tasks:"]
        for t in tasks:
            lines.append(f"  #{t.task_index} [{t.status.value}] {t.description} -> {t.result}")
        return ToolResult(True, "\n".join(lines))
    return ToolResult(False, "", "must provide task_id or run_id")


async def list_runs(db: AsyncSession, chat_id: str, run_id: str | None = None, status: str | None = None) -> ToolResult:
    """Every run in the calling chat, oldest first. `run_id` is the caller's own run (marked "this run")."""
    query = select(Run).where(Run.chat_id == chat_id).order_by(Run.created_at)
    runs = (await db.execute(query)).scalars().all()
    if status:
        runs = [r for r in runs if r.status.value == status]
    if not runs:
        return ToolResult(True, "(no runs in this chat)")
    tasks_by_run: dict[str, list[TaskRecord]] = {}
    for task in (await db.execute(select(TaskRecord).where(TaskRecord.run_id.in_([r.id for r in runs])))).scalars().all():
        tasks_by_run.setdefault(task.run_id, []).append(task)

    lines = []
    for run in runs:
        tasks = tasks_by_run.get(run.id, [])
        done = sum(1 for t in tasks if t.status == TaskStatus.completed)
        working_on = [t.description for t in tasks if t.status in (TaskStatus.running, TaskStatus.awaiting_input)]
        line = f"{run.id} [{run.status.value}]{' (this run)' if run.id == run_id else ''} prompt: {run.prompt!r}"
        if tasks:
            line += f" | tasks {done}/{len(tasks)} done"
        if working_on:
            line += f" | working on: {'; '.join(working_on)}"
        if run.final_answer:
            preview = run.final_answer if len(run.final_answer) <= 200 else run.final_answer[:200] + "..."
            line += f" | answer: {preview!r}"
        lines.append(line)
    lines.append("(answers are previews: call get_task_info with a run id for the full answer and every task's result)")
    return ToolResult(True, "\n".join(lines))
