// A "run" is one prompt being worked on. Everything the UI shows about a run comes from two sources:
// the history API (runFromHistory) and the live SSE stream (applyRunEvent). Both produce the same shape.

export const ACTIVE_STATUSES = ["starting", "memory", "planning", "running", "cancelling"];

export function newRun(clientId = null, now = Date.now()) {
  return {
    clientId,
    runId: null,
    status: "starting",
    startedAt: now,
    finishedAt: null,
    activity: "Sending to SOMA",
    activityAt: now,
    lastEventAt: now,
    replanning: false,
    memory: null,
    planVersions: [],
    streamingAnswer: "",
    finalAnswer: null,
    error: null,
    retrospectSaved: false,
    logs: [],
    planningPromptTokens: 0,
    planningCompletionTokens: 0
  };
}

function newTask(t) {
  return {
    id: t.id,
    description: t.description,
    depends_on: t.depends_on || [],
    execution: t.execution,
    success_criteria: t.success_criteria,
    split_from: t.split_from ?? null,
    status: "pending",
    toolCalls: [],
    validation: null,
    pendingInput: null,
    clarificationLog: [],
    prompt_tokens: 0,
    completion_tokens: 0,
    retry_count: 0,
    repair_attempts: 0
  };
}

const shorten = (text, max) => text && text.length > max ? `${text.slice(0, max - 1)}…` : text || "";

function hostOf(url) {
  try {
    return new URL(url).hostname;
  } catch {
    return shorten(String(url || "a page"), 40);
  }
}

// Turns a tool call into the sentence shown in the live activity line.
export function describeToolCall(tool, args = {}) {
  switch (tool) {
    case "browser_open":
      return `Opening ${hostOf(args.url)}`;
    case "browser_read":
      return "Reading the page";
    case "browser_act":
      return args.action ? `Browser: ${args.action.replace("_", " ")}` : "Using the browser";
    case "browser_close":
      return "Closing the browser";
    case "read_file":
      return `Reading ${shorten(args.path, 40)}`;
    case "write_file":
      return `Writing ${shorten(args.path, 40)}`;
    case "list_dir":
    case "find_files":
    case "search_text":
      return "Looking through the workspace";
    case "list_runs":
    case "get_task_info":
      return "Checking on other runs";
    case "propose_whitelist_change":
      return "Asking to whitelist a site";
    default:
      return tool.includes("__") ? `Using ${tool.split("__")[1]}` : `Using ${tool}`;
  }
}

function lastIndexWhere(items, test) {
  for (let i = items.length - 1; i >= 0; i--) if (test(items[i])) return i;
  return -1;
}

function patchTask(run, taskId, patch) {
  const versionIndex = run.planVersions.length - 1;
  if (versionIndex < 0) return run;
  const version = run.planVersions[versionIndex];
  const taskIndex = version.tasks.findIndex(t => t.id === taskId);
  if (taskIndex < 0) return run;
  const task = version.tasks[taskIndex];
  const tasks = version.tasks.slice();
  tasks[taskIndex] = { ...task, ...(typeof patch === "function" ? patch(task) : patch) };
  const planVersions = run.planVersions.slice();
  planVersions[versionIndex] = { ...version, tasks };
  return { ...run, planVersions };
}

const taskLabel = (run, taskId) => {
  const version = run.planVersions[run.planVersions.length - 1];
  const task = version?.tasks.find(t => t.id === taskId);
  return task ? `Task ${taskId} · ${shorten(task.description, 46)}` : `Task ${taskId}`;
};

const toPlainStatus = data => data.status === "cancelled" ? "cancelled" : data.error ? "error" : "done";

// Returns a new run with the event applied (only the parts that changed are copied). Unknown events are ignored.
export function applyRunEvent(run, name, data, now = Date.now()) {
  const say = (r, activity) => ({ ...r, activity, activityAt: now });
  const next = applyEvent(run, name, data, now, say);
  return next === run ? run : { ...next, lastEventAt: now };
}

function applyEvent(run, name, data, now, say) {
  switch (name) {
    case "chat_started":
      return say({ ...run, runId: run.runId ?? data.run_id }, "Getting started");
    case "memory_loaded": {
      const memory = { skills: data.matched_skills || 0, retrospects: data.matched_retrospects || 0 };
      const recalled = memory.skills + memory.retrospects > 0;
      return say({ ...run, status: "memory", memory }, recalled ? "Recalling skills and lessons from before" : "Checking memory");
    }
    case "planning_started":
      return say({ ...run, status: "planning" }, "Planning the approach");
    case "plan_created": {
      const tasks = (data.plan?.tasks || []).map(newTask);
      const planVersions = [...run.planVersions, { versionIndex: data.plan_version ?? run.planVersions.length, reason: data.reason, tasks }];
      return say({ ...run, status: "running", replanning: false, planVersions }, `Plan ready · ${tasks.length} task${tasks.length === 1 ? "" : "s"}`);
    }
    case "task_started":
      return say(patchTask(run, data.task_id, { status: "running" }), `${taskLabel(run, data.task_id)} · starting`);
    case "executor_update":
      return say(patchTask(run, data.task_id, { currentRound: data.round }), `${taskLabel(run, data.task_id)} · thinking${data.round > 1 ? ` (round ${data.round})` : ""}`);
    case "log": {
      const logs = [...run.logs, { message: data.message, taskId: data.task_id, at: now }].slice(-100);
      return say({ ...run, logs }, data.message);
    }
    case "tool_call": {
      const call = { skill: data.skill, arguments: data.arguments, success: null, output: null };
      return say(patchTask(run, data.task_id, t => ({ toolCalls: [...t.toolCalls, call] })), describeToolCall(data.skill, data.arguments));
    }
    case "tool_result": {
      const patched = patchTask(run, data.task_id, t => {
        const index = lastIndexWhere(t.toolCalls, c => c.skill === data.skill && c.success === null);
        if (index < 0) return {};
        const toolCalls = t.toolCalls.slice();
        toolCalls[index] = { ...toolCalls[index], success: data.success };
        return { toolCalls };
      });
      return say(patched, `${describeToolCall(data.skill, data.arguments)} · ${data.success ? "done" : "hit an error"}`);
    }
    case "validation_started":
      return say(patchTask(run, data.task_id, { status: "validating" }), `${taskLabel(run, data.task_id)} · checking the result`);
    case "validation_passed":
      return say(patchTask(run, data.task_id, t => ({
        status: "completed",
        validation: { passed: true },
        prompt_tokens: data.prompt_tokens ?? t.prompt_tokens,
        completion_tokens: data.completion_tokens ?? t.completion_tokens
      })), `${taskLabel(run, data.task_id)} · done`);
    case "validation_failed":
      return say(patchTask(run, data.task_id, { validation: { passed: false, reason: data.reason } }), `${taskLabel(run, data.task_id)} · not quite right`);
    case "retry_started":
      return say(patchTask(run, data.task_id, t => ({ status: "retrying", retry_count: (t.retry_count || 0) + 1 })), `${taskLabel(run, data.task_id)} · trying again`);
    case "task_repair_started":
      return say(patchTask(run, data.task_id, { status: "repairing" }), `${taskLabel(run, data.task_id)} · rethinking the approach`);
    case "task_repaired":
      return patchTask(run, data.task_id, t => ({ repair_attempts: (t.repair_attempts || 0) + 1 }));
    case "task_split": {
      const withOriginalMarked = patchTask(run, data.task_id, { status: "split" });
      const versionIndex = withOriginalMarked.planVersions.length - 1;
      if (versionIndex < 0) return withOriginalMarked;
      const planVersions = withOriginalMarked.planVersions.slice();
      planVersions[versionIndex] = { ...planVersions[versionIndex], tasks: [...planVersions[versionIndex].tasks, ...(data.new_tasks || []).map(newTask)] };
      return say({ ...withOriginalMarked, planVersions }, `${taskLabel(run, data.task_id)} · splitting into smaller steps`);
    }
    case "task_skipped":
      return patchTask(run, data.task_id, { status: "skipped" });
    case "input_required": {
      const { run_id, task_id, kind, ...rest } = data;
      return say(patchTask(run, task_id, { status: "awaiting_input", pendingInput: { kind, ...rest } }), "Waiting for your answer");
    }
    case "clarification_logged":
      return patchTask(run, data.task_id, t => ({ clarificationLog: [...(t.clarificationLog || []), data.entry] }));
    case "task_failed":
      return say(patchTask(run, data.task_id, { status: data.status || "failed", error: data.error }), `${taskLabel(run, data.task_id)} · failed`);
    case "replan_started":
      return say({ ...run, replanning: true }, "Revising the plan");
    case "token":
      return say({ ...run, streamingAnswer: run.streamingAnswer + (data.delta || "") }, "Writing the answer");
    case "final_answer":
      return {
        ...run,
        finalAnswer: data.answer,
        error: data.error || null,
        status: toPlainStatus(data),
        finishedAt: now,
        activity: "",
        planningPromptTokens: data.planning_prompt_tokens ?? run.planningPromptTokens,
        planningCompletionTokens: data.planning_completion_tokens ?? run.planningCompletionTokens
      };
    case "retrospect_created":
      return { ...run, retrospectSaved: true };
    default:
      return run;
  }
}

// Applies a batch of [name, data] SSE events. Events for a run this page doesn't know yet come back
// in `orphaned` so the caller can replay them once the run is registered.
export function applyEvents(runs, events, now = Date.now()) {
  let next = runs;
  const orphaned = [];
  for (const [name, data] of events) {
    const index = next.findIndex(r => r.runId && r.runId === data.run_id);
    if (index === -1) {
      orphaned.push([name, data]);
      continue;
    }
    const updated = applyRunEvent(next[index], name, data, now);
    if (updated !== next[index]) {
      if (next === runs) next = runs.slice();
      next[index] = updated;
    }
  }
  return { runs: next, orphaned };
}

// Gives the run this page created its server id. If a history reload already added that run (the send
// beat the first history fetch), the page's own copy wins so the run isn't listed twice.
export function attachRunId(runs, clientId, runId) {
  return runs.map(r => r.clientId === clientId ? { ...r, runId } : r).filter(r => r.clientId === clientId || r.runId !== runId);
}

// ---- history API -> run ----

const HISTORY_STATUS = { completed: "done", failed: "error", cancelled: "cancelled" };

function taskFromHistory(t) {
  const lastValidation = t.validations?.length ? t.validations[t.validations.length - 1] : null;
  return {
    id: t.task_index,
    description: t.description,
    depends_on: t.depends_on,
    execution: t.execution_mode,
    success_criteria: t.success_criteria,
    status: t.status,
    result: t.result,
    error: t.error,
    retry_count: t.retry_count,
    repair_attempts: t.repair_attempts,
    split_from: t.split_from,
    prompt_tokens: t.prompt_tokens,
    completion_tokens: t.completion_tokens,
    pendingInput: t.pending_input,
    clarificationLog: t.clarification_log || [],
    toolCalls: (t.tool_calls || []).map(c => ({ skill: c.skill, arguments: c.arguments, success: c.success, output: c.output })),
    validation: lastValidation ? { passed: lastValidation.passed, reason: lastValidation.reason } : null
  };
}

export function runFromHistory(run) {
  const startedAt = Date.parse(run.created_at) || Date.now();
  const finishedAt = run.completed_at ? Date.parse(run.completed_at) : null;
  return {
    ...newRun(null, startedAt),
    lastEventAt: Date.now(),
    runId: run.id,
    status: HISTORY_STATUS[run.status] || run.status,
    finishedAt,
    activity: "",
    planVersions: run.plan_versions.map(pv => ({ versionIndex: pv.version_index, reason: pv.reason, tasks: pv.tasks.map(taskFromHistory) })),
    finalAnswer: run.final_answer,
    error: run.error,
    planningPromptTokens: run.planning_prompt_tokens || 0,
    planningCompletionTokens: run.planning_completion_tokens || 0
  };
}

// Combines a fresh history snapshot with what this page already knows. A run that is still working
// on both sides keeps its live copy (its activity line and timers); a finished one takes the server's
// copy but keeps its clientId, which is what ties it to the message that started it. Runs the snapshot
// doesn't contain are kept: either the send hasn't been answered yet (no runId), or the snapshot was
// fetched before the run existed and arrived late.
export function mergeRuns(restored, current) {
  const byRunId = new Map(current.filter(r => r.runId).map(r => [r.runId, r]));
  const restoredIds = new Set(restored.map(r => r.runId));
  const merged = restored.map(run => {
    const existing = byRunId.get(run.runId);
    if (!existing) return run;
    if (ACTIVE_STATUSES.includes(existing.status) && ACTIVE_STATUSES.includes(run.status)) return existing;
    return { ...run, clientId: existing.clientId };
  });
  return [...merged, ...current.filter(r => !r.runId || !restoredIds.has(r.runId))];
}

// ---- derived numbers ----

export function summarizeRun(run) {
  const tasks = run.planVersions.flatMap(v => v.tasks);
  const tokensIn = tasks.reduce((sum, t) => sum + (t.prompt_tokens || 0), run.planningPromptTokens);
  const tokensOut = tasks.reduce((sum, t) => sum + (t.completion_tokens || 0), run.planningCompletionTokens);
  return {
    tasks: tasks.length,
    completed: tasks.filter(t => t.status === "completed").length,
    tokensIn,
    tokensOut,
    seconds: run.finishedAt ? Math.max(0, Math.round((run.finishedAt - run.startedAt) / 1000)) : null
  };
}

export function formatDuration(totalSeconds) {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return minutes > 0 ? `${minutes}m ${String(seconds).padStart(2, "0")}s` : `${seconds}s`;
}
