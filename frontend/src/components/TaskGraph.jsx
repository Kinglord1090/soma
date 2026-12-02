import { memo, useState } from "react";
import TaskDAG from "./TaskDAG.jsx";
import Icon from "./Icon.jsx";
import { useToast } from "./Toasts.jsx";
const STATUS_ICON = {
  pending: {
    icon: "○",
    cls: "text-text-faint"
  },
  running: {
    spinner: "border-ink-orange"
  },
  validating: {
    spinner: "border-ink-secondary"
  },
  retrying: {
    spinner: "border-ink-orange"
  },
  repairing: {
    spinner: "border-ink-orange"
  },
  awaiting_input: {
    icon: "⚠",
    cls: "text-ink-orange animate-pulse"
  },
  split: {
    icon: "⑂",
    cls: "text-ink-secondary"
  },
  skipped: {
    icon: "⤳",
    cls: "text-text-faint"
  },
  completed: {
    icon: "✓",
    cls: "text-ink-green animate-pop"
  },
  failed: {
    icon: "✗",
    cls: "text-ink-red"
  },
  cancelled: {
    icon: "⊘",
    cls: "text-ink-red"
  }
};
// Working states get a spinning ring; everything else keeps its glyph.
function StatusGlyph({ status }) {
  const style = STATUS_ICON[status] || STATUS_ICON.pending;
  if (style.spinner) {
    return <Icon><span className={`inline-block w-3 h-3 rounded-full border-2 border-t-transparent animate-spin ${style.spinner}`} /></Icon>;
  }
  return <Icon className={style.cls}>{style.icon}</Icon>;
}
function formatArgs(args) {
  if (!args || typeof args !== "object" || Object.keys(args).length === 0) return "";
  return Object.entries(args).map(([k, v]) => {
    let val = typeof v === "string" ? v : JSON.stringify(v);
    if (val.length > 100) val = val.slice(0, 100) + "…";
    return `${k}=${val}`;
  }).join(", ");
}
function formatLogEntry(entry) {
  if (entry.kind === "clarification") {
    return {
      prompt: entry.question,
      response: entry.timed_out ? "(timed out, no answer)" : entry.answer
    };
  }
  if (entry.kind === "whitelist_change") {
    const p = entry;
    const prompt = `${p.action || ""} ${p.pattern || ""}${p.new_pattern ? ` → ${p.new_pattern}` : ""}`.trim();
    return {
      prompt,
      response: entry.timed_out ? "(timed out)" : entry.approved ? "approved" : "declined"
    };
  }
  const prompt = `${entry.skill || ""}(${formatArgs(entry.arguments)})`;
  return {
    prompt,
    response: entry.timed_out ? "(timed out)" : entry.approved ? "approved" : "declined"
  };
}
function PendingInputCard({
  task,
  onRespond,
  interactive = true
}) {
  const toast = useToast();
  const [answer, setAnswer] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(null);
  const input = task.pendingInput;
  if (!input) return null;
  if (!interactive) {
    const label = input.kind === "clarification" ? input.question : `${input.kind}: ${input.pattern || input.action || ""}`;
    return <div className="mx-3 mb-3 px-3 py-2.5 rounded border border-line bg-bg-raised/40 text-xs text-text-faint">
        was awaiting input — {label} (never resolved)
      </div>;
  }
  const submit = async (kind, payload, label) => {
    if (submitting || submitted) return;
    setSubmitting(true);
    try {
      await onRespond(task.id, kind, payload);
      setSubmitted(label);
    } catch (err) {
      setSubmitting(false);
      toast(`Couldn't send your response: ${err.message}`, "error");
      return;
    }
    setSubmitting(false);
  };
  if (submitted) {
    return <div className="mx-3 mb-3 px-3 py-2.5 rounded border border-ink-green/50 bg-accent-green/5 text-xs">
        <span className="text-ink-green">✓ {submitted} — waiting for SOMA to continue...</span>
      </div>;
  }
  if (input.kind === "clarification") {
    const hasOptions = input.options && input.options.length > 0;
    return <div className="mx-3 mb-3 px-3 py-2.5 rounded border border-ink-orange/50 bg-accent-orange/5 text-xs space-y-2">
        <div className="text-ink-orange">needs your input:</div>
        <div className="text-text">{input.question}</div>
        {hasOptions && <div className="flex flex-wrap gap-2">
            {input.options.map(opt => <button key={opt} onClick={() => submit("clarification", {
          answer: opt
        }, `"${opt}"`)} disabled={submitting} className="px-3 py-1 rounded border border-ink-secondary/70 text-ink-secondary hover:bg-ink-secondary/10 disabled:opacity-40">
                {opt}
              </button>)}
          </div>}
        <div className="flex gap-2">
          <input autoFocus={!hasOptions} value={answer} disabled={submitting} onChange={e => setAnswer(e.target.value)} aria-label="your answer" onKeyDown={e => e.key === "Enter" && !e.nativeEvent.isComposing && e.keyCode !== 229 && answer.trim() && submit("clarification", {
          answer
        }, `"${answer}"`)} placeholder={hasOptions ? "or type your own answer..." : "your answer..."} className="flex-1 bg-bg-raised border border-line rounded px-2 py-1 text-text placeholder:text-text-faint focus:outline-none focus:border-ink-secondary disabled:opacity-60" />
          <button onClick={() => answer.trim() && submit("clarification", {
          answer
        }, `"${answer}"`)} disabled={!answer.trim() || submitting} className="px-3 py-1 rounded border border-ink-secondary/70 text-ink-secondary hover:bg-ink-secondary/10 disabled:opacity-40">
            {submitting ? "sending..." : "answer"}
          </button>
        </div>
      </div>;
  }
  if (input.kind === "whitelist_change") {
    const p = input;
    return <div className="mx-3 mb-3 px-3 py-2.5 rounded border border-ink-orange/50 bg-accent-orange/5 text-xs space-y-2">
        <div className="text-ink-orange flex items-center gap-2">
          proposed whitelist change needs your approval:
        </div>
        <code className="block text-text-muted break-words">
          {p.action} {p.pattern} {p.new_pattern ? `→ ${p.new_pattern}` : ""} {p.note ? `(${p.note})` : ""}
        </code>
        <div className="flex gap-2">
          <button onClick={() => submit("whitelist_change", {
          approved: true
        }, "approved")} disabled={submitting} className="px-3 py-1 rounded border border-ink-green/70 text-ink-green hover:bg-accent-green/10 disabled:opacity-40">
            {submitting ? "sending..." : "approve"}
          </button>
          <button onClick={() => submit("whitelist_change", {
          approved: false
        }, "declined")} disabled={submitting} className="px-3 py-1 rounded border border-ink-red/70 text-ink-red hover:bg-accent-red/10 disabled:opacity-40">
            decline
          </button>
        </div>
      </div>;
  }
  return <div className="mx-3 mb-3 px-3 py-2.5 rounded border border-ink-orange/50 bg-accent-orange/5 text-xs space-y-2">
      <div className="text-ink-orange">risky command needs your confirmation:</div>
      <code className="block text-text-muted break-words">
        {input.skill}({formatArgs(input.arguments)})
      </code>
      <div className="flex gap-2">
        <button onClick={() => submit("confirmation", {
        approved: true
      }, "approved")} disabled={submitting} className="px-3 py-1 rounded border border-ink-green/70 text-ink-green hover:bg-accent-green/10 disabled:opacity-40">
          {submitting ? "sending..." : "approve"}
        </button>
        <button onClick={() => submit("confirmation", {
        approved: false
      }, "declined")} disabled={submitting} className="px-3 py-1 rounded border border-ink-red/70 text-ink-red hover:bg-accent-red/10 disabled:opacity-40">
          decline
        </button>
      </div>
    </div>;
}
const TaskNode = memo(function TaskNode({
  task,
  onRespond,
  interactive = true
}) {
  const [open, setOpen] = useState(false);
  const hasTokens = (task.prompt_tokens || 0) + (task.completion_tokens || 0) > 0;
  return <div className={`animate-fade-up border rounded-md bg-bg-raised/60 overflow-hidden ${task.status === "awaiting_input" ? "border-ink-orange/60" : "border-line"}`}>
      <button onClick={() => setOpen(o => !o)} aria-expanded={open} className="w-full flex items-center gap-2.5 px-3 py-2 text-left hover:bg-bg-raised transition-colors">
        <StatusGlyph status={task.status} />
        <span className="text-xs text-text-faint w-5 shrink-0">#{task.id}</span>
        <span className="text-sm text-text flex-1 truncate">{task.description}</span>
        {task.split_from != null && <span className="text-[10px] text-ink-secondary border border-ink-secondary/60 rounded px-1.5 py-0.5">
            split from #{task.split_from}
          </span>}
        {task.status === "running" && task.currentRound > 1 && <span className="text-[10px] text-text-faint">round {task.currentRound}</span>}
        {task.retry_count > 0 && <span className="text-[10px] text-ink-orange border border-ink-orange/40 rounded px-1.5 py-0.5">
            retry {task.retry_count}
          </span>}
        {task.repair_attempts > 0 && <span className="text-[10px] text-ink-orange border border-ink-orange/60 rounded px-1.5 py-0.5">
            repaired
          </span>}
        {hasTokens && <span className="text-[10px] text-text-faint border border-line rounded px-1.5 py-0.5">
            {task.prompt_tokens || 0}/{task.completion_tokens || 0} tok
          </span>}
        <span className="text-[10px] uppercase tracking-wide text-text-faint border border-line rounded px-1.5 py-0.5">
          {task.execution}
        </span>
        <Icon className="text-text-faint">{open ? "−" : "+"}</Icon>
      </button>

      {task.status === "awaiting_input" && <PendingInputCard key={task.pendingInput?.pause_id || `${task.pendingInput?.kind}-${task.pendingInput?.question || task.pendingInput?.pattern || task.pendingInput?.skill}`} task={task} onRespond={onRespond} interactive={interactive} />}

      {open && <div className="px-3 pb-3 pt-1 border-t border-line space-y-2 text-xs">
          {task.success_criteria && <div>
              <span className="text-text-faint">success criteria: </span>
              <span className="text-text-muted">{task.success_criteria}</span>
            </div>}
          {task.depends_on?.length > 0 && <div>
              <span className="text-text-faint">depends on: </span>
              <span className="text-text-muted">{task.depends_on.map(d => `#${d}`).join(", ")}</span>
            </div>}
          {task.clarificationLog?.length > 0 && <div className="space-y-1.5">
              <span className="text-text-faint">pause/resume history: </span>
              {task.clarificationLog.map((entry, i) => {
          const {
            prompt,
            response
          } = formatLogEntry(entry);
          return <div key={i} className="pl-2 border-l-2 border-ink-orange/50">
                    <div className="text-text-muted">{prompt}</div>
                    <div className="text-ink-orange">→ {response}</div>
                  </div>;
        })}
            </div>}
          {task.toolCalls?.map((tc, i) => <div key={i} className="pl-2 border-l-2 border-ink-secondary">
              <div className="text-ink-secondary">
                → {tc.skill}
                {tc.arguments && <span className="text-text-muted">({formatArgs(tc.arguments)})</span>}{" "}
                <span className={tc.success === null ? "text-text-faint" : tc.success ? "text-ink-green" : "text-ink-red"}>
                  {tc.success === null ? "…" : tc.success ? "ok" : "failed"}
                </span>
              </div>
              {tc.output && <div className="text-text-muted whitespace-pre-wrap break-words">{tc.output}</div>}
            </div>)}
          {task.validation && <div className={`pl-2 border-l-2 ${task.validation.passed ? "border-ink-green" : "border-ink-red"}`}>
              <div className={task.validation.passed ? "text-ink-green" : "text-ink-red"}>
                validation: {task.validation.passed ? "passed" : "failed"}
              </div>
              {task.validation.reason && <div className="text-text-muted">{task.validation.reason}</div>}
            </div>}
          {task.result && <div>
              <span className="text-text-faint">result: </span>
              <span className="text-text-muted whitespace-pre-wrap break-words">{task.result}</span>
            </div>}
          {task.error && task.status === "failed" && <div className="text-ink-red">error: {task.error}</div>}
          {hasTokens && <div className="text-text-faint">
              tokens: {task.prompt_tokens || 0} in / {task.completion_tokens || 0} out
            </div>}
        </div>}
    </div>;
});
export default memo(function TaskGraph({
  tasks,
  onRespond,
  showDag = true,
  interactive = true
}) {
  if (!tasks?.length) return null;
  return <div className="space-y-2">
      {showDag && tasks.length > 1 && <TaskDAG tasks={tasks} />}
      <div className="space-y-1.5">
        {tasks.map(t => <TaskNode key={t.id} task={t} onRespond={onRespond} interactive={interactive} />)}
      </div>
    </div>;
});
