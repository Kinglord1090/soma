function formatTokens(n) {
  if (n >= 1000) return `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k`;
  return String(n);
}
export default function ContextUsageBar({
  usage,
  onToggleBreakdown,
  breakdownOpen
}) {
  const usedTokens = usage.used_tokens ?? Math.round(usage.used_chars / 4);
  const limitTokens = usage.limit_tokens ?? Math.round(usage.limit_chars / 4);
  const rawPct = usedTokens / limitTokens * 100;
  const pct = usedTokens > 0 ? Math.min(100, Math.round(rawPct)) : 0;
  const isFull = pct >= 100;
  return <button onClick={onToggleBreakdown} className={`flex items-center gap-2 shrink-0 rounded px-1 -mx-1 transition-colors ${breakdownOpen ? "bg-bg-raised" : "hover:bg-bg-raised/60"}`} title="click for a breakdown of what's using context">
      <div className="w-24 h-1.5 rounded-full bg-bg-raised overflow-hidden">
        <div className={`h-full transition-all duration-700 ease-out ${isFull ? "bg-ink-red" : "bg-secondary"}`} style={{
        width: `${pct}%`
      }} />
      </div>
      <span className={`text-[11px] tabular-nums transition-colors duration-700 ${isFull ? "text-ink-red" : "text-text-faint"}`}>
        {pct}% context ({formatTokens(usedTokens)}/{formatTokens(limitTokens)})
        {usage.has_dropped_older_context && " (trimmed)"}
      </span>
    </button>;
}
