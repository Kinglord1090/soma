import { useState } from "react";
const CATEGORY_LABEL = {
  system_instructions: "System instructions",
  tool_definitions: "Tool definitions",
  memories: "Memories",
  skills_and_retrospects: "Matched skills & retrospects",
  whitelist: "Whitelist",
  chat_history: "Chat history"
};
const COMPACTABLE = "chat_history";
function fmt(n) {
  if (n >= 1000) return `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k`;
  return String(n);
}
export default function ContextBreakdownPanel({
  breakdown,
  onSummarize,
  onDropOlderContext,
  onCopyContext,
  onClose
}) {
  const [justSummarized, setJustSummarized] = useState(false);
  const [justDropped, setJustDropped] = useState(false);
  const [justCopied, setJustCopied] = useState(false);
  const runSummarize = async () => {
    if (!(await onSummarize())) return;
    setJustSummarized(true);
    setTimeout(() => setJustSummarized(false), 2000);
  };
  const runCopyContext = async () => {
    if (!(await onCopyContext())) return;
    setJustCopied(true);
    setTimeout(() => setJustCopied(false), 2000);
  };
  const runDropOlderContext = async () => {
    if (!(await onDropOlderContext())) return;
    setJustDropped(true);
    setTimeout(() => setJustDropped(false), 2000);
  };
  if (!breakdown) return null;
  const windowTokens = breakdown.context_window_tokens;
  const reserved = breakdown.reserved_for_response_tokens;
  const used = breakdown.used_total_tokens;
  const remaining = breakdown.remaining_tokens;
  const categories = breakdown.categories;
  const isSummarized = breakdown.is_summarized;
  const segments = [...Object.entries(categories).map(([key, tokens]) => ({
    key,
    tokens,
    pct: tokens / windowTokens * 100
  })), {
    key: "reserved",
    tokens: reserved,
    pct: reserved / windowTokens * 100
  }];
  return (
    // A modal <dialog> traps focus, closes on Escape and hands focus back to what opened it.
    <dialog
      ref={el => el && !el.open && el.showModal()}
      aria-label="context window"
      className="m-auto w-[calc(100%-2rem)] max-w-md border border-line rounded-lg bg-bg-panel text-text shadow-lg p-0 backdrop:bg-black/40"
      onClose={onClose}
      onClick={e => e.target === e.currentTarget && onClose()}
    >
      <div className="p-4">
      <div className="flex items-center justify-between mb-3">
        <span className="text-xs text-text-faint uppercase tracking-wide">context window</span>
        <button onClick={onClose} aria-label="close" className="text-text-faint hover:text-text-muted text-sm leading-none">
          ×
        </button>
      </div>

      <div className="text-sm text-text mb-1">
        {fmt(used)} / {fmt(windowTokens)} tokens <span className="text-text-faint">({Math.round(used / windowTokens * 100)}%)</span>
      </div>

      <div className="w-full h-2 rounded-full bg-bg-raised overflow-hidden flex mb-3">
        {segments.map(s => <div key={s.key} title={`${CATEGORY_LABEL[s.key] || "Reserved for response"}: ${s.tokens.toLocaleString()} tokens`} className={s.key === "reserved" ? "h-full bg-text-faint/40" : "h-full bg-secondary"} style={{
        width: `${s.pct}%`,
        opacity: s.key === COMPACTABLE ? 1 : 0.55
      }} />)}
      </div>

      <div className="space-y-1.5 mb-3">
        {Object.entries(categories).map(([key, tokens]) => {
        const isPlaceholder = breakdown.placeholder_only?.[key];
        return <div key={key} className="flex items-center justify-between gap-3 text-xs">
              <span className={key === COMPACTABLE ? "text-text" : "text-text-faint"}>
                {CATEGORY_LABEL[key]}
                {key === COMPACTABLE && <span className="text-secondary-bright ml-1">(compactable)</span>}
                {isPlaceholder && <span className="text-text-faint ml-1">(empty — placeholder text only)</span>}
              </span>
              <span className="text-text-faint tabular-nums shrink-0 whitespace-nowrap">
                {fmt(tokens)} · {(tokens / windowTokens * 100).toFixed(1)}%
              </span>
            </div>;
      })}
        <div className="flex items-center justify-between text-xs pt-1.5 border-t border-line">
          <span className="text-text-faint">Reserved for response</span>
          <span className="text-text-faint tabular-nums">
            {fmt(reserved)} · {(reserved / windowTokens * 100).toFixed(1)}%
          </span>
        </div>
        <div className="flex items-center justify-between text-xs">
          <span className="text-text-faint">Remaining</span>
          <span className="text-text-faint tabular-nums">{fmt(remaining)}</span>
        </div>
      </div>

      <button onClick={runCopyContext} className="w-full mb-2 text-xs text-text-muted border border-line rounded px-2 py-1.5 hover:border-secondary-dim hover:text-secondary-bright transition-colors">
        {justCopied ? "copied ✓" : "copy current context"}
      </button>
      <div className="flex gap-2">
        <button onClick={runSummarize} className="flex-1 text-xs text-secondary-bright border border-secondary-dim rounded px-2 py-1.5 hover:bg-secondary-dim/20 transition-colors whitespace-nowrap">
          {justSummarized ? "summarized ✓" : isSummarized ? "summarize again" : "summarize chat history"}
        </button>
        <button onClick={runDropOlderContext} className="flex-1 text-xs text-ink-orange border border-ink-orange/60 rounded px-2 py-1.5 hover:bg-accent-orange/10 transition-colors whitespace-nowrap">
          {justDropped ? "dropped ✓" : "drop older context"}
        </button>
      </div>
      </div>
    </dialog>
  );
}
