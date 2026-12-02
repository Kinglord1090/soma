const STARTERS = [
  "List the files in my workspace and tell me what is there",
  "What is the date and time in UTC right now?",
  "Write a short release checklist into a file called checklist.md",
  "Open my whitelisted site and summarize what is on the page",
];

export default function EmptyState({ onPick }) {
  return <div className="min-h-full flex flex-col items-center justify-center text-center sm:px-6 animate-fade-up">
      <div className="flex items-center gap-3 text-secondary-bright text-4xl sm:text-6xl font-bold tracking-tight select-none">
        SOMA
        <span className="w-2.5 h-2.5 rounded-full bg-secondary animate-soma-pulse" />
      </div>
      <p className="mt-3 text-sm text-text-muted">what shall we get done?</p>
      <div className="mt-8 flex flex-wrap justify-center gap-2 max-w-2xl">
        {STARTERS.map(text => <button key={text} onClick={() => onPick(text)} className="px-3.5 py-2 rounded-2xl sm:rounded-full border border-line text-xs text-text-muted hover:border-secondary-dim hover:text-secondary-bright hover:bg-secondary/10 transition-colors">
            {text}
          </button>)}
      </div>
      <p className="mt-8 text-[11px] text-text-faint">
        press <kbd className="border border-line rounded px-1.5 py-0.5">Ctrl K</kbd> to jump anywhere
      </p>
    </div>;
}
