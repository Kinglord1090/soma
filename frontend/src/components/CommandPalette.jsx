import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client.js";
import { useAuth } from "../AuthContext.jsx";
import { useTheme } from "../ThemeContext.jsx";
import { NAV } from "../nav.js";

export const OPEN_PALETTE_EVENT = "soma:open-palette";

export default function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(0);
  const [chats, setChats] = useState([]);
  const inputRef = useRef(null);
  const navigate = useNavigate();
  const { toggleTheme, theme } = useTheme();
  const { logout } = useAuth();

  useEffect(() => {
    const onKey = e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen(o => !o);
      } else if (e.key === "Escape") {
        setOpen(false);
      }
    };
    const onOpen = () => setOpen(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener(OPEN_PALETTE_EVENT, onOpen);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(OPEN_PALETTE_EVENT, onOpen);
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setSelected(0);
    inputRef.current?.focus();
    api.chats.list(15, 0).then(setChats).catch(() => {});
  }, [open]);

  const commands = useMemo(() => [
    { id: "new", label: "new chat", hint: "action", run: () => navigate("/") },
    { id: "theme", label: `switch to ${theme === "dark" ? "light" : "dark"} theme`, hint: "action", run: toggleTheme },
    ...NAV.map(item => ({ id: item.to, label: `go to ${item.label}`, hint: "page", run: () => navigate(item.to) })),
    ...chats.map(chat => ({ id: `chat-${chat.id}`, label: chat.title || "New chat", hint: "chat", run: () => navigate(`/?c=${chat.id}`) })),
    { id: "logout", label: "log out", hint: "action", run: logout },
  ], [chats, navigate, theme, toggleTheme, logout]);

  const matches = commands.filter(c => c.label.toLowerCase().includes(query.trim().toLowerCase())).slice(0, 12);

  const choose = command => {
    setOpen(false);
    command?.run();
  };
  const onInputKey = e => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelected(s => Math.min(s + 1, matches.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelected(s => Math.max(s - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      choose(matches[selected]);
    }
  };

  if (!open) return null;
  return <div className="fixed inset-0 z-40 flex items-start justify-center pt-[15vh] bg-bg/80" onMouseDown={() => setOpen(false)}>
      <div className="animate-fade-up w-full max-w-lg mx-4 rounded-xl border border-line bg-bg-panel overflow-hidden" onMouseDown={e => e.stopPropagation()}>
        <input ref={inputRef} value={query} onChange={e => {
        setQuery(e.target.value);
        setSelected(0);
      }} onKeyDown={onInputKey} placeholder="jump to a page, a chat, or an action..." className="w-full px-4 py-3 bg-transparent text-sm text-text placeholder:text-text-faint focus:outline-none border-b border-line" />
        <div className="max-h-80 overflow-y-auto py-1">
          {matches.length === 0 && <div className="px-4 py-3 text-xs text-text-faint">nothing matches "{query}"</div>}
          {matches.map((command, i) => <button key={command.id} onMouseEnter={() => setSelected(i)} onClick={() => choose(command)} className={`w-full flex items-center justify-between px-4 py-2 text-left text-sm transition-colors ${i === selected ? "bg-secondary/10 text-secondary-bright" : "text-text-muted"}`}>
              <span className="truncate">{command.label}</span>
              <span className="text-[10px] uppercase tracking-wide text-text-faint ml-3">{command.hint}</span>
            </button>)}
        </div>
      </div>
    </div>;
}
