import { useEffect, useState } from "react";
import { api } from "../api/client.js";
const CATEGORY_ORDER = ["files", "browser", "network policy", "system", "other"];
const CATEGORY_LABEL = {
  files: "files & workspace",
  browser: "browser",
  "network policy": "network policy",
  system: "system",
  other: "other"
};
export default function ToolsPage() {
  const [tools, setTools] = useState([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  useEffect(() => {
    api.tools.list().then(r => {
      setTools(r);
      setLoading(false);
    });
  }, []);
  const q = query.trim().toLowerCase();
  const visible = q ? tools.filter(t => t.name.toLowerCase().includes(q) || t.description.toLowerCase().includes(q)) : tools;
  // MCP tools arrive with a dynamic "mcp:<server>" category, shown after the built-in ones
  const mcpCategories = [...new Set(tools.map(t => t.category).filter(c => c.startsWith("mcp:")))].sort();
  const grouped = [...CATEGORY_ORDER, ...mcpCategories].map(cat => ({
    cat,
    items: visible.filter(t => t.category === cat)
  })).filter(g => g.items.length > 0);
  return <div className="h-full overflow-y-auto p-6">
      <h1 className="text-lg text-secondary-bright mb-1">tools</h1>
      <p className="text-text-faint text-xs mb-5">
        the tool registry SOMA can call — nothing more than this. The built-in tools change only with a deliberate code
        change; tools from MCP servers appear only if the operator configured them (see the README). This is a
        read-only reference of what's actually available and what each one does.
      </p>

      <input aria-label="filter tools" value={query} onChange={e => setQuery(e.target.value)} placeholder="filter by name or description..." className="max-w-md w-full bg-bg-raised border border-line rounded-md px-3 py-2 text-sm text-text placeholder:text-text-faint focus:outline-none focus:border-secondary mb-6" />

      {loading && <div className="text-text-faint text-sm">loading...</div>}
      {!loading && visible.length === 0 && <div className="text-text-faint text-sm">no tools match "{query}"</div>}

      <div className="max-w-4xl space-y-8">
        {grouped.map(({
        cat,
        items
      }) => <div key={cat}>
            <h2 className="text-xs uppercase tracking-wide text-text-faint mb-2.5">{CATEGORY_LABEL[cat] || cat}</h2>
            <div className="space-y-1.5">
              {items.map(tool => <div key={tool.name} className="border border-line rounded-lg bg-bg-panel px-4 py-3">
                  <div className="flex items-center gap-2 flex-wrap">
                    <code className="text-sm text-secondary-bright font-medium">{tool.name}</code>
                    {tool.network && <span className="text-[10px] px-1.5 py-0.5 rounded border border-ink-orange/50 text-ink-orange uppercase tracking-wide shrink-0">
                        network
                      </span>}
                  </div>
                  <p className="text-xs text-text-muted mt-1">{tool.description}</p>
                  {tool.parameters.length > 0 && <div className="mt-2 flex flex-wrap gap-1.5">
                      {tool.parameters.map(p => <code key={p} className="text-[11px] px-1.5 py-0.5 rounded bg-bg-raised border border-line text-text-faint">
                          {p}
                        </code>)}
                    </div>}
                </div>)}
            </div>
          </div>)}
      </div>
    </div>;
}
