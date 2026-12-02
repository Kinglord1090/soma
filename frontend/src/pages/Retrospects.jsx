import { useEffect, useState } from "react";
import { api } from "../api/client.js";
const PAGE_SIZE = 30;
export default function RetrospectsPage() {
  const [retrospects, setRetrospects] = useState([]);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [selected, setSelected] = useState(null);
  const [content, setContent] = useState("");
  const [allTags, setAllTags] = useState([]);
  const [editing, setEditing] = useState(false);
  const [editLesson, setEditLesson] = useState("");
  const [editTags, setEditTags] = useState("");
  const load = () => api.retrospects.list(PAGE_SIZE, 0).then(r => {
    setRetrospects(r);
    setHasMore(r.length === PAGE_SIZE);
  });
  const loadMore = async () => {
    setLoadingMore(true);
    try {
      const more = await api.retrospects.list(PAGE_SIZE, retrospects.length);
      setRetrospects(prev => [...prev, ...more]);
      setHasMore(more.length === PAGE_SIZE);
    } finally {
      setLoadingMore(false);
    }
  };
  useEffect(() => {
    load();
    api.retrospects.tags().then(setAllTags);
  }, []);
  const openRetrospect = async fileNumber => {
    setSelected(fileNumber);
    setEditing(false);
    const res = await api.retrospects.content(fileNumber);
    setContent(res.content || "(not found)");
    const meta = retrospects.find(r => r.file_number === fileNumber);
    setEditLesson(meta?.reusable_lesson || "");
    setEditTags((meta?.tags || []).join(", "));
  };
  const saveEdit = async () => {
    await api.retrospects.update(selected, {
      reusable_lesson: editLesson,
      tags: editTags.split(",").map(t => t.trim()).filter(Boolean)
    });
    setEditing(false);
    await load();
    await openRetrospect(selected);
    api.retrospects.tags().then(setAllTags);
  };
  const remove = async fileNumber => {
    if (!window.confirm("Delete this retrospect?")) return;
    await api.retrospects.delete(fileNumber);
    if (selected === fileNumber) {
      setSelected(null);
      setContent("");
    }
    await load();
  };
  return <div className="h-full flex flex-col md:flex-row">
      <div className="max-h-[50%] md:max-h-none w-full md:w-96 shrink-0 border-b md:border-b-0 md:border-r border-line overflow-y-auto p-4">
        <h1 className="text-lg text-secondary-bright mb-1">retrospects</h1>
        <p className="text-text-faint text-xs mb-3">compressed experience — only the lessons worth keeping</p>

        {allTags.length > 0 && <div className="flex flex-wrap gap-1 mb-4">
            {allTags.slice(0, 12).map(({
          tag,
          count
        }) => <span key={tag} className="text-[10px] px-1.5 py-0.5 rounded border border-line text-text-faint">
                {tag} · {count}
              </span>)}
          </div>}

        {retrospects.length === 0 && <div className="text-text-faint text-sm">no retrospects saved yet</div>}

        <div className="space-y-1.5">
          {retrospects.map(r => <div key={r.id} className="relative group">
              <button onClick={() => openRetrospect(r.file_number)} className={`w-full text-left px-3 py-2.5 rounded border text-xs transition-colors ${selected === r.file_number ? "border-secondary-dim bg-secondary-dim/20 text-text" : "border-line text-text-muted hover:bg-bg-raised"}`}>
                <div className="flex items-center justify-between mb-1">
                  <span className="text-secondary-bright">#{r.file_number}</span>
                  <span className="text-text-faint">score {r.success_score.toFixed(2)}</span>
                </div>
                <div className="truncate">{r.reusable_lesson}</div>
                <div className="flex flex-wrap gap-1 mt-1.5">
                  {r.tags.map(t => <span key={t} className="px-1.5 py-0.5 rounded bg-bg-raised border border-line">
                      {t}
                    </span>)}
                </div>
              </button>
              <button onClick={() => remove(r.file_number)} title="delete retrospect" aria-label={`delete retrospect ${r.file_number}`} className="reveal absolute top-2 right-2 opacity-0 group-hover:opacity-100 text-text-faint hover:text-ink-red text-xs">
                ×
              </button>
            </div>)}
        </div>

        {hasMore && <button onClick={loadMore} disabled={loadingMore} className="w-full text-center py-2.5 mt-2 text-xs text-text-faint hover:text-text-muted border border-line rounded-lg disabled:opacity-50">
            {loadingMore ? "loading..." : "load more"}
          </button>}
      </div>

      <div className="flex-1 min-w-0 min-h-0 overflow-y-auto p-6">
        {selected ? <div className="max-w-4xl">
            <div className="flex items-center gap-2 mb-4">
              <button onClick={() => setEditing(e => !e)} className="text-xs px-3 py-1.5 rounded border border-secondary-dim text-secondary-bright hover:bg-secondary-dim/20">
                {editing ? "cancel edit" : "edit lesson / tags"}
              </button>
            </div>

            {editing && <div className="border border-line rounded-lg bg-bg-panel p-4 mb-5 space-y-3">
                <div>
                  <div className="text-xs text-text-faint mb-1">reusable lesson</div>
                  <textarea aria-label="reusable lesson" value={editLesson} onChange={e => setEditLesson(e.target.value)} rows={3} className="w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text focus:outline-none focus:border-secondary" />
                </div>
                <div>
                  <div className="text-xs text-text-faint mb-1">tags (comma separated)</div>
                  <input aria-label="tags" value={editTags} onChange={e => setEditTags(e.target.value)} list="tag-suggestions" className="w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text focus:outline-none focus:border-secondary" />
                  <datalist id="tag-suggestions">
                    {allTags.map(({
                tag
              }) => <option key={tag} value={tag} />)}
                  </datalist>
                </div>
                <button onClick={saveEdit} className="text-xs px-3 py-1.5 rounded bg-secondary-dim/40 border border-secondary-dim text-secondary-bright hover:bg-secondary-dim/60">
                  save changes
                </button>
              </div>}

            <pre className="text-sm text-text-muted whitespace-pre-wrap font-mono">{content}</pre>
          </div> : <div className="text-text-faint text-sm">select a retrospect to view its full markdown</div>}
      </div>
    </div>;
}
