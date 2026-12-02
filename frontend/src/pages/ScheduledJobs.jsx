import { useEffect, useState } from "react";
import { api } from "../api/client.js";
import { recurringUtc } from "../scheduleTime.js";

const inputCls =
  "w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text placeholder:text-text-faint focus:outline-none focus:border-secondary";

const WEEKDAYS = [
  { value: 0, label: "Sun" }, { value: 1, label: "Mon" }, { value: 2, label: "Tue" },
  { value: 3, label: "Wed" }, { value: 4, label: "Thu" }, { value: 5, label: "Fri" }, { value: 6, label: "Sat" },
];

function localDateTimeToIso(dateStr, timeStr) {
  return new Date(`${dateStr}T${timeStr}`).toISOString();
}

function CreateJobForm({ skills, onCreated, onCancel }) {
  const [skillQuery, setSkillQuery] = useState("");
  const [prompt, setPrompt] = useState("");
  const [description, setDescription] = useState("");
  const [mode, setMode] = useState("recurring");
  const [runDate, setRunDate] = useState("");
  const [runTime, setRunTime] = useState("09:00");
  const [frequency, setFrequency] = useState("daily");
  const [time, setTime] = useState("09:00");
  const [days, setDays] = useState([1]);
  const [dayOfMonth, setDayOfMonth] = useState(1);
  const [hasEnd, setHasEnd] = useState(false);
  const [endDate, setEndDate] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const matchingSkills = skillQuery.trim()
    ? skills.filter((s) => s.name.toLowerCase().includes(skillQuery.toLowerCase()) || (s.tags || []).some((t) => t.toLowerCase().includes(skillQuery.toLowerCase())))
    : [];

  const addSkillToPrompt = (skill) => {
    setPrompt((p) => (p ? `${p}\nUse the "${skill.name}" skill.` : `Use the "${skill.name}" skill.`));
    setSkillQuery("");
  };

  const toggleDay = (d) => setDays((prev) => (prev.includes(d) ? prev.filter((x) => x !== d) : [...prev, d]));

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (!prompt.trim()) {
      setError("describe what should happen");
      return;
    }
    setSubmitting(true);
    try {
      const body = { prompt: prompt.trim(), schedule_description: description.trim(), mode };
      if (mode === "once") {
        if (!runDate) throw new Error("pick a date and time");
        body.run_at = localDateTimeToIso(runDate, runTime);
      } else {
        Object.assign(body, recurringUtc(time, frequency, days, dayOfMonth));
        body.frequency = frequency;
        if (hasEnd) {
          if (!endDate) throw new Error("pick an end date, or turn off 'ends on a date'");
          body.end_at = localDateTimeToIso(endDate, "23:59");
        }
      }
      await api.scheduledJobs.create(body);
      onCreated();
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={submit} className="max-w-2xl border border-line rounded-lg bg-bg-panel p-4 mb-6 space-y-3">
      <div className="relative">
        <label htmlFor="job-skills" className="text-xs text-text-faint block mb-1">search skills to reference (optional)</label>
        <input id="job-skills" className={inputCls} value={skillQuery} onChange={(e) => setSkillQuery(e.target.value)} placeholder="search by name or tag..." />
        {matchingSkills.length > 0 && (
          <div className="absolute z-10 w-full mt-1 border border-line rounded-md bg-bg-panel shadow-lg max-h-40 overflow-y-auto">
            {matchingSkills.map((s) => (
              <button type="button" key={s.id} onClick={() => addSkillToPrompt(s)} className="block w-full text-left px-3 py-2 text-xs text-text hover:bg-bg-raised cursor-pointer">
                {s.name}
              </button>
            ))}
          </div>
        )}
      </div>

      <div>
        <label htmlFor="job-prompt" className="text-xs text-text-faint block mb-1">what should happen</label>
        <textarea id="job-prompt" className={inputCls} rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)} placeholder="e.g. check https://example.com is up and summarize the result" />
      </div>

      <div>
        <label htmlFor="job-label" className="text-xs text-text-faint block mb-1">label (optional)</label>
        <input id="job-label" className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="e.g. daily uptime check" />
      </div>

      <div className="flex gap-1 border-b border-line">
        {["recurring", "once"].map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => setMode(m)}
            aria-pressed={mode === m}
            className={`px-3 py-1.5 text-xs border-b-2 -mb-px transition-colors ${mode === m ? "border-secondary-bright text-secondary-bright" : "border-transparent text-text-faint hover:text-text-muted"}`}
          >
            {m === "recurring" ? "recurring" : "one-time"}
          </button>
        ))}
      </div>

      {mode === "once" ? (
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs text-text-faint block mb-1">date</label>
            <input type="date" aria-label="date" className={inputCls} value={runDate} onChange={(e) => setRunDate(e.target.value)} />
          </div>
          <div>
            <label className="text-xs text-text-faint block mb-1">time (your local time)</label>
            <input type="time" aria-label="time" className={inputCls} value={runTime} onChange={(e) => setRunTime(e.target.value)} />
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs text-text-faint block mb-1">frequency</label>
              <select aria-label="frequency" className={inputCls} value={frequency} onChange={(e) => setFrequency(e.target.value)}>
                <option value="daily">daily</option>
                <option value="weekly">weekly</option>
                <option value="monthly">monthly</option>
              </select>
            </div>
            <div>
              <label className="text-xs text-text-faint block mb-1">time (your local time)</label>
              <input type="time" aria-label="time" className={inputCls} value={time} onChange={(e) => setTime(e.target.value)} />
            </div>
          </div>

          {frequency === "weekly" && (
            <div>
              <label className="text-xs text-text-faint block mb-1">on these days</label>
              <div className="flex flex-wrap gap-1.5">
                {WEEKDAYS.map((d) => (
                  <button
                    key={d.value}
                    type="button"
                    onClick={() => toggleDay(d.value)}
                    aria-pressed={days.includes(d.value)}
                    className={`px-2.5 py-1 rounded-md border text-xs transition-colors ${days.includes(d.value) ? "border-secondary-dim bg-secondary-dim/30 text-secondary-bright" : "border-line text-text-faint hover:text-text-muted"}`}
                  >
                    {d.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {frequency === "monthly" && (
            <div>
              <label className="text-xs text-text-faint block mb-1">day of month (1-28)</label>
              <input
                type="number" aria-label="day of month" min={1} max={28} className={`${inputCls} w-24`}
                value={dayOfMonth} onChange={(e) => setDayOfMonth(parseInt(e.target.value) || 1)}
              />
            </div>
          )}

          <div>
            <label className="flex items-center gap-2 text-xs text-text-faint mb-1.5">
              <input type="checkbox" checked={hasEnd} onChange={(e) => setHasEnd(e.target.checked)} />
              ends on a date (otherwise runs indefinitely)
            </label>
            {hasEnd && <input type="date" aria-label="end date" className={`${inputCls} max-w-xs`} value={endDate} onChange={(e) => setEndDate(e.target.value)} />}
          </div>
        </div>
      )}

      {error && <div role="alert" className="text-ink-red text-xs">{error}</div>}

      <div className="flex gap-2">
        <button type="submit" disabled={submitting} className="px-4 py-2 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-sm hover:bg-secondary-dim/60 disabled:opacity-40 transition-colors">
          {submitting ? "creating..." : "create scheduled job"}
        </button>
        <button type="button" onClick={onCancel} className="px-4 py-2 rounded-md border border-line text-text-faint text-sm hover:text-text-muted transition-colors">
          cancel
        </button>
      </div>
    </form>
  );
}

export default function ScheduledJobsPage() {
  const [jobs, setJobs] = useState([]);
  const [skills, setSkills] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showForm, setShowForm] = useState(false);

  const load = () => api.scheduledJobs.list().then((r) => {
    setJobs(r);
    setLoading(false);
  });

  useEffect(() => {
    load();
    api.skills.list().then(setSkills);
  }, []);

  const toggle = async (id) => {
    await api.scheduledJobs.toggle(id);
    load();
  };

  const remove = async (id) => {
    if (!window.confirm("Remove this scheduled job?")) return;
    await api.scheduledJobs.remove(id);
    load();
  };

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="flex items-center justify-between mb-1">
        <h1 className="text-lg text-secondary-bright">scheduled jobs</h1>
        {!showForm && (
          <button onClick={() => setShowForm(true)} className="px-3 py-1.5 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-xs hover:bg-secondary-dim/60 transition-colors">
            + create
          </button>
        )}
      </div>
      <p className="text-text-faint text-xs mb-5">
        created here directly — not through a chat prompt. Each job gets its own chat, and runs exactly like a
        normal prompt: a successful run can become a skill, a failed one leaves a retrospect for next time.
      </p>

      {showForm && (
        <CreateJobForm
          skills={skills}
          onCreated={() => {
            setShowForm(false);
            load();
          }}
          onCancel={() => setShowForm(false)}
        />
      )}

      {loading && <div className="text-text-faint text-sm">loading...</div>}
      {!loading && jobs.length === 0 && !showForm && <div className="text-text-faint text-sm">no scheduled jobs yet</div>}

      <div className="max-w-4xl space-y-1.5">
        {jobs.map((job) => (
          <div key={job.id} className="border border-line rounded-lg bg-bg-panel px-4 py-3">
            <div className="flex items-center gap-3">
              <span className="text-sm text-text font-medium flex-1 min-w-0 truncate">{job.schedule_description || job.schedule_expr}</span>
              <span className={`text-[10px] px-1.5 py-0.5 rounded border shrink-0 ${job.enabled ? "border-ink-green/60 text-ink-green" : "border-line text-text-faint"}`}>
                {job.enabled ? "enabled" : "disabled"}
              </span>
              <button onClick={() => toggle(job.id)} className="text-xs text-text-faint hover:text-secondary-bright shrink-0">
                {job.enabled ? "disable" : "enable"}
              </button>
              <button onClick={() => remove(job.id)} className="text-xs text-text-faint hover:text-ink-red shrink-0">remove</button>
            </div>
            <div className="text-text-muted text-xs mt-1.5 break-words whitespace-pre-wrap">{job.prompt}</div>
            <div className="text-text-faint text-[10px] mt-1">
              {job.run_at && !job.schedule_expr ? "one-time" : "recurring"} · next run: {job.next_trigger_at ? new Date(job.next_trigger_at).toLocaleString() : "—"}
              {job.end_at && ` · ends ${new Date(job.end_at).toLocaleDateString()}`}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
