import { useEffect, useState } from "react";
import { PieChart, Pie, Cell, Tooltip, ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Legend } from "recharts";
import { api } from "../api/client.js";
const GREEN = "rgb(84 185 72)";
const ORANGE = "rgb(251 176 52)";
const RED = "rgb(239 65 53)";
const CORAL = "rgb(241 90 41)";
const BLUE = "rgb(78 132 196)";
const GRAY = "rgb(148 163 184)";
const TASK_STATUS_COLORS = {
  completed: GREEN,
  failed: RED,
  skipped: GRAY,
  running: BLUE,
  pending: ORANGE,
  awaiting_input: CORAL
};
const RUN_STATUS_COLORS = {
  completed: GREEN,
  failed: RED,
  cancelled: GRAY,
  running: BLUE,
  planning: ORANGE,
  awaiting_input: CORAL
};
function StatCard({
  label,
  value,
  sub
}) {
  return <div className="border border-line rounded-lg bg-bg-panel px-4 py-3">
      <div className="text-2xl text-secondary-bright font-medium leading-tight">{value}</div>
      <div className="text-xs text-text-faint mt-0.5">{label}</div>
      {sub && <div className="text-[10px] text-text-faint/70 mt-0.5">{sub}</div>}
    </div>;
}
function formatTokens(n) {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}
function StatusPie({
  title,
  byStatus,
  colors
}) {
  const data = Object.entries(byStatus || {}).map(([status, count]) => ({
    name: status,
    value: count
  }));
  const total = data.reduce((a, d) => a + d.value, 0);
  if (total === 0) {
    return <div className="border border-line rounded-lg bg-bg-panel p-4 flex flex-col items-center justify-center h-64">
        <div className="text-sm text-secondary-bright mb-2 self-start">{title}</div>
        <div className="text-text-faint text-xs">no data yet</div>
      </div>;
  }
  return <div className="border border-line rounded-lg bg-bg-panel p-4">
      <div className="text-sm text-secondary-bright mb-2">{title}</div>
      <ResponsiveContainer width="100%" height={200}>
        <PieChart>
          <Pie data={data} dataKey="value" nameKey="name" cx="50%" cy="50%" innerRadius={45} outerRadius={75} paddingAngle={2}>
            {data.map(d => <Cell key={d.name} fill={colors[d.name] || GRAY} />)}
          </Pie>
          <Tooltip contentStyle={{
          background: "rgb(var(--color-bg-raised))",
          border: "1px solid rgb(var(--color-line))",
          borderRadius: 6,
          fontSize: 12
        }} />
        </PieChart>
      </ResponsiveContainer>
      <div className="flex flex-wrap gap-x-3 gap-y-1 justify-center mt-1">
        {data.map(d => <div key={d.name} className="flex items-center gap-1.5 text-[11px] text-text-faint">
            <span className="inline-block w-2 h-2 rounded-full" style={{
          background: colors[d.name] || GRAY
        }} />
            {d.name} ({d.value})
          </div>)}
      </div>
    </div>;
}
function ToolUsageList({
  tools
}) {
  const max = Math.max(1, ...tools.map(t => t.count));
  return <div className="border border-line rounded-lg bg-bg-panel p-4">
      <div className="text-sm text-secondary-bright mb-1">tool usage</div>
      {tools.length > 0 && <div className="text-[10px] text-text-faint mb-3">bar length = share of total calls · bar color + % = success rate</div>}
      {tools.length === 0 && <div className="text-text-faint text-xs">no tool calls yet</div>}
      <div className="space-y-2">
        {tools.map(t => <div key={t.tool} className="flex items-center gap-2">
            <span className="text-xs text-text w-28 truncate shrink-0">{t.tool}</span>
            <div className="flex-1 h-2 rounded-full bg-bg-raised overflow-hidden">
              <div className="h-full" style={{
            width: `${t.count / max * 100}%`,
            background: t.success_rate >= 0.8 ? GREEN : t.success_rate >= 0.5 ? ORANGE : RED
          }} />
            </div>
            <span className="text-[11px] text-text-faint w-32 text-right shrink-0">
              {t.count} calls · {Math.round(t.success_rate * 100)}% success
            </span>
          </div>)}
      </div>
    </div>;
}
export default function MetricsPage() {
  const [data, setData] = useState(null);
  useEffect(() => {
    api.metrics?.summary ? api.metrics.summary().then(setData) : fetch("/api/metrics/summary").then(r => r.json()).then(setData);
  }, []);
  if (!data) {
    return <div className="h-full flex items-center justify-center">
        <div className="text-text-faint text-sm">loading metrics...</div>
      </div>;
  }
  const totalTasksResolved = (data.tasks.by_status.completed || 0) + (data.tasks.by_status.failed || 0) + (data.tasks.by_status.skipped || 0);
  const successRate = totalTasksResolved > 0 ? Math.round((data.tasks.by_status.completed || 0) / totalTasksResolved * 100) : null;
  return <div className="h-full overflow-y-auto p-6">
      <h1 className="text-lg text-secondary-bright mb-1">metrics</h1>
      <p className="text-text-faint text-xs mb-5">everything SOMA has done, across every chat and run.</p>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-5">
        <StatCard label="total tokens" value={formatTokens(data.total_tokens)} sub={`${formatTokens(data.total_prompt_tokens)} in / ${formatTokens(data.total_completion_tokens)} out`} />
        <StatCard label="estimated cost" value={data.estimated_cost_usd > 0 ? data.convert_cost_to_inr ? `₹${data.estimated_cost_inr.toFixed(2)}` : `$${data.estimated_cost_usd.toFixed(4)}` : "—"} sub={data.estimated_cost_usd > 0 ? data.convert_cost_to_inr ? `$${data.estimated_cost_usd.toFixed(4)} · @₹${data.usd_to_inr_rate}/USD` : undefined : "set cost per 1M token rates in Settings"} />
        <StatCard label="tasks created" value={data.tasks.total} />
        <StatCard label="task success rate" value={successRate !== null ? `${successRate}%` : "—"} sub={`${data.tasks.by_status.completed || 0} completed, ${data.tasks.by_status.failed || 0} failed`} />
        <StatCard label="runs" value={data.runs.total} sub={data.runs.avg_confidence_rate != null ? `avg confidence ${Math.round(data.runs.avg_confidence_rate * 100)}%` : undefined} />
        <StatCard label="clarification pauses" value={data.clarifications.total_pauses_resolved} sub={`${data.clarifications.clarification_tasks} dedicated ask-tasks`} />
        <StatCard label="replans triggered" value={data.replans_triggered} sub="Tier 3 of the repair ladder" />
        <StatCard label="avg retries / repairs" value={`${data.avg_retry_count.toFixed(1)} / ${data.avg_repair_attempts.toFixed(1)}`} sub="per task" />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-5">
        <StatusPie title="tasks by status" byStatus={data.tasks.by_status} colors={TASK_STATUS_COLORS} />
        <StatusPie title="runs by status" byStatus={data.runs.by_status} colors={RUN_STATUS_COLORS} />
      </div>

      <div className="border border-line rounded-lg bg-bg-panel p-4 mb-5">
        <div className="text-sm text-secondary-bright mb-2">tokens over time (last 14 days)</div>
        {data.tokens_over_time.length === 0 ? <div className="text-text-faint text-xs">no activity in this window</div> : <ResponsiveContainer width="100%" height={220}>
            <LineChart data={data.tokens_over_time}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--color-line))" />
              <XAxis dataKey="date" tick={{
            fontSize: 10,
            fill: "rgb(var(--color-text-faint))"
          }} />
              <YAxis tick={{
            fontSize: 10,
            fill: "rgb(var(--color-text-faint))"
          }} />
              <Tooltip contentStyle={{
            background: "rgb(var(--color-bg-raised))",
            border: "1px solid rgb(var(--color-line))",
            borderRadius: 6,
            fontSize: 12
          }} />
              <Legend wrapperStyle={{
            fontSize: 11
          }} />
              <Line type="monotone" dataKey="prompt_tokens" name="input tokens" stroke={BLUE} strokeWidth={2} dot={false} />
              <Line type="monotone" dataKey="completion_tokens" name="output tokens" stroke={ORANGE} strokeWidth={2} dot={false} />
            </LineChart>
          </ResponsiveContainer>}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <ToolUsageList tools={data.top_tools} />
        <div className="border border-line rounded-lg bg-bg-panel p-4 space-y-2.5">
          <div className="text-sm text-secondary-bright mb-1">library growth</div>
          <div className="flex justify-between text-xs">
            <span className="text-text-faint">skills approved</span>
            <span className="text-text">{data.skills.approved}</span>
          </div>
          <div className="flex justify-between text-xs">
            <span className="text-text-faint">skill drafts awaiting approval</span>
            <span className={data.skills.pending_approval > 0 ? "text-ink-orange" : "text-text"}>{data.skills.pending_approval}</span>
          </div>
          <div className="flex justify-between text-xs">
            <span className="text-text-faint">retrospects written</span>
            <span className="text-text">{data.retrospects_written}</span>
          </div>
          <div className="flex justify-between text-xs">
            <span className="text-text-faint">scheduled jobs</span>
            <span className="text-text">{data.scheduled_jobs.enabled} enabled / {data.scheduled_jobs.total} total</span>
          </div>
        </div>
      </div>
    </div>;
}
