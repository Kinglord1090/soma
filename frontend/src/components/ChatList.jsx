import { useState } from "react";
import Icon from "./Icon.jsx";
import { RAIL_HEADER_HEIGHT } from "./Sidebar.jsx";
export default function ChatList({
  chats,
  activeChatId,
  onSelect,
  onNew,
  onDelete,
  onRename,
  hasMore,
  onLoadMore,
  loadingMore
}) {
  const [collapsed, setCollapsed] = useState(() => {
    const stored = localStorage.getItem("soma_chatlist_collapsed");
    return stored === null ? window.innerWidth < 768 : stored === "1"; // closed by default on narrow screens
  });
  const [confirmingId, setConfirmingId] = useState(null);
  const [renamingId, setRenamingId] = useState(null);
  const [renameValue, setRenameValue] = useState("");
  const toggle = () => {
    setCollapsed(c => {
      localStorage.setItem("soma_chatlist_collapsed", !c ? "1" : "0");
      return !c;
    });
  };
  if (collapsed) {
    return <div className="w-10 shrink-0 border-r border-line/50 bg-bg-panel flex flex-col items-center">
        <div className={`${RAIL_HEADER_HEIGHT} w-full flex items-center justify-center`}>
          <button onClick={toggle} title="expand chats" aria-label="expand chats">
            <Icon className="text-text-faint hover:text-text-muted">▸</Icon>
          </button>
        </div>
        <button onClick={onNew} title="new chat" aria-label="new chat" className="w-8 h-8 mt-2 mb-2 shrink-0 rounded-xl bg-secondary/10 hover:bg-secondary/20 flex items-center justify-center transition-colors">
          <Icon className="text-secondary-bright" size="lg">+</Icon>
        </button>
        <div className="flex-1 overflow-y-auto w-full flex flex-col items-center gap-1 pb-2">
          {chats.map((c, i) => <button key={c.id} onClick={() => onSelect(c.id)} title={c.title || "New Chat"} aria-label={c.title || "New Chat"} className={`w-7 h-7 shrink-0 rounded-lg text-[11px] font-medium flex items-center justify-center transition-colors ${c.id === activeChatId ? "bg-secondary/20 text-secondary-bright" : "text-text-faint hover:text-text-muted hover:bg-bg-raised/70"}`}>
              {i + 1}
            </button>)}
        </div>
      </div>;
  }
  return <div className="w-64 shrink-0 border-r border-line/50 bg-bg-panel flex flex-col">
      <div className={`${RAIL_HEADER_HEIGHT} px-3 flex items-center gap-2`}>
        <button onClick={onNew} className="flex-1 text-sm px-4 py-2.5 rounded-full bg-secondary/10 text-secondary-bright hover:bg-secondary/20 transition-colors">
          + new chat
        </button>
        <button onClick={toggle} title="collapse" aria-label="collapse chats">
          <Icon className="text-text-faint hover:text-text-muted">◂</Icon>
        </button>
      </div>
      <div className="flex-1 overflow-y-auto px-2 py-1 space-y-0.5">
        {chats.length === 0 && <div className="text-text-faint text-xs px-3 py-4">no chats yet</div>}
        {chats.map(c => <div key={c.id} className={`group flex items-center gap-1 rounded-xl transition-colors ${c.id === activeChatId ? "bg-secondary/10" : "hover:bg-bg-raised/70"}`}>
            {renamingId === c.id ? <input autoFocus aria-label="chat name" value={renameValue} onChange={e => setRenameValue(e.target.value)} onBlur={() => {
          const trimmed = renameValue.trim();
          if (trimmed && trimmed !== c.title) onRename(c.id, trimmed);
          setRenamingId(null);
        }} onKeyDown={e => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing && e.keyCode !== 229) e.target.blur();
          if (e.key === "Escape") {
            setRenamingId(null);
          }
        }} className="flex-1 bg-bg-raised border border-secondary-dim rounded-lg px-3 py-2 text-sm text-text mx-1 focus:outline-none" /> : <button onClick={() => onSelect(c.id)} onDoubleClick={() => {
          setRenamingId(c.id);
          setRenameValue(c.title || "");
        }} onKeyDown={e => {
          if (e.key !== "F2") return;
          setRenamingId(c.id);
          setRenameValue(c.title || "");
        }} title="double-click or F2 to rename" className={`flex-1 text-left px-3 py-2.5 text-sm truncate ${c.id === activeChatId ? "text-secondary-bright" : "text-text-muted group-hover:text-text"}`}>
                {c.title || "New Chat"}
              </button>}
            {confirmingId === c.id ? <div className="flex items-center gap-1 pr-2 text-[10px]">
                <button onClick={() => {
            onDelete(c.id);
            setConfirmingId(null);
          }} className="text-ink-red hover:underline">
                  delete?
                </button>
                <button onClick={() => setConfirmingId(null)} className="text-text-faint hover:text-text-muted">
                  cancel
                </button>
              </div> : <button onClick={() => setConfirmingId(c.id)} title="delete chat" aria-label={`delete chat ${c.title || ""}`} className="reveal opacity-0 group-hover:opacity-100 text-text-faint hover:text-ink-red transition-opacity pr-2">
                <Icon>×</Icon>
              </button>}
          </div>)}
        {hasMore && <button onClick={onLoadMore} disabled={loadingMore} className="w-full text-center py-2 text-[11px] text-text-faint hover:text-text-muted disabled:opacity-50">
            {loadingMore ? "loading..." : "load more"}
          </button>}
      </div>
    </div>;
}
