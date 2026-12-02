import { describe, expect, it } from "vitest";
import { applyEvents, applyRunEvent, attachRunId, describeToolCall, formatDuration, mergeRuns, newRun, runFromHistory, summarizeRun } from "./runEvents.js";

const plan = tasks => ({ plan: { tasks }, plan_version: 0, reason: "initial plan" });
const task = (id, extra = {}) => ({ id, description: `task ${id}`, depends_on: [], execution: "blocking", success_criteria: "c", ...extra });

function play(events, start = { ...newRun("c1", 1000), runId: "r1" }) {
  return events.reduce((run, [name, data], i) => applyRunEvent(run, name, { run_id: "r1", ...data }, 2000 + i), start);
}

describe("applyRunEvent", () => {
  it("walks a run through planning, tasks, validation and the final answer", () => {
    const run = play([
      ["planning_started", {}],
      ["plan_created", plan([task(1), task(2, { depends_on: [1] })])],
      ["task_started", { task_id: 1 }],
      ["validation_started", { task_id: 1 }],
      ["validation_passed", { task_id: 1, prompt_tokens: 10, completion_tokens: 4 }],
      ["final_answer", { answer: "done!", error: null, status: "completed", planning_prompt_tokens: 5, planning_completion_tokens: 2 }]
    ]);
    const [first, second] = run.planVersions[0].tasks;
    expect(first).toMatchObject({ status: "completed", prompt_tokens: 10, completion_tokens: 4 });
    expect(second.status).toBe("pending");
    expect(run).toMatchObject({ status: "done", finalAnswer: "done!", activity: "" });
    expect(summarizeRun(run)).toMatchObject({ tasks: 2, completed: 1, tokensIn: 15, tokensOut: 6 });
  });

  it("only copies what changed, so unrelated tasks keep their identity", () => {
    const before = play([["plan_created", plan([task(1), task(2)])]]);
    const after = applyRunEvent(before, "task_started", { run_id: "r1", task_id: 1 });
    expect(after.planVersions[0].tasks[1]).toBe(before.planVersions[0].tasks[1]);
    expect(after.planVersions[0].tasks[0]).not.toBe(before.planVersions[0].tasks[0]);
    expect(before.planVersions[0].tasks[0].status).toBe("pending"); // the old state is untouched
  });

  it("adds split subtasks as they arrive (the event carries the full tasks)", () => {
    const run = play([
      ["plan_created", plan([task(1)])],
      ["task_split", { task_id: 1, new_tasks: [task(2, { split_from: 1 }), task(3, { depends_on: [2], split_from: 1 })] }]
    ]);
    const tasks = run.planVersions[0].tasks;
    expect(tasks.map(t => [t.id, t.status])).toEqual([[1, "split"], [2, "pending"], [3, "pending"]]);
    expect(tasks[2]).toMatchObject({ depends_on: [2], split_from: 1 });
  });

  it("records what memory recalled from the counts in the event", () => {
    const run = play([["memory_loaded", { matched_skills: 2, matched_retrospects: 1 }]]);
    expect(run.memory).toEqual({ skills: 2, retrospects: 1 });
    expect(run.activity).toMatch(/Recalling/);
  });

  it("marks the newest matching tool call finished, even with repeated calls to one tool", () => {
    const run = play([
      ["plan_created", plan([task(1)])],
      ["tool_call", { task_id: 1, skill: "browser_read", arguments: {} }],
      ["tool_result", { task_id: 1, skill: "browser_read", success: true }],
      ["tool_call", { task_id: 1, skill: "browser_read", arguments: {} }]
    ]);
    expect(run.planVersions[0].tasks[0].toolCalls.map(c => c.success)).toEqual([true, null]);
  });

  it("tracks retries, repairs, awaiting input and failures", () => {
    const run = play([
      ["plan_created", plan([task(1)])],
      ["retry_started", { task_id: 1 }],
      ["task_repaired", { task_id: 1 }],
      ["input_required", { task_id: 1, kind: "clarification", question: "which?", options: [] }],
      ["task_failed", { task_id: 1, error: "nope" }]
    ]);
    expect(run.planVersions[0].tasks[0]).toMatchObject({ status: "failed", error: "nope", retry_count: 1, repair_attempts: 1 });
    expect(run.planVersions[0].tasks[0].pendingInput).toMatchObject({ kind: "clarification", question: "which?" });
  });

  it("streams the answer token by token and finishes with the final text", () => {
    const run = play([["token", { delta: "Hel" }], ["token", { delta: "lo" }]]);
    expect(run.streamingAnswer).toBe("Hello");
    expect(play([["final_answer", { answer: "x", error: "boom", status: "failed" }]]).status).toBe("error");
    expect(play([["final_answer", { answer: null, error: null, status: "cancelled" }]]).status).toBe("cancelled");
  });

  it("keeps a live activity line and the time it last heard from the run", () => {
    const run = play([["plan_created", plan([task(1)])], ["tool_call", { task_id: 1, skill: "browser_open", arguments: { url: "https://app.example.com/portal/home" } }]]);
    expect(run.activity).toBe("Opening app.example.com");
    expect(run.lastEventAt).toBe(2001);
  });

  it("ignores events it doesn't know and events for tasks that don't exist", () => {
    const run = play([["plan_created", plan([task(1)])]]);
    expect(applyRunEvent(run, "something_new", { run_id: "r1" })).toBe(run);
    expect(applyRunEvent(run, "task_started", { run_id: "r1", task_id: 99 }).planVersions).toBe(run.planVersions);
  });
});

describe("applyEvents / attachRunId (several runs at once in one chat)", () => {
  const runs = [{ ...newRun("a"), runId: "r1" }, { ...newRun("b"), runId: "r2" }];

  it("routes each event to its own run", () => {
    const { runs: next, orphaned } = applyEvents(runs, [["planning_started", { run_id: "r2" }], ["token", { run_id: "r1", delta: "hi" }]]);
    expect(next[0].streamingAnswer).toBe("hi");
    expect(next[1].status).toBe("planning");
    expect(orphaned).toEqual([]);
  });

  it("hands back events for runs it hasn't seen yet, so they can be replayed once the run is registered", () => {
    const pending = [newRun("c")];
    const { runs: same, orphaned } = applyEvents(pending, [["planning_started", { run_id: "r9" }]]);
    expect(same).toBe(pending);
    expect(orphaned).toHaveLength(1);
    const attached = attachRunId(pending, "c", "r9");
    expect(applyEvents(attached, orphaned).runs[0].status).toBe("planning");
  });
});

describe("attachRunId when the history reload already knows the run", () => {
  it("keeps the page's own copy and drops the restored duplicate, so the run and its message appear once", () => {
    const restored = { ...runFromHistory({ id: "r9", status: "running", created_at: "2026-01-01T00:00:00Z", plan_versions: [] }) };
    const own = newRun("c9");
    const attached = attachRunId([restored, own], "c9", "r9");
    expect(attached).toHaveLength(1);
    expect(attached[0]).toMatchObject({ clientId: "c9", runId: "r9" });
  });
});

describe("runFromHistory", () => {
  it("maps the history payload, including tool calls and timing", () => {
    const run = runFromHistory({
      id: "r1", status: "completed", final_answer: "ok", error: null, created_at: "2026-01-01T00:00:00Z", completed_at: "2026-01-01T00:00:14Z",
      planning_prompt_tokens: 3, planning_completion_tokens: 1,
      plan_versions: [{ version_index: 0, reason: "initial plan", tasks: [{
        task_index: 1, description: "d", depends_on: [], execution_mode: "blocking", success_criteria: "c", status: "completed", result: "r",
        tool_calls: [{ skill: "list_dir", arguments: {}, success: true, output: "x" }], validations: [{ passed: true, reason: "ok" }]
      }] }]
    });
    expect(run).toMatchObject({ runId: "r1", status: "done", finalAnswer: "ok" });
    expect(run.planVersions[0].tasks[0].toolCalls[0].skill).toBe("list_dir");
    expect(summarizeRun(run).seconds).toBe(14);
  });
});

describe("mergeRuns", () => {
  const history = (id, status) => runFromHistory({ id, status, final_answer: null, error: null, created_at: "2026-01-01T00:00:00Z", plan_versions: [] });

  it("keeps the live copy of a run that is still working, so its activity line and timers survive a resync", () => {
    const live = { ...newRun("c1"), runId: "r1", status: "running", activity: "Task 1 · thinking" };
    const merged = mergeRuns([history("r1", "running")], [live]);
    expect(merged[0]).toBe(live);
  });

  it("takes the server's copy of a finished run but keeps its clientId (that links it to the user's message)", () => {
    const live = { ...newRun("c1"), runId: "r1", status: "running" };
    const [merged] = mergeRuns([history("r1", "completed")], [live]);
    expect(merged).toMatchObject({ runId: "r1", status: "done", clientId: "c1" });
  });

  it("keeps sends the server hasn't answered yet, after the restored runs", () => {
    const unsent = newRun("c2");
    const merged = mergeRuns([history("r1", "completed")], [unsent]);
    expect(merged.map(r => r.runId)).toEqual(["r1", null]);
    expect(merged[1]).toBe(unsent);
  });

  it("keeps a run the snapshot doesn't contain because the snapshot was fetched before the send and arrived late", () => {
    const sentAfterSnapshot = { ...newRun("c1"), runId: "r-new", status: "running" };
    const merged = mergeRuns([history("r-old", "completed")], [sentAfterSnapshot]);
    expect(merged.map(r => r.runId)).toEqual(["r-old", "r-new"]);
    expect(merged[1]).toBe(sentAfterSnapshot);
  });

  it("doesn't look stalled just because a restored run started a while ago", () => {
    const restored = history("r1", "running");
    expect(Date.now() - restored.lastEventAt).toBeLessThan(1000);
  });
});

describe("small helpers", () => {
  it("describes tool calls in plain words", () => {
    expect(describeToolCall("write_file", { path: "notes.md" })).toBe("Writing notes.md");
    expect(describeToolCall("notes__search", {})).toBe("Using search");
    expect(describeToolCall("browser_act", { action: "double_click" })).toBe("Browser: double click");
  });

  it("formats durations", () => {
    expect(formatDuration(9)).toBe("9s");
    expect(formatDuration(75)).toBe("1m 15s");
  });
});
