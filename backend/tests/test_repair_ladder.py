"""Characterization tests for engine._run_task_with_repair_ladder.

No database or LLM: the session, Executor, Validator, Repairer, SSE bus and
skill/retrospect writers are all faked, so these pin down the ladder's control
flow (retry, recheck, repair, split, give_up, pause handling).
"""
from types import SimpleNamespace

import pytest

from app.agents.executor import ExecutorOutcome
from app.agents.llm_client import LLMResponse
from app.models import TaskStatus
from app.runtime import engine
from app.runtime.task_graph import TaskGraph

USAGE = LLMResponse(content="", prompt_tokens=1, completion_tokens=1)
PASS = {"passed": True, "reason": "ok", "suggested_fix": ""}
FAIL = {"passed": False, "reason": "bad", "suggested_fix": "fix it"}


def outcome(result="r", paused=None, tool_log=None):
    return ExecutorOutcome(result=result, tool_log=tool_log or [], usage=USAGE, paused=paused)


class FakeDB:
    def __init__(self, task_row):
        self.task_row = task_row
        self.added = []

    async def execute(self, _stmt):
        row = self.task_row
        return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: row))

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        pass


class Script:
    """Feeds queued return values to a fake agent method and records calls."""

    def __init__(self, values):
        self.values = list(values)
        self.calls = []

    async def __call__(self, *args, **kwargs):
        self.calls.append(kwargs or args)
        value = self.values.pop(0)
        if isinstance(value, BaseException):
            raise value
        return value


@pytest.fixture
def harness(monkeypatch):
    events = []
    payloads = {}

    async def publish(chat_id, name, data):
        events.append(name)
        payloads[name] = data

    async def noop(*a, **k):
        return None

    async def history(*a, **k):
        return "ctx"

    monkeypatch.setattr(engine.sse, "publish", publish)
    monkeypatch.setattr(engine, "_build_conversation_history", history)
    monkeypatch.setattr(engine.settings, "repair_tier1_retries", 1)
    monkeypatch.setattr(engine.settings, "repair_tier2_retries", 1)
    engine._replan_requests.clear()
    engine._failure_notes.clear()

    def build(executor_results, validations, repairs=(), pause_results=()):
        row = SimpleNamespace(
            id="t1", run_id="r1", task_index=1, status=None, error=None, result=None,
            retry_count=0, repair_attempts=0, prompt_tokens=0, completion_tokens=0,
            clarification_log=[], pending_input=None,
        )
        ex, val, rep = Script(executor_results), Script(validations), Script(repairs)
        pauses = Script(pause_results)
        monkeypatch.setattr(engine, "Executor", lambda *a, **k: SimpleNamespace(execute_task=ex))
        monkeypatch.setattr(
            engine, "Validator", lambda *a, **k: SimpleNamespace(validate=lambda *x, **y: _v(val)),
        )
        monkeypatch.setattr(engine, "Repairer", lambda *a, **k: SimpleNamespace(repair=rep))
        monkeypatch.setattr(engine, "_handle_pause", lambda *a, **k: pauses())
        graph = TaskGraph([{"id": 1, "description": "d", "depends_on": [], "execution": "blocking", "success_criteria": "c"}])
        return row, graph, ex, val, rep

    async def _v(script):
        return (await script(), USAGE)

    async def run(row, graph):
        await engine._run_task_with_repair_ladder(
            FakeDB(row), "r1", "c1", "u1", "pv1", graph, graph.tasks[1], "/ws", "ctx", None,
        )

    return SimpleNamespace(build=build, run=run, events=events, payloads=payloads)


async def test_passes_first_try(harness):
    row, graph, ex, val, _ = harness.build([outcome("done")], [PASS])
    await harness.run(row, graph)
    assert row.status == TaskStatus.completed and row.result == "done"
    assert graph.tasks[1].status == "completed"
    assert len(ex.calls) == 1 and len(val.calls) == 1


async def test_tier1_retry_then_pass(harness):
    row, graph, ex, val, _ = harness.build([outcome("a"), outcome("b")], [FAIL, PASS])
    await harness.run(row, graph)
    assert row.status == TaskStatus.completed and row.result == "b"
    assert row.retry_count == 1
    assert ex.calls[1]["validator_feedback"] == FAIL


async def test_no_revalidation_after_tier1_exhausted(harness):
    # tier1 fails twice -> goes straight to the repairer, the same outcome is not re-validated
    row, graph, ex, val, rep = harness.build(
        [outcome("a"), outcome("b")], [FAIL, FAIL], repairs=[{"action": "give_up"}],
    )
    await harness.run(row, graph)
    assert len(val.calls) == 2 and len(rep.calls) == 1
    assert row.status == TaskStatus.failed


async def test_repairer_gets_real_attempt_history(harness):
    f1, f2 = {**FAIL, "reason": "first"}, {**FAIL, "reason": "second"}
    row, graph, ex, val, rep = harness.build(
        [outcome("a"), outcome("b")], [f1, f2], repairs=[{"action": "give_up"}],
    )
    await harness.run(row, graph)
    history = rep.calls[0][2]
    assert [h["feedback"]["reason"] for h in history] == ["first", "second"]
    assert [h["tier"] for h in history] == [1, 1]


async def test_tokens_counted_across_pause_resumes(harness):
    paused = {"kind": "clarification", "question": "q"}
    row, graph, ex, val, _ = harness.build(
        [outcome("partial", paused=paused), outcome("final")], [PASS], pause_results=[{"answer": "A"}],
    )
    await harness.run(row, graph)
    # 2 executor calls (1+1 prompt tokens) + 1 validator call (1)
    assert row.prompt_tokens == 3 and row.completion_tokens == 3


async def test_tier2_guidance_then_pass(harness):
    row, graph, ex, val, rep = harness.build(
        [outcome("a"), outcome("b"), outcome("c")],
        [FAIL, FAIL, PASS],
        repairs=[{"action": "retry", "guidance": "try x"}],
    )
    await harness.run(row, graph)
    assert row.status == TaskStatus.completed and row.result == "c"
    assert row.repair_attempts == 1
    assert ex.calls[2]["repair_guidance"] == "try x"
    assert "task_repaired" in harness.events


async def test_tier2_split(harness, monkeypatch):
    row, graph, ex, val, rep = harness.build(
        [outcome("a"), outcome("b")], [FAIL, FAIL],
        repairs=[{"action": "split", "subtasks": [
            {"description": "s1", "success_criteria": "c"}, {"description": "s2", "success_criteria": "c"}]}],
    )
    await harness.run(row, graph)
    assert row.status == TaskStatus.skipped and row.error == "superseded by split"
    assert "task_split" in harness.events
    new_tasks = harness.payloads["task_split"]["new_tasks"]  # the UI adds these to the plan as they arrive
    assert [t["description"] for t in new_tasks] == ["s1", "s2"]
    assert new_tasks[1]["depends_on"] == [new_tasks[0]["id"]] and all(t["split_from"] == 1 for t in new_tasks)


async def test_give_up_requests_replan_and_fails(harness):
    row, graph, ex, val, rep = harness.build(
        [outcome("a"), outcome("b")], [FAIL, FAIL],
        repairs=[{"action": "give_up"}],
    )
    await harness.run(row, graph)
    assert row.status == TaskStatus.failed and row.error == "bad"
    assert "r1" in engine._replan_requests
    assert graph.tasks[1].status == "failed"
    assert "retrospect_created" not in harness.events  # the lesson is written once, when the run ends
    (note,) = engine._failure_notes["r1"]
    assert note["task"] == "d"
    assert [a["feedback"]["reason"] for a in note["attempts"]] == ["bad", "bad"]


async def test_all_tiers_exhausted_fails(harness):
    row, graph, ex, val, rep = harness.build(
        [outcome("a"), outcome("b"), outcome("c"), outcome("d")],
        [FAIL, FAIL, FAIL, FAIL],
        repairs=[{"action": "retry", "guidance": "g1"}, {"action": "retry", "guidance": "g2"}],
    )
    await harness.run(row, graph)
    assert row.status == TaskStatus.failed
    assert row.repair_attempts == 2


async def test_pause_resolved_then_task_passes(harness):
    paused = {"kind": "clarification", "question": "which?"}
    row, graph, ex, val, _ = harness.build(
        [outcome("partial", paused=paused, tool_log=[{"tool": "t", "success": True}]), outcome("final")],
        [PASS], pause_results=[{"answer": "A"}],
    )
    await harness.run(row, graph)
    assert row.status == TaskStatus.completed and row.result == "final"
    note = ex.calls[1]["repair_guidance"]
    assert "which?" in note and "A" in note
    assert ex.calls[1]["resume"].paused == paused  # continues the paused attempt, tool log and all


async def test_pause_timeout_fails_task(harness):
    paused = {"kind": "clarification", "question": "which?"}
    row, graph, ex, val, _ = harness.build([outcome("p", paused=paused)], [], pause_results=[None])
    await harness.run(row, graph)
    assert row.status == TaskStatus.failed and "timed out" in row.error
    assert graph.tasks[1].status == "failed"
    assert "task_failed" in harness.events and not val.calls


async def test_a_failed_validator_call_is_a_failed_verdict_not_a_crashed_run(harness):
    from app.agents.llm_client import LLMError

    row, graph, ex, val, _ = harness.build([outcome("a"), outcome("b")], [LLMError("model down"), PASS])
    await harness.run(row, graph)
    assert row.status == TaskStatus.completed and row.result == "b"
    assert "couldn't be checked" in ex.calls[1]["validator_feedback"]["reason"]
