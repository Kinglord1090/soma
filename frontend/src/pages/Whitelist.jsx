import { useEffect, useState } from "react";
import { api } from "../api/client.js";

const inputClass = "bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text placeholder:text-text-faint focus:outline-none focus:border-secondary";
const editInputClass = "bg-bg-raised border border-line rounded px-2 py-1.5 text-sm text-text focus:outline-none focus:border-secondary";

export default function WhitelistPage() {
  const [entries, setEntries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState({ name: "", pattern: "", note: "" });
  const [error, setError] = useState("");
  const [editingId, setEditingId] = useState(null);
  const [edit, setEdit] = useState({ name: "", pattern: "", note: "" });

  const load = () => api.whitelist.list().then(rows => {
    setEntries(rows);
    setLoading(false);
  });
  useEffect(() => {
    load();
  }, []);

  const add = async e => {
    e.preventDefault();
    setError("");
    try {
      await api.whitelist.add(form.pattern.trim(), form.note.trim() || null, form.name.trim() || null);
      setForm({ name: "", pattern: "", note: "" });
      await load();
    } catch (err) {
      setError(err.message);
    }
  };
  const remove = async id => {
    if (!window.confirm("Remove this site from the whitelist?")) return;
    await api.whitelist.remove(id);
    await load();
  };
  const startEdit = entry => {
    setEditingId(entry.id);
    setEdit({ name: entry.name || "", pattern: entry.pattern, note: entry.note || "" });
  };
  const saveEdit = async () => {
    await api.whitelist.update(editingId, { pattern: edit.pattern.trim(), note: edit.note.trim() || null, name: edit.name.trim() || null });
    setEditingId(null);
    await load();
  };

  return <div className="h-full overflow-y-auto p-6">
      <h1 className="text-lg text-secondary-bright mb-1">whitelist</h1>
      <p className="text-text-faint text-xs mb-5 max-w-3xl">
        the sites SOMA's browser may go to. Whitelisting a site covers all of it; if you enter a full URL, SOMA also starts there. The LLM can propose changes, but each one needs your confirmation in the chat. Adding, editing or removing here happens immediately, since it's you.
      </p>

      <form onSubmit={add} className="max-w-4xl border border-line rounded-lg bg-bg-panel p-4 mb-6 space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <input aria-label="site name" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} placeholder="name (optional, e.g. Example Portal)" className={inputClass} />
          <input aria-label="site address" value={form.pattern} onChange={e => setForm({ ...form, pattern: e.target.value })} placeholder="example.com, or a start page like https://example.com/app/start" className={inputClass} />
          <input aria-label="note" value={form.note} onChange={e => setForm({ ...form, note: e.target.value })} placeholder="note (optional)" className={inputClass} />
        </div>
        {error && <div role="alert" className="text-ink-red text-xs">{error}</div>}
        <button type="submit" disabled={!form.pattern.trim()} className="px-4 py-2 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-sm hover:bg-secondary-dim/60 disabled:opacity-40 transition-colors">
          add to whitelist
        </button>
      </form>

      {loading && <div className="text-text-faint text-sm">loading...</div>}
      {!loading && entries.length === 0 && <div className="text-text-faint text-sm">nothing whitelisted yet</div>}

      <div className="max-w-4xl space-y-1.5">
        {entries.map(entry => <div key={entry.id} className="border border-line rounded-lg bg-bg-panel px-4 py-3">
            {editingId === entry.id ? <div className="space-y-2">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
                  <input aria-label="site name" value={edit.name} onChange={e => setEdit({ ...edit, name: e.target.value })} placeholder="name" className={editInputClass} />
                  <input aria-label="site address" value={edit.pattern} onChange={e => setEdit({ ...edit, pattern: e.target.value })} className={editInputClass} />
                  <input aria-label="note" value={edit.note} onChange={e => setEdit({ ...edit, note: e.target.value })} placeholder="note" className={editInputClass} />
                </div>
                <div className="flex gap-2 text-xs">
                  <button onClick={saveEdit} className="text-secondary-bright hover:underline">save</button>
                  <button onClick={() => setEditingId(null)} className="text-text-faint hover:text-text-muted">cancel</button>
                </div>
              </div> : <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="text-sm text-text font-medium truncate max-w-xs">{entry.name || entry.pattern}</span>
                {entry.name && <span className="text-xs text-text-faint truncate max-w-xs">{entry.pattern}</span>}
                <span className="flex-1 min-w-[1rem]" />
                {entry.note && <span className="text-xs text-text-faint break-words max-w-sm">{entry.note}</span>}
                <span className={`text-[10px] px-1.5 py-0.5 rounded border shrink-0 ${entry.added_by === "llm" ? "border-ink-coral/60 text-ink-coral" : "border-line text-text-faint"}`}>
                  {entry.added_by === "llm" ? "LLM-proposed" : "you"}
                </span>
                <button onClick={() => startEdit(entry)} className="text-xs text-text-faint hover:text-secondary-bright shrink-0">edit</button>
                <button onClick={() => remove(entry.id)} className="text-xs text-text-faint hover:text-ink-red shrink-0">remove</button>
              </div>}
          </div>)}
      </div>
    </div>;
}
