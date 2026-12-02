import { useEffect, useState } from "react";
import { api } from "../api/client.js";
import TaskGraph from "../components/TaskGraph.jsx";
import Markdown from "../components/Markdown.jsx";
const PAGE_SIZE = 30;
function mapTasks(tasks) {
  return tasks.map(t => {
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
      toolCalls: (t.tool_calls || []).map(tc => ({
        skill: tc.skill_name,
        arguments: tc.arguments,
        success: tc.success,
        output: tc.output
      })),
      validation: lastValidation ? {
        passed: lastValidation.passed,
        reason: lastValidation.reason
      } : null
    };
  });
}
export default function HistoryPage() {
  const [runs, setRuns] = useState([]);
  const [expanded, setExpanded] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [query, setQuery] = useState("");
  const [searchResults, setSearchResults] = useState(null);
  const [searching, setSearching] = useState(false);
  useEffect(() => {
    api.history.runs(null, PAGE_SIZE, 0).then(r => {
      setRuns(r);
      setHasMore(r.length === PAGE_SIZE);
      setLoading(false);
    });
  }, []);
  const loadMore = async () => {
    setLoadingMore(true);
    try {
      const more = await api.history.runs(null, PAGE_SIZE, runs.length);
      setRuns(prev => [...prev, ...more]);
      setHasMore(more.length === PAGE_SIZE);
    } finally {
      setLoadingMore(false);
    }
  };
  const runSearch = async e => {
    e.preventDefault();
    if (!query.trim()) {
      setSearchResults(null);
      return;
    }
    setSearching(true);
    try {
      const res = await api.history.search(query.trim());
      setSearchResults(res);
    } finally {
      setSearching(false);
    }
  };
  return <div className="h-full overflow-y-auto p-6">
      <h1 className="text-lg text-secondary-bright mb-1">history</h1>
      <p className="text-text-faint text-xs mb-4">complete execution record — nothing disappears</p>

      <form onSubmit={runSearch} className="max-w-4xl flex gap-2 mb-5">
        <input aria-label="search history" value={query} onChange={e => setQuery(e.target.value)} placeholder="search messages and prompts..." className="flex-1 bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text placeholder:text-text-faint focus:outline-none focus:border-secondary" />
        <button type="submit" className="px-4 py-2 rounded-md border border-secondary-dim text-secondary-bright text-sm hover:bg-secondary-dim/20">
          {searching ? "..." : "search"}
        </button>
        {searchResults && <button type="button" onClick={() => {
        setQuery("");
        setSearchResults(null);
      }} className="px-3 py-2 rounded-md border border-line text-text-faint text-sm hover:text-text">
            clear
          </button>}
      </form>

      {searchResults && <div className="max-w-4xl mb-6 space-y-4">
          <div>
            <div className="text-xs text-text-faint mb-1.5">runs ({searchResults.runs.length})</div>
            <div className="space-y-1.5">
              {searchResults.runs.map(r => <div key={r.id} className="border border-line rounded px-3 py-2 text-sm bg-bg-panel">
                  {r.user_prompt}
                </div>)}
              {searchResults.runs.length === 0 && <div className="text-text-faint text-xs">no matching runs</div>}
            </div>
          </div>
          <div>
            <div className="text-xs text-text-faint mb-1.5">messages ({searchResults.messages.length})</div>
            <div className="space-y-1.5">
              {searchResults.messages.map(m => <div key={m.id} className="border border-line rounded px-3 py-2 text-sm bg-bg-panel">
                  <span className="text-text-faint text-[10px] uppercase mr-2">{m.role}</span>
                  {m.content.slice(0, 200)}
                </div>)}
              {searchResults.messages.length === 0 && <div className="text-text-faint text-xs">no matching messages</div>}
            </div>
          </div>
        </div>}

      {loading && <div className="text-text-faint text-sm">loading...</div>}
      {!loading && runs.length === 0 && <div className="text-text-faint text-sm">no runs yet</div>}

      <div className="space-y-2 max-w-4xl">
        {runs.map(run => {
        const isOpen = expanded === run.id;
        return <div key={run.id} className="border border-line rounded-lg bg-bg-panel">
              <button onClick={() => setExpanded(isOpen ? null : run.id)} aria-expanded={isOpen} className="w-full text-left px-4 py-3 flex flex-wrap sm:flex-nowrap items-center gap-x-3 gap-y-1">
                <span className={`text-xs px-1.5 py-0.5 rounded border ${run.status === "completed" ? "border-secondary-dim text-secondary-bright" : run.status === "failed" ? "border-ink-red/60 text-ink-red" : run.status === "cancelled" ? "border-ink-orange/60 text-ink-orange" : "border-line text-text-muted"}`}>
                  {run.status}
                </span>
                <span className="text-sm text-text truncate flex-1 min-w-0 basis-full sm:basis-0 order-first sm:order-none">{run.user_prompt}</span>
                {run.estimated_cost_usd > 0 && <span className="text-[10px] text-text-faint">${run.estimated_cost_usd.toFixed(4)}</span>}
                <span className="text-[10px] text-text-faint">
                  {run.prompt_tokens + run.completion_tokens} tok
                </span>
                <span className="text-xs text-text-faint">{new Date(run.created_at).toLocaleString()}</span>
              </button>
              {isOpen && <div className="px-4 pb-4 space-y-3 border-t border-line pt-3">
                  {run.plan_versions.length > 1 && <div className="text-[11px] text-ink-coral">replanned {run.plan_versions.length - 1}× during this run</div>}
                  {run.plan_versions.map((pv, i) => <div key={pv.version_index} className={i > 0 ? "pt-2 border-t border-line" : ""}>
                      <div className="flex items-center gap-2 mb-2 text-[11px]">
                        <span className="px-1.5 py-0.5 rounded border border-line text-text-faint">plan v{i + 1}</span>
                        {i > 0 && pv.reason && <span className="text-text-faint truncate" title={pv.reason}>revised because: {pv.reason}</span>}
                      </div>
                      <TaskGraph tasks={mapTasks(pv.tasks)} interactive={false} />
                    </div>)}
                  {run.retrospect_file_number && <div className="text-xs text-secondary-bright">✓ retrospect #{run.retrospect_file_number} saved</div>}
                  {run.final_answer && <div className="text-sm border-t border-line pt-3">
                      <Markdown text={run.final_answer} />
                    </div>}
                </div>}
            </div>;
      })}

        {hasMore && <button onClick={loadMore} disabled={loadingMore} className="w-full text-center py-2.5 text-xs text-text-faint hover:text-text-muted border border-line rounded-lg disabled:opacity-50">
            {loadingMore ? "loading..." : "load more"}
          </button>}
      </div>
    </div>;
}
