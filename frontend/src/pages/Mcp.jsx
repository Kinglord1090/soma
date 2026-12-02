import { useEffect, useRef, useState } from "react";
import { api } from "../api/client.js";
import { useToast } from "../components/Toasts.jsx";
import { allowListAfterToggle, emptyForm, formFromServer, serverPayload } from "../mcpForm.js";

const STATE_DOT = {
  connected: "bg-accent-green",
  failed: "bg-accent-red",
  stopped: "bg-accent-orange",
  disabled: "bg-text-faint",
};

const inputClass = "w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text placeholder:text-text-faint focus:outline-none focus:border-secondary";
const smallButton = "text-xs text-text-faint hover:text-secondary-bright transition-colors";

function ServerCard({ server, canManage, onChange, onEdit }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  // Checkboxes flip immediately; the server is updated in the background and the list reloaded after.
  const [tools, setTools] = useState(server.tools);
  useEffect(() => setTools(server.tools), [server.tools]);
  const exposedCount = tools.filter(t => t.exposed).length;
  const toggleTool = toolName => {
    const allowList = allowListAfterToggle(tools, toolName);
    setTools(tools.map(t => t.name === toolName ? { ...t, exposed: !t.exposed } : t));
    run(() => api.mcp.update(server.name, { tools: allowList }));
  };

  const run = async (action, success) => {
    try {
      await action();
      if (success) toast(success, "success");
      await onChange();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  return <div className="animate-fade-up border border-line rounded-lg bg-bg-panel">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3">
        <span className={`inline-block w-2 h-2 rounded-full shrink-0 ${STATE_DOT[server.state]}`} title={server.state} />
        <span className="text-sm font-medium text-text">{server.name}</span>
        <span className="text-[10px] uppercase tracking-wide text-text-faint border border-line rounded px-1.5 py-0.5">{server.state}</span>
        <code className="text-xs text-text-faint truncate max-w-md">{[server.command, ...server.args].join(" ")}</code>
        <span className="flex-1" />
        {tools.length > 0 && <button onClick={() => setOpen(o => !o)} aria-expanded={open} className={smallButton}>
            {exposedCount}/{tools.length} tools {open ? "▾" : "▸"}
          </button>}
        {canManage && <>
            <button onClick={() => run(() => api.mcp.update(server.name, { enabled: !server.enabled }))} className={smallButton}>{server.enabled ? "disable" : "enable"}</button>
            <button onClick={() => run(() => api.mcp.restart(server.name), "Restarted.")} className={smallButton}>restart</button>
            <button onClick={() => onEdit(server)} className={smallButton}>edit</button>
            <button onClick={() => window.confirm(`Remove "${server.name}"?`) && run(() => api.mcp.remove(server.name), "Removed.")} className="text-xs text-text-faint hover:text-ink-red transition-colors">remove</button>
          </>}
      </div>
      {server.error && <div className="px-4 pb-3 text-xs text-ink-red break-words">{server.error}</div>}

      {open && <div className="border-t border-line px-4 py-3 space-y-1.5">
          <div className="text-[11px] text-text-faint mb-2">
            every exposed tool is listed in every prompt SOMA sends, so turn off the ones it doesn't need to keep prompts small
          </div>
          {tools.map(tool => <label key={tool.name} className={`flex items-start gap-2.5 text-xs ${canManage ? "cursor-pointer" : ""}`}>
              <input type="checkbox" checked={tool.exposed} disabled={!canManage} onChange={() => toggleTool(tool.name)} className="mt-0.5 accent-[rgb(var(--color-secondary))]" />
              <span className="min-w-0">
                <code className={tool.exposed ? "text-text" : "text-text-faint"}>{server.name}__{tool.name.replace(/[^A-Za-z0-9_-]/g, "_")}</code>
                {tool.description && <span className="text-text-faint"> — {tool.description}</span>}
              </span>
            </label>)}
        </div>}
    </div>;
}

function ServerForm({ form, setForm, editing, onSaved, onCancel }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const set = key => e => setForm({ ...form, [key]: e.target.value });
  const ready = form.name.trim() && form.command.trim();

  const test = async () => {
    setBusy(true);
    setTestResult(null);
    try {
      setTestResult(await api.mcp.test(serverPayload(form)));
    } catch (err) {
      setTestResult({ ok: false, error: err.message });
    } finally {
      setBusy(false);
    }
  };
  const save = async e => {
    e.preventDefault();
    setBusy(true);
    try {
      const saved = await api.mcp.save(serverPayload(form));
      toast(saved.state === "connected" ? `Connected "${saved.name}" with ${saved.tools.length} tools.` : `Saved "${saved.name}", but it couldn't connect.`, saved.state === "connected" ? "success" : "error");
      setTestResult(null);
      onSaved();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBusy(false);
    }
  };

  return <form onSubmit={save} className="border border-line rounded-lg bg-bg-panel p-4 space-y-3">
      <div className="text-xs text-text-faint uppercase tracking-wide">{editing ? `edit ${form.name}` : "add a server"}</div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <input value={form.name} onChange={set("name")} disabled={editing} aria-label="server name" placeholder="name (letters, digits, - and _)" className={inputClass} />
        <input value={form.command} onChange={set("command")} aria-label="command" placeholder="command, e.g. node or python" className={inputClass} />
        <textarea value={form.args} onChange={set("args")} rows={3} aria-label="arguments, one per line" placeholder={"arguments, one per line\nserver.js\n--port=3000"} className={`${inputClass} font-mono text-xs`} />
        <textarea value={form.env} onChange={set("env")} rows={3} aria-label="environment variables" placeholder={"environment, KEY=value per line\nAPI_TOKEN=..."} className={`${inputClass} font-mono text-xs`} />
      </div>
      {editing && <p className="text-[11px] text-text-faint">saved secrets are never shown; leave a value blank to keep it.</p>}
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-xs text-text-faint">
          call timeout (s)
          <input value={form.timeout} onChange={set("timeout")} className="w-20 bg-bg-raised border border-line rounded px-2 py-1 text-xs text-text focus:outline-none focus:border-secondary" />
        </label>
        <span className="flex-1" />
        <button type="button" onClick={test} disabled={!ready || busy} className="px-3 py-1.5 rounded-md border border-line text-xs text-text-muted hover:border-secondary-dim hover:text-secondary-bright disabled:opacity-40 transition-colors">
          {busy ? "working..." : "test connection"}
        </button>
        <button type="submit" disabled={!ready || busy} className="px-4 py-1.5 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-xs hover:bg-secondary-dim/60 disabled:opacity-40 transition-colors">
          {editing ? "save" : "add server"}
        </button>
        {editing && <button type="button" onClick={onCancel} className={smallButton}>cancel</button>}
      </div>
      {testResult && <div className={`text-xs rounded-md border px-3 py-2 ${testResult.ok ? "border-ink-green/50" : "border-ink-red/50"}`}>
          {testResult.ok ? <>
              <div className="text-ink-green">connected — this server offers {testResult.tools.length} tool{testResult.tools.length === 1 ? "" : "s"}:</div>
              <div className="mt-1 text-text-faint break-words">{testResult.tools.map(t => t.name).join(", ") || "(none)"}</div>
            </> : <div className="text-ink-red break-words">couldn't connect: {testResult.error}</div>}
        </div>}
    </form>;
}

export default function McpPage() {
  const [data, setData] = useState({ can_manage: false, servers: [] });
  const [loading, setLoading] = useState(true);
  const [form, setForm] = useState(emptyForm());
  const [editing, setEditing] = useState(false);

  const load = () => api.mcp.list().then(setData).finally(() => setLoading(false));
  useEffect(() => {
    load();
  }, []);

  const formRef = useRef(null);
  const startEdit = server => {
    setForm(formFromServer(server));
    setEditing(true);
    requestAnimationFrame(() => formRef.current?.scrollIntoView({ block: "nearest" }));
  };
  const finishForm = () => {
    setForm(emptyForm());
    setEditing(false);
    load();
  };

  return <div className="h-full overflow-y-auto p-6">
      <h1 className="text-lg text-secondary-bright mb-1">mcp servers</h1>
      <p className="text-text-faint text-xs mb-5 max-w-3xl">
        MCP servers give SOMA extra tools. Each one is a program that runs on this machine and talks to SOMA over standard input and output; anything that speaks MCP that way works. Their tools appear on the tools page as <code>name__tool</code>. None are installed by default.
      </p>

      {!data.can_manage && !loading && <div className="max-w-3xl mb-5 text-xs text-ink-orange border border-ink-orange/40 rounded-md px-3 py-2">
          only the administrator (the first account created) can add or change servers, because a server is a program SOMA starts on this machine. You can see what's connected.
        </div>}

      <div className="max-w-4xl space-y-3">
        {loading && <div className="text-text-faint text-sm">loading...</div>}
        {!loading && data.servers.length === 0 && <div className="text-text-faint text-sm">no MCP servers connected yet.</div>}
        {data.servers.map(server => <ServerCard key={server.name} server={server} canManage={data.can_manage} onChange={load} onEdit={startEdit} />)}
        {data.can_manage && <div ref={formRef}><ServerForm form={form} setForm={setForm} editing={editing} onSaved={finishForm} onCancel={finishForm} /></div>}
      </div>
    </div>;
}
