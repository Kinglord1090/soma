import { useEffect, useState } from "react";
import { api } from "../api/client.js";
const inputCls = "w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text placeholder:text-text-faint focus:outline-none focus:border-secondary";
export default function MemoriesPage() {
  const [memories, setMemories] = useState([]);
  const [usage, setUsage] = useState(null);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [editingId, setEditingId] = useState(null);
  const load = () => {
    api.memories.list().then(setMemories);
    api.memories.usageHint().then(setUsage);
  };
  useEffect(() => {
    load();
  }, []);
  const save = async e => {
    e.preventDefault();
    if (editingId) {
      await api.memories.update(editingId, title, body);
    } else {
      await api.memories.create(title, body);
    }
    setTitle("");
    setBody("");
    setEditingId(null);
    load();
  };
  const startEdit = async m => {
    const full = await api.memories.get(m.id); // the list carries no text; saving without it would erase it
    setEditingId(m.id);
    setTitle(full.title);
    setBody(full.body);
  };
  const remove = async id => {
    if (!window.confirm("Remove this memory?")) return;
    await api.memories.remove(id);
    load();
  };
  return <div className="h-full overflow-y-auto p-6">
      <h1 className="text-lg text-secondary-bright mb-1">memories</h1>
      <p className="text-text-faint text-xs mb-1">
        standing notes, not tied to any one chat. unlike skills and retrospects, every memory here is added in full
        to <span className="text-text-muted">every</span> prompt, every time — keep entries short.
      </p>
      {usage && <p className={`text-xs mb-5 ${usage.over_limit ? "text-ink-orange" : "text-text-faint"}`}>
          {usage.total_chars} / {usage.recommended_max} recommended characters{usage.over_limit && " — consider trimming"}
        </p>}

      <form onSubmit={save} className="max-w-4xl border border-line rounded-lg bg-bg-panel p-4 mb-6 space-y-3">
        <input value={title} onChange={e => setTitle(e.target.value)} aria-label="memory title" placeholder="title" className={inputCls} />
        <textarea value={body} onChange={e => setBody(e.target.value)} aria-label="memory text" placeholder="short note..." rows={3} className={inputCls} />
        <button type="submit" disabled={!title.trim()} className="px-4 py-2 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-sm hover:bg-secondary-dim/60 disabled:opacity-40 transition-colors">
          {editingId ? "save" : "add memory"}
        </button>
        {editingId && <button type="button" onClick={() => {
        setEditingId(null);
        setTitle("");
        setBody("");
      }} className="ml-2 text-xs text-text-faint hover:text-text-muted">
            cancel
          </button>}
      </form>

      <div className="max-w-4xl space-y-1.5">
        {memories.map(m => <div key={m.id} className="border border-line rounded-lg bg-bg-panel px-4 py-3 flex items-center gap-3">
            <span className="text-sm text-text font-medium flex-1 min-w-0 truncate">{m.title}</span>
            <span className="text-[10px] text-text-faint shrink-0">{m.char_count} chars</span>
            <button onClick={() => startEdit(m)} className="text-xs text-text-faint hover:text-secondary-bright shrink-0">edit</button>
            <button onClick={() => remove(m.id)} className="text-xs text-text-faint hover:text-ink-red shrink-0">remove</button>
          </div>)}
        {memories.length === 0 && <div className="text-text-faint text-sm">no memories saved yet</div>}
      </div>
    </div>;
}
