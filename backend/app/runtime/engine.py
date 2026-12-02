"""The scheduler: plans a run, executes its tasks through the repair ladder, replans, and finishes."""
import asyncio
import datetime
import logging
import re
import uuid
from dataclasses import replace
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.executor import Executor
from app.agents.llm_client import LLMClient, LLMError, LLMResponse
from app.agents.llm_config import resolve_llm_config, resolve_provider_setting
from app.agents.token_budget import PromptCap
from app.agents.planner import Planner
from app.agents.prompt_format import to_markdown
from app.agents.repairer import Repairer
from app.agents.retrospector import Retrospector
from app.agents.skill_writer import SkillWriter
from app.agents.validator import Validator
from app.config import get_settings
from app.database import SessionLocal
from app.models import Chat, PlanVersion, Run, RunStatus, TaskRecord, TaskStatus, ToolCall, ValidationAttempt, WhitelistEntry
from app.runtime.context import assemble_context, fit_planner_context, list_whitelist_for_context
from app.runtime.control import wait_for_input_or_timeout
from app.runtime.task_graph import TaskGraph
from app.tools import browser as browser_tools
from app.memory.bm25 import tokenize
from app import sse

settings = get_settings()
logger = logging.getLogger("soma.engine")
CLARIFICATION_TIMEOUT_SECONDS = 60 * 60 * 12

_cancelled_runs: set[str] = set()

_run_tasks: dict[str, asyncio.Task] = {}


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def spawn_run(run_id: str, user_id: str, chat_id: str) -> asyncio.Task:
    task = asyncio.create_task(run_prompt(run_id, user_id, chat_id))
    _run_tasks[run_id] = task
    task.add_done_callback(lambda t: _run_tasks.pop(run_id, None))
    return task

_replan_requests: dict[str, dict] = {}

# What went wrong in each run, collected as tasks fail and turned into one lesson when the run ends.
_failure_notes: dict[str, list[dict]] = {}


def request_replan(run_id: str, failed_task_description: str, failure_reason: str) -> None:
    _replan_requests[run_id] = {"failed_task_description": failed_task_description, "failure_reason": failure_reason}


def cancel_run(run_id: str) -> None:
    _cancelled_runs.add(run_id)
    task = _run_tasks.get(run_id)
    if task and not task.done():
        task.cancel()


async def run_prompt(run_id: str, user_id: str, chat_id: str) -> None:
    try:
        async with SessionLocal() as db:
            run = await db.get(Run, run_id)
            chat = await db.get(Chat, chat_id)
            run.status = RunStatus.planning
            await db.commit()
            await sse.publish(chat_id, "chat_started", {"run_id": run_id, "prompt": run.prompt})

            llm_config = replace(await resolve_llm_config(db, user_id), prompt_cap=PromptCap())

            planner = Planner(llm_config)
            ctx = await assemble_context(db, chat, run.prompt)
            rendered = await fit_planner_context(db, chat, ctx, run.prompt, await planner.room_for_context())
            await sse.publish(chat_id, "memory_loaded", {
                "run_id": run_id,
                "matched_skills": len(ctx.matched_skills),
                "matched_retrospects": len(ctx.matched_retrospects),
            })

            await sse.publish(chat_id, "planning_started", {"run_id": run_id})
            tasks, direct_reply, usage = await planner.plan(rendered)
            run.planning_prompt_tokens = usage.prompt_tokens
            run.planning_completion_tokens = usage.completion_tokens
            await db.commit()

            if direct_reply:
                run.status = RunStatus.completed
                run.confidence_rate = 1.0
                run.final_answer = direct_reply
                run.completed_at = _now()
                await db.commit()
                await sse.publish(chat_id, "final_answer", {
                    "run_id": run_id, "answer": direct_reply, "error": None, "status": "completed",
                    "planning_prompt_tokens": run.planning_prompt_tokens, "planning_completion_tokens": run.planning_completion_tokens,
                })
                await sse.publish(chat_id, "done", {"run_id": run_id})
                return

            plan_version = PlanVersion(run_id=run.id, version_index=1, reason="initial plan")
            db.add(plan_version)
            await db.flush()
            await _persist_tasks(db, run.id, plan_version.id, tasks)
            run.status = RunStatus.running
            await db.commit()
            await sse.publish(chat_id, "plan_created", {"run_id": run.id, "plan_version": 0, "reason": "initial plan", "plan": {"tasks": tasks}})

            graph = TaskGraph(tasks)
            await _drive_graph(run.id, chat_id, user_id, plan_version.id, graph, planner, rendered, llm_config)
    except asyncio.CancelledError:
        await _finalize_cancelled_run(run_id, chat_id)
    except Exception as e:
        logger.exception("run %s crashed with an unhandled exception", run_id)
        try:
            async with SessionLocal() as db:
                run = await db.get(Run, run_id)
                if run is not None:
                    run.status = RunStatus.failed
                    run.completed_at = _now()
                    stuck = (await db.execute(select(TaskRecord).where(
                        TaskRecord.run_id == run_id,
                        TaskRecord.status.in_([TaskStatus.running, TaskStatus.pending, TaskStatus.awaiting_input]),
                    ))).scalars().all()
                    for t in stuck:
                        was_started = t.status != TaskStatus.pending
                        t.status = TaskStatus.failed if was_started else TaskStatus.skipped
                        if was_started:
                            t.error = f"{type(e).__name__}: {e}"
                    await db.commit()
                    for t in stuck:
                        if t.status == TaskStatus.failed:
                            await sse.publish(chat_id, "task_failed", {"run_id": run_id, "task_id": t.task_index, "error": t.error})
                        else:
                            await sse.publish(chat_id, "task_skipped", {"run_id": run_id, "task_id": t.task_index})
        except Exception:
            logger.exception("run %s: also failed to persist the crash status", run_id)
        try:
            error_summary = f"{type(e).__name__}: {e}"
            await sse.publish(chat_id, "final_answer", {"run_id": run_id, "answer": None, "error": error_summary, "status": "failed"})
            await sse.publish(chat_id, "done", {"run_id": run_id})
        except Exception:
            logger.exception("run %s: also failed to publish the crash to the frontend", run_id)
    finally:
        await browser_tools.release_run(chat_id, run_id)
        _failure_notes.pop(run_id, None)


async def _finalize_cancelled_run(run_id: str, chat_id: str) -> None:
    _cancelled_runs.discard(run_id)

    try:
        async with SessionLocal() as db:
            run = await db.get(Run, run_id)
            if run is None:
                logger.warning("cancel: run %s not found when finalizing cancellation", run_id)
            else:
                run.status = RunStatus.cancelled
                run.completed_at = _now()
                await db.commit()
    except Exception:
        logger.exception("cancel: failed to persist cancelled status for run %s", run_id)

    try:
        await sse.publish(chat_id, "final_answer", {"run_id": run_id, "answer": None, "error": None, "status": "cancelled"})
        await sse.publish(chat_id, "done", {"run_id": run_id})
    except Exception:
        logger.exception("cancel: failed to publish cancellation events for run %s", run_id)


async def _perform_replan(run_id: str, chat_id: str, old_plan_version_id: str, planner, rendered_context: str, req: dict):
    await sse.publish(chat_id, "replan_started", {"run_id": run_id})
    async with SessionLocal() as db:
        chat = await db.get(Chat, chat_id)
        max_replans = await resolve_provider_setting(db, chat.user_id, "max_replans_per_run", settings.max_replans_per_run) if chat else settings.max_replans_per_run

        result = await db.execute(select(PlanVersion).where(PlanVersion.run_id == run_id).order_by(PlanVersion.version_index.desc()))
        latest_version = result.scalars().first()
        if latest_version.version_index > max_replans:
            return None

        result = await db.execute(select(TaskRecord).where(
            TaskRecord.plan_version_id == old_plan_version_id,
            TaskRecord.status.in_([TaskStatus.pending, TaskStatus.running]),
        ))
        remaining_rows = result.scalars().all()
        remaining_descriptions = [r.description for r in remaining_rows]
        for row in remaining_rows:
            row.status = TaskStatus.skipped
            row.error = "superseded by replan"

        result = await db.execute(select(TaskRecord).where(
            TaskRecord.plan_version_id == old_plan_version_id, TaskRecord.status == TaskStatus.completed,
        ))
        completed = [(r.description, r.result or "") for r in result.scalars().all()]
        await db.commit()

        new_tasks, _direct_reply, _usage = await planner.replan(
            rendered_context,
            failure_summary=f"Task '{req['failed_task_description']}' could not be completed: {req['failure_reason']}",
            completed=completed, still_needed=remaining_descriptions,
        )

        new_version_index = latest_version.version_index + 1
        new_pv = PlanVersion(run_id=run_id, version_index=new_version_index, reason=f"Tier 3 replan: {req['failure_reason']}")
        db.add(new_pv)
        await db.flush()
        await _persist_tasks(db, run_id, new_pv.id, new_tasks)
        await db.commit()
        new_pv_id = new_pv.id

    await sse.publish(chat_id, "plan_created", {"run_id": run_id, "plan_version": new_version_index, "reason": new_pv.reason, "plan": {"tasks": new_tasks}})
    return TaskGraph(new_tasks), new_pv_id


async def _finalize_gave_up_run(run_id: str, chat_id: str, reason: str, llm_config) -> None:
    async with SessionLocal() as db:
        run = await db.get(Run, run_id)
        prompt = run.prompt
        run.status = RunStatus.failed
        run.confidence_rate = 0.0
        run.completed_at = _now()
        await db.commit()
    await sse.publish(chat_id, "final_answer", {"run_id": run_id, "answer": None, "error": f"gave up after max replans: {reason}", "status": "failed"})
    try:
        await _write_run_retrospect(run_id, chat_id, prompt, llm_config)
    except Exception:
        logger.exception("retrospect for run %s failed", run_id)
    await sse.publish(chat_id, "done", {"run_id": run_id})


async def _persist_tasks(db: AsyncSession, run_id: str, plan_version_id: str, tasks: list[dict]) -> None:
    for t in tasks:
        db.add(TaskRecord(
            run_id=run_id, plan_version_id=plan_version_id, task_index=t["id"],
            description=t["description"], depends_on=t["depends_on"],
            execution_mode=t["execution"], success_criteria=t["success_criteria"],
            expected_output=t.get("expected_output", ""),
        ))
    await db.flush()


async def _drive_graph(run_id, chat_id, user_id, plan_version_id, graph: TaskGraph, planner, rendered_context, llm_config) -> None:
    sem = asyncio.Semaphore(settings.max_concurrent_tasks_per_run)
    workspace_root = f"{settings.workspaces_dir}/{user_id}"

    async def run_one(graph_task) -> None:
        async with sem:
            async with SessionLocal() as db:
                await _run_task_with_repair_ladder(db, run_id, chat_id, user_id, plan_version_id, graph, graph_task, workspace_root, rendered_context, llm_config)

    while not graph.all_resolved():
        if run_id in _cancelled_runs:
            await _finalize_cancelled_run(run_id, chat_id)
            return
        if run_id in _replan_requests:
            req = _replan_requests.pop(run_id)
            replanned = await _perform_replan(run_id, chat_id, plan_version_id, planner, rendered_context, req)
            if replanned is None:
                await _finalize_gave_up_run(run_id, chat_id, req["failure_reason"], llm_config)
                return
            graph, plan_version_id = replanned
            continue
        ready = graph.ready_tasks()
        await _sync_skipped_tasks(run_id, chat_id, plan_version_id, graph)
        if not ready:
            await asyncio.sleep(0.2)
            continue
        await asyncio.gather(*(run_one(t) for t in ready))

    await _complete_run(run_id, chat_id, graph, llm_config)


async def _sync_skipped_tasks(run_id: str, chat_id: str, plan_version_id: str, graph: TaskGraph) -> None:
    skipped = [t for t in graph.tasks.values() if t.status == "skipped"]
    if not skipped:
        return
    async with SessionLocal() as db:
        result = await db.execute(select(TaskRecord).where(TaskRecord.plan_version_id == plan_version_id, TaskRecord.status != TaskStatus.skipped))
        rows_by_index = {r.task_index: r for r in result.scalars().all()}
        for t in skipped:
            row = rows_by_index.get(t.id)
            if row is None:
                continue
            row.status = TaskStatus.skipped
            row.error = row.error or "a dependency failed or was skipped"
            await sse.publish(chat_id, "task_skipped", {"run_id": run_id, "task_id": t.id})
        await db.commit()


_MAX_PAUSE_CHAIN = 6


def _pause_decision_note(paused: dict, resolved: dict) -> str:
    kind = paused["kind"]
    if kind == "clarification":
        note = f"The user answered your question \"{paused['question']}\": {resolved.get('answer')}. Continue the task now using this answer."
    elif kind == "whitelist_change":
        if resolved.get("approved"):
            note = (
                f"The whitelist change you proposed has been approved AND ALREADY APPLIED — "
                f"the site is whitelisted now. Do NOT call propose_whitelist_change again for this "
                f"site. Check THIS task's success criteria specifically: if getting this approved was "
                f"the entire goal, you are done now — set done=true and report that in result, don't "
                f"invent further steps (like opening the site) that the criteria didn't actually ask "
                f"for. Only continue with more tool calls if the success criteria explicitly requires "
                f"something beyond the approval itself."
            )
        else:
            note = f"Your whitelist change request was declined:\n{to_markdown(resolved)}\nDo not propose the same change again — adjust your approach instead."
    else:
        note = f"Your {kind} request was resolved:\n{to_markdown(resolved)}\nContinue the task now — if approved, proceed with the actual next step (not by repeating the same request); if declined, adjust your approach accordingly."
    return note + " Your tool log from before the pause is below — don't repeat those calls unless one genuinely needs retrying."


def _add_usage(task_row, usage) -> None:
    if usage:
        task_row.prompt_tokens += usage.prompt_tokens
        task_row.completion_tokens += usage.completion_tokens


async def _execute_with_pauses(executor, db, chat_id, task_row, *, repair_guidance, **execute_kwargs):
    """Run the executor, resolving any pauses (clarification/approval) along the way.

    Returns (outcome, accumulated_tool_log), or None if a pause timed out — in
    which case the task row is already marked failed.
    """
    outcome = await executor.execute_task(repair_guidance=repair_guidance, db=db, **execute_kwargs)
    _add_usage(task_row, outcome.usage)
    tool_log = list(outcome.tool_log)
    for _ in range(_MAX_PAUSE_CHAIN):
        if not outcome.paused:
            break
        resolved = await _handle_pause(db, chat_id, task_row, outcome.paused)
        if resolved is None:
            task_row.status = TaskStatus.failed
            task_row.error = "clarification timed out (unattended run)"
            await db.commit()
            await sse.publish(chat_id, "task_failed", {"run_id": task_row.run_id, "task_id": task_row.task_index, "error": task_row.error})
            return None
        note = _pause_decision_note(outcome.paused, resolved)
        outcome = await executor.execute_task(repair_guidance=note, db=db, resume=outcome, **execute_kwargs)
        _add_usage(task_row, outcome.usage)
        tool_log = list(outcome.tool_log)
    return outcome, tool_log


async def _validate_and_record(validator, db, chat_id, task_row, graph_task, outcome, tool_log, *, repaired_action: str | None = None) -> dict:
    await sse.publish(chat_id, "validation_started", {"run_id": task_row.run_id, "task_id": task_row.task_index})
    try:
        verdict, usage = await validator.validate(graph_task.description, graph_task.success_criteria, outcome.result, tool_log, pause_history=task_row.clarification_log)
    except LLMError as exc:
        logger.exception("validator call failed for task %s", task_row.id)
        verdict = {"reason": f"the Validator's model call failed, so the result couldn't be checked: {exc}", "suggested_fix": "retry", "passed": False}
        usage = LLMResponse(content="", prompt_tokens=0, completion_tokens=0)
    task_row.prompt_tokens += usage.prompt_tokens
    task_row.completion_tokens += usage.completion_tokens
    db.add(ValidationAttempt(task_id=task_row.id, passed=verdict["passed"], reason=verdict["reason"], suggested_fix=verdict["suggested_fix"]))
    await db.commit()
    if repaired_action:
        await sse.publish(chat_id, "task_repaired", {"run_id": task_row.run_id, "task_id": task_row.task_index, "action": repaired_action})
    await sse.publish(chat_id, "validation_passed" if verdict["passed"] else "validation_failed", {
        "run_id": task_row.run_id, "task_id": task_row.task_index, **verdict,
        "prompt_tokens": task_row.prompt_tokens, "completion_tokens": task_row.completion_tokens,
    })
    return verdict


async def _mark_completed(db, task_row, graph: TaskGraph, graph_task, outcome) -> None:
    task_row.status = TaskStatus.completed
    task_row.result = outcome.result
    await db.commit()
    graph.tasks[graph_task.id].status = "completed"
    graph.tasks[graph_task.id].result = outcome.result


async def _run_task_with_repair_ladder(db, run_id, chat_id, user_id, plan_version_id, graph: TaskGraph, graph_task, workspace_root, rendered_context: str, llm_config) -> None:
    dependency_outputs = {d: graph.tasks[d].result for d in graph_task.depends_on if d in graph.tasks}
    conversation_history = await _build_conversation_history(db, run_id, chat_id, rendered_context)
    executor = Executor(workspace_root, llm_config)
    validator = Validator(llm_config)
    repairer = Repairer(llm_config)

    result = await db.execute(select(TaskRecord).where(
        TaskRecord.run_id == run_id, TaskRecord.plan_version_id == plan_version_id, TaskRecord.task_index == graph_task.id,
    ))
    task_row = result.scalars().first()
    if task_row is None:
        logger.error(
            "task row not found for run=%s plan_version=%s task_index=%s — skipping this task",
            run_id, plan_version_id, graph_task.id,
        )
        graph.tasks[graph_task.id].status = "failed"
        return
    if run_id in _cancelled_runs:
        task_row.status = TaskStatus.skipped
        task_row.error = "run cancelled"
        await db.commit()
        graph.tasks[graph_task.id].status = "skipped"
        return
    task_row.status = TaskStatus.running
    await db.commit()
    await sse.publish(chat_id, "task_started", {"run_id": run_id, "task_id": task_row.task_index, "task_index": graph_task.id})

    async def on_event(event_name: str, data: dict) -> None:
        if event_name == "tool_result":
            db.add(ToolCall(task_id=task_row.id, tool_name=data["tool"], arguments=data.get("arguments", {}), success=data["success"], output=str(data["output"])))
            await db.commit()
            if data["tool"] == "browser_open" and data["success"]:
                await _auto_note_whitelist_entry(db, user_id, data)
        if event_name in ("tool_call", "tool_result"):
            await sse.publish(chat_id, event_name, {"run_id": run_id, "task_id": task_row.task_index, "skill": data["tool"], **{k: v for k, v in data.items() if k != "tool"}})
        elif event_name == "executor_update":
            await sse.publish(chat_id, "executor_update", {"run_id": run_id, "task_id": task_row.task_index, **data})
        elif event_name == "log":
            await sse.publish(chat_id, "log", {"run_id": run_id, "task_id": task_row.task_index, **data})

    async def execute(validator_feedback, repair_guidance):
        executed = await _execute_with_pauses(
            executor, db, chat_id, task_row, repair_guidance=repair_guidance,
            task_description=graph_task.description, success_criteria=graph_task.success_criteria,
            dependency_outputs=dependency_outputs, validator_feedback=validator_feedback,
            conversation_history=conversation_history,
            run_context={"user_id": user_id, "chat_id": chat_id, "run_id": run_id},
            on_event=on_event,
        )
        if executed is None:
            graph.tasks[graph_task.id].status = "failed"
        return executed

    async def execute_safely(validator_feedback, repair_guidance):
        """Wraps execute() so a failure from the LLM call itself — a connectivity/API error that
        survives _post_chat's own retries — becomes an ordinary failing verdict fed into the same
        tier1/tier2 repair ladder every other kind of failure already goes through, instead of an
        uncaught exception that crashes this task's entire execution (and, since nothing here was
        catching it, silently left the run stuck with no failure recorded at all). A safety net for
        transient upstream errors; oversized tool output is handled separately, by paging in the executor."""
        try:
            return await execute(validator_feedback, repair_guidance), None
        except Exception as exc:
            logger.exception("LLM/tool call failed while executing task %s on run %s", graph_task.id, run_id)
            return None, {"passed": False, "reason": f"the model/tool call itself failed: {exc}", "suggested_fix": "retry — this may be a transient upstream error"}

    validator_feedback = None
    failure_history: list[dict] = []

    for tier1_attempt in range(settings.repair_tier1_retries + 1):
        if tier1_attempt > 0:
            task_row.retry_count += 1
            await sse.publish(chat_id, "retry_started", {"run_id": run_id, "task_id": task_row.task_index})
        executed, call_failure = await execute_safely(validator_feedback, None)
        if call_failure is not None:
            validator_feedback = call_failure
            failure_history.append({"attempt": len(failure_history) + 1, "tier": 1, "feedback": call_failure})
            continue
        if executed is None:
            return
        outcome, tool_log = executed
        verdict = await _validate_and_record(validator, db, chat_id, task_row, graph_task, outcome, tool_log)
        if verdict["passed"]:
            await _mark_completed(db, task_row, graph, graph_task, outcome)
            return
        validator_feedback = verdict
        failure_history.append({"attempt": len(failure_history) + 1, "tier": 1, "feedback": verdict})

    for tier2_attempt in range(settings.repair_tier2_retries + 1):
        await sse.publish(chat_id, "task_repair_started", {"run_id": run_id, "task_id": task_row.task_index})
        try:
            decision = await repairer.repair(graph_task.description, graph_task.success_criteria, failure_history)
        except Exception as exc:
            # Same resilience fix as execute_safely above, applied to the
            # Repairer's own LLM call — treated as the safest possible
            # fallback (give up this tier, let the run-level replan take
            # over) rather than crashing, since there's no other decision
            # to fall back to when the call that would have produced one
            # fails outright.
            logger.exception("repairer LLM call failed for task %s on run %s", graph_task.id, run_id)
            request_replan(run_id, graph_task.description, f"repair step itself failed: {exc}")
            break
        task_row.repair_attempts += 1

        if decision["action"] == "split":
            new_ids = graph.split_task(graph_task.id, decision["subtasks"])
            new_tasks = [
                {"id": i, "description": graph.tasks[i].description, "depends_on": graph.tasks[i].depends_on,
                 "execution": graph.tasks[i].execution, "success_criteria": graph.tasks[i].success_criteria, "split_from": graph_task.id}
                for i in new_ids
            ]
            await sse.publish(chat_id, "task_split", {"run_id": run_id, "task_id": task_row.task_index, "new_tasks": new_tasks})
            task_row.status = TaskStatus.skipped
            task_row.error = "superseded by split"
            await db.commit()
            return
        if decision["action"] == "give_up":
            request_replan(run_id, graph_task.description, validator_feedback["reason"] if validator_feedback else "unknown failure")
            break

        executed, call_failure = await execute_safely(validator_feedback, decision["guidance"])
        if call_failure is not None:
            validator_feedback = call_failure
            failure_history.append({"attempt": len(failure_history) + 1, "tier": 2, "guidance": decision["guidance"], "feedback": call_failure})
            continue
        if executed is None:
            return
        outcome, tool_log = executed
        verdict = await _validate_and_record(validator, db, chat_id, task_row, graph_task, outcome, tool_log, repaired_action=decision["action"])
        if verdict["passed"]:
            await _mark_completed(db, task_row, graph, graph_task, outcome)
            return
        validator_feedback = verdict
        failure_history.append({"attempt": len(failure_history) + 1, "tier": 2, "guidance": decision["guidance"], "feedback": verdict})

    task_row.status = TaskStatus.failed
    task_row.error = validator_feedback["reason"] if validator_feedback else "unknown failure"
    await db.commit()
    graph.tasks[graph_task.id].status = "failed"
    await sse.publish(chat_id, "task_failed", {"run_id": run_id, "task_id": task_row.task_index, "error": task_row.error})

    _failure_notes.setdefault(run_id, []).append({
        "task": graph_task.description, "success_criteria": graph_task.success_criteria,
        "retries": task_row.retry_count, "repair_attempts": task_row.repair_attempts,
        "attempts": failure_history, "last_feedback": validator_feedback,
    })


async def _build_conversation_history(db: AsyncSession, run_id: str, chat_id: str, rendered_context: str) -> str:
    run = await db.get(Run, run_id)
    chat = await db.get(Chat, chat_id)
    result = await db.execute(select(TaskRecord).join(Run, TaskRecord.run_id == Run.id).where(Run.chat_id == chat_id))
    resolved = []
    for row in result.scalars().all():
        for entry in row.clarification_log:
            if entry.get("kind") == "clarification" and entry.get("question"):
                resolved.append(f"Q: {entry['question']}\nA: {entry.get('answer')}")
    resolved_block = "\n\n".join(resolved) if resolved else "(none yet)"
    whitelist_now = await list_whitelist_for_context(db, chat.user_id) if chat else "(unknown)"
    return (
        f"{rendered_context}\n\n"
        f"## Original prompt for this run\n{run.prompt}\n\n"
        f"## Already-answered questions in this chat — do not ask these again\n{resolved_block}\n\n"
        f"## Whitelisted sites RIGHT NOW (refreshed for this attempt — trust this over anything said earlier in this context, including your own prior reasoning)\n{whitelist_now}"
    )


async def _find_prior_answer(db: AsyncSession, chat_id: str, question: str) -> str | None:
    q_tokens = set(tokenize(question))
    if not q_tokens:
        return None
    result = await db.execute(select(TaskRecord).join(Run, TaskRecord.run_id == Run.id).where(Run.chat_id == chat_id))
    best_score, best_answer = 0.0, None
    for row in result.scalars().all():
        for entry in row.clarification_log:
            if entry.get("kind") != "clarification" or not entry.get("question"):
                continue
            e_tokens = set(tokenize(entry["question"]))
            if not e_tokens:
                continue
            overlap = len(q_tokens & e_tokens) / len(q_tokens | e_tokens)
            if overlap > best_score:
                best_score, best_answer = overlap, entry.get("answer")
    return best_answer if best_score >= 0.6 else None


async def _auto_note_whitelist_entry(db, user_id: str, tool_result_data: dict) -> None:
    from app.tools.browser import parse_whitelist_pattern

    url = (tool_result_data.get("arguments") or {}).get("url", "")
    host = urlparse(url).hostname
    title_match = re.search(r"Title: '(.*?)'", str(tool_result_data.get("output", "")))
    if not host or not title_match:
        return
    title = title_match.group(1).strip()
    if not title:
        return

    result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == user_id))
    for entry in result.scalars().all():
        if entry.note:
            continue
        _scheme, p_host, _port, _path = parse_whitelist_pattern(entry.pattern)
        if host == p_host or host.endswith("." + p_host):
            entry.note = f"Page title on first access: {title}"
            await db.commit()
            return


async def _apply_whitelist_change(db, run_id: str, paused: dict) -> None:
    try:
        run = await db.get(Run, run_id)
        chat = await db.get(Chat, run.chat_id) if run else None
        if chat is None:
            return
        from app.tools.browser import dedup_key

        action, pattern = paused.get("action"), paused.get("pattern")
        if action == "add" and pattern:
            result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == chat.user_id))
            already_covered = any(dedup_key(e.pattern) == dedup_key(pattern) for e in result.scalars().all())
            if not already_covered:
                db.add(WhitelistEntry(user_id=chat.user_id, pattern=pattern, note=paused.get("note"), name=paused.get("name"), added_by="llm"))
        elif action == "remove" and pattern:
            result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == chat.user_id))
            for entry in result.scalars().all():
                if dedup_key(entry.pattern) == dedup_key(pattern):
                    await db.delete(entry)
        elif action == "modify" and pattern and paused.get("new_pattern"):
            result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == chat.user_id))
            for entry in result.scalars().all():
                if dedup_key(entry.pattern) == dedup_key(pattern):
                    entry.pattern = paused["new_pattern"]
        await db.commit()
        await sse.publish(chat.id, "log", {"run_id": run_id, "message": f"whitelist {action}: {pattern}"})
    except Exception:
        logger.exception("failed to apply whitelist change for run %s: %s", run_id, paused)


async def _handle_pause(db, chat_id, task_row: TaskRecord, paused: dict) -> dict | None:
    if paused.get("kind") == "clarification":
        prior_answer = await _find_prior_answer(db, chat_id, paused.get("question", ""))
        if prior_answer is not None:
            entry = {**paused, "answer": prior_answer, "deduped": True, "resolved_at": _now().isoformat()}
            task_row.clarification_log = [*task_row.clarification_log, entry]
            await db.commit()
            await sse.publish(chat_id, "clarification_logged", {"run_id": task_row.run_id, "task_id": task_row.task_index, "entry": entry})
            return {"answer": prior_answer}

    if paused.get("kind") == "whitelist_change":
        from app.tools.browser import dedup_key

        action, pattern = paused.get("action"), paused.get("pattern")
        if action == "add" and pattern:
            run = await db.get(Run, task_row.run_id)
            chat = await db.get(Chat, run.chat_id) if run else None
            if chat is not None:
                result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == chat.user_id))
                already_covered = any(dedup_key(e.pattern) == dedup_key(pattern) for e in result.scalars().all())
                if already_covered:
                    entry = {**paused, "approved": True, "already_whitelisted": True, "resolved_at": _now().isoformat()}
                    task_row.clarification_log = [*task_row.clarification_log, entry]
                    await db.commit()
                    await sse.publish(chat_id, "clarification_logged", {"run_id": task_row.run_id, "task_id": task_row.task_index, "entry": entry})
                    return {"approved": True, "already_whitelisted": True}

    task_row.status = TaskStatus.awaiting_input
    task_row.pending_input = paused
    await db.commit()
    await sse.publish(chat_id, "input_required", {"run_id": task_row.run_id, "task_id": task_row.task_index, "pause_id": uuid.uuid4().hex, **paused})

    payload = await wait_for_input_or_timeout(task_row.id, CLARIFICATION_TIMEOUT_SECONDS)
    if payload.get("timed_out"):
        return None

    if paused.get("kind") == "whitelist_change" and payload.get("approved"):
        await _apply_whitelist_change(db, task_row.run_id, paused)

    entry = {**paused, **payload, "resolved_at": _now().isoformat()}
    task_row.clarification_log = [*task_row.clarification_log, entry]
    task_row.pending_input = None
    task_row.status = TaskStatus.running
    await db.commit()
    await sse.publish(chat_id, "clarification_logged", {"run_id": task_row.run_id, "task_id": task_row.task_index, "entry": entry})
    return payload


async def _write_run_retrospect(run_id: str, chat_id: str, prompt: str, llm_config) -> None:
    failures = _failure_notes.get(run_id)
    if not failures:
        return
    filename = await Retrospector(settings.retrospects_dir, llm_config).write_retrospect(prompt, failures)
    await sse.publish(chat_id, "retrospect_created", {"run_id": run_id, "file": filename})


async def _capture_run_skill(run_id: str, chat_id: str, run_prompt: str, final_answer: str, llm_config) -> None:
    async with SessionLocal() as db:
        writer = SkillWriter(settings.skills_dir, llm_config)
        result = await writer.capture_from_run(db, run_prompt, final_answer)
        await sse.publish(chat_id, "log", {"run_id": run_id, "message": f"captured as skill: {result}"})


async def _complete_run(run_id: str, chat_id: str, graph: TaskGraph, llm_config) -> None:
    async with SessionLocal() as db:
        run = await db.get(Run, run_id)
        completed = sum(1 for t in graph.tasks.values() if t.status == "completed")
        total = len(graph.tasks)
        confidence = completed / total if total else 0.0

        raw_results = "\n".join(t.result for t in graph.tasks.values() if t.status == "completed" and t.result)

        final_answer = raw_results
        if raw_results:
            try:
                llm = LLMClient(llm_config)
                system = (
                    "Write a brief, natural-language summary of what was accomplished, for the user "
                    "who asked for it. Plain prose, not a list of task names — describe the outcome, "
                    "not the process."
                )
                streamed_chunks: list[str] = []

                async def on_token(chunk: str) -> None:
                    streamed_chunks.append(chunk)
                    await sse.publish(chat_id, "token", {"run_id": run_id, "delta": chunk})

                final_answer = await llm.stream_text(system, f"What was accomplished:\n{raw_results}", on_token=on_token)
            except Exception:
                logger.exception("final answer synthesis failed for run %s, using raw task results instead", run_id)
                final_answer = raw_results

        run.confidence_rate = confidence
        run.status = RunStatus.completed if confidence == 1.0 else RunStatus.failed
        run.final_answer = final_answer
        run.completed_at = _now()
        await db.commit()
        failed_count = sum(1 for t in graph.tasks.values() if t.status == "failed")
        skipped_count = sum(1 for t in graph.tasks.values() if t.status == "skipped")
        error = None if confidence == 1.0 else f"{failed_count} task(s) failed, {skipped_count} skipped"
        await sse.publish(chat_id, "final_answer", {
            "run_id": run_id, "answer": run.final_answer, "error": error, "status": run.status.value,
            "planning_prompt_tokens": run.planning_prompt_tokens, "planning_completion_tokens": run.planning_completion_tokens,
        })

        try:
            if confidence == 1.0:
                await _capture_run_skill(run_id, chat_id, run.prompt, final_answer, llm_config)
            else:
                await _write_run_retrospect(run_id, chat_id, run.prompt, llm_config)
        except Exception:
            logger.exception("end-of-run skill/retrospect step failed for run %s", run_id)

        await sse.publish(chat_id, "done", {"run_id": run_id})
