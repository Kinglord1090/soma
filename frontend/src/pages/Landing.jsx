import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useTheme } from "../ThemeContext.jsx";

const TICK_MS = 100;
const PAUSE_BEFORE_LOOP_MS = 3200;

// Each scenario is a script: at `at` milliseconds the demo run looks like `status` (one entry per task).
const SCENARIOS = {
  normal: {
    label: "a normal run",
    prompt: "Summarize what's in my workspace",
    tasks: ["Look through the workspace", "Write summary.md", "Confirm the file was written"],
    answer: "I read your workspace, wrote summary.md, and confirmed it's there.",
    frames: [
      { at: 0, activity: "Planning the approach", status: [] },
      { at: 1200, activity: "Plan ready · 3 tasks", status: ["pending", "pending", "pending"] },
      { at: 1900, activity: "Task 1 · reading the workspace", status: ["running", "pending", "pending"] },
      { at: 3000, activity: "Task 1 · checking the result", status: ["validating", "pending", "pending"] },
      { at: 3800, activity: "Task 2 · writing summary.md", status: ["completed", "running", "pending"] },
      { at: 5200, activity: "Task 2 · checking the result", status: ["completed", "validating", "pending"] },
      { at: 6000, activity: "Task 3 · confirming the file", status: ["completed", "completed", "running"] },
      { at: 7200, activity: "Writing the answer", status: ["completed", "completed", "validating"] },
      { at: 8000, done: true, status: ["completed", "completed", "completed"] },
    ],
  },
  repair: {
    label: "when something fails",
    prompt: "Book the small meeting room for Friday",
    tasks: ["Open the booking site", "Find a free slot on Friday", "Confirm the booking"],
    answer: "Booked the small meeting room for Friday at 10:00.",
    frames: [
      { at: 0, activity: "Planning the approach", status: [] },
      { at: 1200, activity: "Plan ready · 3 tasks", status: ["pending", "pending", "pending"] },
      { at: 1900, activity: "Task 1 · opening the booking site", status: ["running", "pending", "pending"] },
      { at: 3000, activity: "Task 1 · checking the result", status: ["validating", "pending", "pending"] },
      { at: 3700, activity: "Task 2 · looking for a slot", status: ["completed", "running", "pending"] },
      { at: 5000, activity: "Task 2 · checking the result", status: ["completed", "validating", "pending"] },
      { at: 5900, activity: "Task 2 · not quite right, trying again", status: ["completed", "retrying", "pending"], tags: [null, "retry 1", null] },
      { at: 7300, activity: "Task 2 · checking the result", status: ["completed", "validating", "pending"], tags: [null, "retry 1", null] },
      { at: 8000, activity: "Task 3 · confirming the booking", status: ["completed", "completed", "running"], tags: [null, "retry 1", null] },
      { at: 9300, activity: "Writing the answer", status: ["completed", "completed", "validating"], tags: [null, "retry 1", null] },
      { at: 10000, done: true, status: ["completed", "completed", "completed"], tags: [null, "retry 1", null] },
    ],
  },
};

const FEATURES = [
  { icon: ">", title: "Plans, then checks", body: "Your request becomes a graph of tasks. Each one is checked against its own success criteria before SOMA moves on." },
  { icon: "↻", title: "Repairs itself", body: "A failed task is retried, split into smaller steps, or the plan is revised around it. Every change is visible." },
  { icon: "~", title: "Remembers", body: "Successful runs become reusable skills and failures leave lessons, kept as plain markdown you can read and edit." },
  { icon: "@", title: "Stays on your machine", body: "Your database, your model endpoint. SOMA only browses sites you whitelist, and every navigation is checked." },
  { icon: "=", title: "Runs side by side", body: "Send another prompt while one is working. Each run goes at its own pace and can be cancelled on its own." },
  { icon: "+", title: "Bring your own model", body: "Any OpenAI-compatible endpoint, or Azure OpenAI. Add your own tools through MCP servers." },
];

function Glyph({ status }) {
  if (status === "running" || status === "validating" || status === "retrying") {
    const ring = status === "validating" ? "border-ink-secondary" : "border-ink-orange";
    return <span className={`inline-block w-3 h-3 rounded-full border-2 border-t-transparent animate-spin ${ring}`} />;
  }
  if (status === "completed") return <span className="text-ink-green animate-pop inline-block">✓</span>;
  return <span className="text-text-faint">○</span>;
}

function DemoRun({ scenarioKey }) {
  const scenario = SCENARIOS[scenarioKey];
  const lastAt = scenario.frames[scenario.frames.length - 1].at;
  const startedAt = useRef(performance.now());
  const [t, setT] = useState(0);

  useEffect(() => {
    startedAt.current = performance.now();
    setT(0);
    const id = setInterval(() => setT((performance.now() - startedAt.current) % (lastAt + PAUSE_BEFORE_LOOP_MS)), TICK_MS);
    return () => clearInterval(id);
  }, [scenarioKey, lastAt]);

  const frame = [...scenario.frames].reverse().find(f => f.at <= t);
  const seconds = Math.min(Math.floor(t / 1000), Math.floor(lastAt / 1000));
  const done = Boolean(frame.done);

  return <div className="text-left space-y-3 min-h-[27rem]">
      <div className="flex justify-end">
        <div className="rounded-lg px-4 py-2.5 text-sm bg-secondary-dim/40 border border-secondary-dim text-text">{scenario.prompt}</div>
      </div>

      <div className="border border-line rounded-lg bg-bg-panel overflow-hidden">
        <div className="flex items-center gap-3 px-4 py-2.5">
          <span className={`inline-block w-1.5 h-1.5 rounded-full shrink-0 ${done ? "bg-accent-green" : "bg-accent-orange animate-pulse"}`} />
          <div className="min-w-0 flex-1">
            <div className="text-xs text-text-muted">
              {done ? `✓ done in ${seconds}s` : <>SOMA is on it <span className="text-text-faint ml-1">{seconds}s</span></>}
            </div>
            {!done && <div className="text-[11px] text-text-faint truncate">{frame.activity}</div>}
          </div>
          <span className="text-[11px] text-text-faint shrink-0">
            {frame.status.filter(s => s === "completed").length}/{frame.status.length || scenario.tasks.length} tasks
          </span>
        </div>
        {!done && <div className="h-0.5 bg-bg-raised overflow-hidden"><div className="h-full w-1/4 bg-secondary/60 animate-shimmer" /></div>}

        {frame.status.length > 0 && <div className="px-4 pb-4 pt-3 space-y-1.5 border-t border-line">
            {scenario.tasks.map((task, i) => <div key={task} className="flex items-center gap-2.5 px-3 py-2 rounded-md border border-line bg-bg-raised/60 animate-fade-up">
                <span className="w-4 h-4 inline-flex items-center justify-center text-sm shrink-0"><Glyph key={frame.status[i]} status={frame.status[i]} /></span>
                <span className="text-xs text-text-faint w-5 shrink-0">#{i + 1}</span>
                <span className="text-sm text-text flex-1 truncate">{task}</span>
                {frame.tags?.[i] && <span className="text-[10px] text-ink-orange border border-ink-orange/40 rounded px-1.5 py-0.5">{frame.tags[i]}</span>}
              </div>)}
          </div>}
      </div>

      {done && <div className="flex justify-start animate-fade-up">
          <div className="rounded-lg px-4 py-2.5 text-sm bg-bg-panel border border-line text-text">{scenario.answer}</div>
        </div>}
    </div>;
}

export default function Landing() {
  const { theme, toggleTheme } = useTheme();
  const [scenarioKey, setScenarioKey] = useState("normal");
  const [replays, setReplays] = useState(0);
  const cta = { to: "/login", text: "get started →" };

  return <div className="h-screen w-full bg-bg text-text overflow-y-auto">
      <header className="sticky top-0 z-10 bg-bg/90 border-b border-line/50">
        <div className="max-w-5xl mx-auto px-6 h-14 flex items-center justify-between">
          <div className="flex items-center gap-2 text-secondary-bright text-xl font-bold tracking-tight select-none">
            SOMA
            <span className="w-1.5 h-1.5 rounded-full bg-secondary animate-soma-pulse" />
          </div>
          <div className="flex items-center gap-2">
            <button onClick={toggleTheme} title="switch theme" className="w-8 h-8 rounded-full text-sm text-text-faint hover:text-text hover:bg-bg-raised transition-colors">{theme === "dark" ? "☀" : "☾"}</button>
            <Link to={cta.to} className="px-4 py-1.5 rounded-full bg-secondary/10 text-secondary-bright text-sm hover:bg-secondary/20 transition-colors">sign in</Link>
          </div>
        </div>
      </header>

      <section className="max-w-5xl mx-auto px-6 pt-20 md:pt-28 pb-16 text-center">
        <div className="flex items-center justify-center gap-3 text-secondary-bright text-7xl md:text-8xl font-bold tracking-tight select-none animate-fade-up">
          SOMA
          <span className="w-3 h-3 md:w-4 md:h-4 rounded-full bg-secondary animate-soma-pulse" />
        </div>
        <h1 className="mt-6 text-xl md:text-3xl font-semibold text-text max-w-2xl mx-auto leading-snug animate-fade-up" style={{ animationDelay: "80ms" }}>
          Say what you want. SOMA plans it, does it, and checks its own work.
        </h1>
        <p className="mt-4 text-sm md:text-base text-text-muted max-w-xl mx-auto animate-fade-up" style={{ animationDelay: "160ms" }}>
          A local-first agent for your files, your browser and the tools you connect, running on your own machine.
        </p>
        <div className="mt-8 flex items-center justify-center gap-3 animate-fade-up" style={{ animationDelay: "240ms" }}>
          <Link to={cta.to} className="px-6 py-3 rounded-full bg-secondary/10 text-secondary-bright text-sm font-medium hover:bg-secondary/20 transition-colors">{cta.text}</Link>
          <a href="#demo" className="px-6 py-3 rounded-full border border-line text-sm text-text-muted hover:border-secondary-dim hover:text-secondary-bright transition-colors">watch a run ↓</a>
        </div>
      </section>

      <section id="demo" className="max-w-2xl mx-auto px-6 pb-20">
        <div className="rounded-2xl border border-line bg-bg-panel/60 p-5 md:p-6">
        <div className="flex items-center justify-center gap-2 mb-5">
          {Object.entries(SCENARIOS).map(([key, s]) => <button key={key} onClick={() => setScenarioKey(key)} className={`px-3.5 py-1.5 rounded-full border text-xs transition-colors ${scenarioKey === key ? "border-secondary-dim bg-secondary/10 text-secondary-bright" : "border-line text-text-muted hover:border-secondary-dim"}`}>
              {s.label}
            </button>)}
          <button onClick={() => setReplays(r => r + 1)} title="replay" className="w-8 h-8 rounded-full text-sm text-text-faint hover:text-secondary-bright hover:bg-bg-raised transition-colors">↻</button>
        </div>
        <DemoRun key={`${scenarioKey}-${replays}`} scenarioKey={scenarioKey} />
        <p className="mt-4 text-center text-[11px] text-text-faint">a scripted preview of what a run looks like in the chat</p>
        </div>
      </section>

      <section className="border-t border-line/50 bg-bg-panel/60">
        <div className="max-w-5xl mx-auto px-6 py-16 grid grid-cols-1 md:grid-cols-3 gap-4">
          {FEATURES.map((f, i) => <div key={f.title} className="animate-fade-up rounded-2xl border border-line/60 bg-bg p-5 hover:-translate-y-0.5 hover:border-secondary-dim transition-all" style={{ animationDelay: `${i * 60}ms` }}>
              <div className="flex items-center gap-2.5 mb-2">
                <span className="text-secondary-bright text-lg leading-none w-5 text-center">{f.icon}</span>
                <div className="text-sm font-semibold text-text">{f.title}</div>
              </div>
              <p className="text-xs text-text-muted leading-relaxed">{f.body}</p>
            </div>)}
        </div>
      </section>

    </div>;
}
