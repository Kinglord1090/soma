import { memo, useEffect, useRef, useState } from "react";
import { useTicker } from "../hooks.js";
import { ACTIVE_STATUSES, formatDuration, summarizeRun } from "../runEvents.js";
import Icon from "./Icon.jsx";
import TaskGraph from "./TaskGraph.jsx";

export { ACTIVE_STATUSES };

// No word from the run for this long and we say so, instead of leaving the user wondering.
const STALL_SECONDS = 30;

function TypingDots() {
  return <span className="inline-flex gap-0.5 ml-1 align-middle" aria-hidden>
      {[0, 1, 2].map(i => <span key={i} className="w-1 h-1 rounded-full bg-secondary animate-dot-bounce" style={{ animationDelay: `${i * 0.16}s` }} />)}
    </span>;
}

function RunPanel({ run, onRespond, onCancel }) {
  const isActive = ACTIVE_STATUSES.includes(run.status);
  const [collapsed, setCollapsed] = useState(false);
  const logEndRef = useRef(null);
  const now = useTicker(isActive);

  useEffect(() => {
    if (!isActive) setCollapsed(true);
  }, [isActive]);
  useEffect(() => {
    logEndRef.current?.scrollIntoView({ block: "end" });
  }, [run.logs.length]);

  const summary = summarizeRun(run);
  const waitingOnYou = run.planVersions.some(v => v.tasks.some(t => t.status === "awaiting_input"));
  const secondsSinceNews = Math.max(0, Math.round((now - run.lastEventAt) / 1000));
  const stalled = isActive && !waitingOnYou && secondsSinceNews >= STALL_SECONDS;
  const elapsed = formatDuration(Math.max(0, Math.round(((run.finishedAt ?? now) - run.startedAt) / 1000)));
  const tokens = summary.tokensIn + summary.tokensOut;
  const hasDetails = run.planVersions.length > 0 || run.logs.length > 0 || Boolean(run.error) || Boolean(run.memory?.skills + run.memory?.retrospects);

  let headline;
  if (isActive) headline = run.status === "cancelling" ? "cancelling" : run.replanning ? "revising the plan" : "SOMA is on it";
  else if (run.status === "done") headline = `✓ done in ${elapsed}`;
  else if (run.status === "cancelled") headline = `cancelled after ${elapsed}`;
  else headline = `stopped after ${elapsed}`;

  const dotClass = run.status === "done" ? "bg-accent-green" : run.status === "error" || run.status === "cancelled" ? "bg-accent-red" : run.status === "cancelling" ? "bg-text-faint animate-pulse" : "bg-accent-orange animate-pulse";

  return <div className="animate-fade-up border border-line rounded-lg bg-bg-panel overflow-hidden">
      <div role="button" tabIndex={0} onClick={() => setCollapsed(c => !c)} aria-expanded={!collapsed} onKeyDown={e => {
      if (e.target !== e.currentTarget || (e.key !== "Enter" && e.key !== " ")) return; // not for the cancel button inside
      e.preventDefault();
      setCollapsed(c => !c);
    }} className="w-full flex items-center gap-3 px-4 py-2.5 text-left hover:bg-bg-raised/60 transition-colors cursor-pointer">
        <span className={`inline-block w-1.5 h-1.5 rounded-full shrink-0 ${dotClass}`} />
        <div className="min-w-0 flex-1">
          <div className="text-xs text-text-muted">
            {headline}
            {isActive && !waitingOnYou && <TypingDots />}
            {isActive && <span className="text-text-faint ml-2">{elapsed}</span>}
          </div>
          {isActive && (run.activity || waitingOnYou) && <div className={`text-[11px] truncate ${stalled || waitingOnYou ? "text-ink-orange" : "text-text-faint"}`}>
              {waitingOnYou ? "waiting for your answer below" : stalled ? `still working, the model is taking a while (${secondsSinceNews}s since the last update)` : run.activity}
            </div>}
        </div>
        <div className="flex items-center gap-2 shrink-0 text-[11px] text-text-faint">
          {summary.tasks > 0 && <span>{summary.completed}/{summary.tasks} tasks</span>}
          {run.planVersions.length > 1 && <span className="text-ink-coral">replanned {run.planVersions.length - 1}×</span>}
          {!isActive && tokens > 0 && <span>{tokens.toLocaleString()} tokens</span>}
          {isActive && run.runId && <button type="button" onClick={e => {
          e.stopPropagation();
          onCancel?.(run.runId);
        }} className="text-ink-red border border-ink-red/60 rounded px-2 py-0.5 hover:bg-accent-red/10 transition-colors">
              cancel
            </button>}
          <Icon className="text-text-faint">{collapsed ? "▸" : "▾"}</Icon>
        </div>
      </div>

      {isActive && <div className="h-0.5 bg-bg-raised overflow-hidden">
          <div className="h-full w-1/4 bg-secondary/60 animate-shimmer" />
        </div>}

      {!collapsed && hasDetails && <div className="px-4 pb-4 pt-3 space-y-4">
          {run.memory && run.memory.skills + run.memory.retrospects > 0 && <div className="text-xs text-text-faint">
              recalled {run.memory.skills} skill{run.memory.skills === 1 ? "" : "s"} and {run.memory.retrospects} lesson{run.memory.retrospects === 1 ? "" : "s"} from earlier runs
            </div>}

          {run.planVersions.map((version, i) => <div key={version.versionIndex} className={i > 0 ? "pt-3 border-t border-line" : ""}>
              <div className="flex items-center gap-2 mb-2 text-[11px]">
                <span className={`px-1.5 py-0.5 rounded border ${i === run.planVersions.length - 1 ? "border-secondary-dim text-secondary-bright bg-secondary-dim/30" : "border-line text-text-faint"}`}>
                  plan v{i + 1}
                  {i === run.planVersions.length - 1 && run.planVersions.length > 1 ? " (current)" : ""}
                  {i < run.planVersions.length - 1 ? " (superseded)" : ""}
                </span>
                {i > 0 && version.reason && <span className="text-text-faint truncate" title={version.reason}>revised because: {version.reason}</span>}
              </div>
              {version.tasks.length > 0 && <TaskGraph tasks={version.tasks} onRespond={(taskId, kind, payload) => onRespond(taskId, kind, payload, run.runId)} />}
            </div>)}

          {run.logs.length > 0 && <div className="border border-line rounded bg-bg-raised/50">
              <div className="px-2 py-1 text-[10px] text-text-faint uppercase tracking-wide border-b border-line">activity</div>
              <div className="max-h-28 overflow-y-auto px-2 py-1.5 space-y-0.5">
                {run.logs.map((entry, i) => <div key={i} className="text-[11px] text-text-faint font-mono truncate">{entry.message}</div>)}
                <div ref={logEndRef} />
              </div>
            </div>}

          {run.error && <div className="text-ink-red text-sm">error: {run.error}</div>}

          {(run.retrospectSaved || tokens > 0) && <div className="flex items-center gap-3 text-[10px] text-text-faint pt-1">
              {run.retrospectSaved && <span className="text-ink-green">✓ lesson saved for next time</span>}
              {tokens > 0 && <span>{summary.tokensIn.toLocaleString()} in / {summary.tokensOut.toLocaleString()} out tokens</span>}
            </div>}
        </div>}
    </div>;
}

export default memo(RunPanel);
