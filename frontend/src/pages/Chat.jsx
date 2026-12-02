import { copyText } from "../clipboard";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useActivity } from "../ActivityContext.jsx";
import { api } from "../api/client.js";
import { useChatStream } from "../api/sse.js";
import ChatList from "../components/ChatList.jsx";
import ContextBreakdownPanel from "../components/ContextBreakdownPanel.jsx";
import ContextUsageBar from "../components/ContextUsageBar.jsx";
import CopyButton from "../components/CopyButton.jsx";
import EmptyState from "../components/EmptyState.jsx";
import Icon from "../components/Icon.jsx";
import Markdown from "../components/Markdown.jsx";
import RunPanel from "../components/RunPanel.jsx";
import { useToast } from "../components/Toasts.jsx";
import { useTicker } from "../hooks.js";
import { ACTIVE_STATUSES, applyEvents, attachRunId, formatDuration, mergeRuns, newRun, runFromHistory, summarizeRun } from "../runEvents.js";
import { buildTimeline, isSettledDirectReply, mergeMessages } from "../timeline.js";

const CHAT_PAGE_SIZE = 30;
const STICK_TO_BOTTOM_PX = 80;
const ORPHAN_RESYNC_MS = 2000;

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

// Resolves once `test()` is true, or after `timeoutMs` (whichever comes first).
async function waitUntil(test, timeoutMs) {
  for (let waited = 0; !test() && waited < timeoutMs; waited += 50) await wait(50);
}

const formatTokens = n => n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n);
const newClientId = () => `c-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
const historyToRuns = runs => runs.slice().reverse().map(runFromHistory);

export default function ChatPage() {
  const [params, setParams] = useSearchParams();
  const activeChatId = params.get("c");
  const toast = useToast();
  const { setActiveRuns } = useActivity();

  const [chats, setChats] = useState([]);
  const [chatsHasMore, setChatsHasMore] = useState(false);
  const [chatsLoadingMore, setChatsLoadingMore] = useState(false);
  const [messages, setMessages] = useState([]);
  const [runs, setRuns] = useState([]);
  const [input, setInput] = useState("");
  const [showJump, setShowJump] = useState(false);
  const [loadedChatId, setLoadedChatId] = useState(null);
  const [contextUsage, setContextUsage] = useState(null);
  const [breakdownOpen, setBreakdownOpen] = useState(false);
  const [contextBreakdown, setContextBreakdown] = useState(null);

  const scrollRef = useRef(null);
  const inputRef = useRef(null);
  const stickToBottom = useRef(true);
  const lastPrompt = useRef("");

  // Refs mirror state that event handlers need to read synchronously, so a burst of SSE events or
  // several quick sends never works from a stale copy.
  const runsRef = useRef([]);
  const chatIdRef = useRef(activeChatId);
  chatIdRef.current = activeChatId;
  const chatCreation = useRef(null);
  const chatCount = useRef(0);
  const justCreatedChatRef = useRef(null);
  const orphans = useRef(new Map());
  const orphanTimer = useRef(null);

  const commitRuns = useCallback(update => {
    runsRef.current = typeof update === "function" ? update(runsRef.current) : update;
    setRuns(runsRef.current);
  }, []);

  // ---- chat list ----
  const refreshChats = useCallback(async () => {
    const limit = Math.max(CHAT_PAGE_SIZE, chatCount.current); // keep the pages already loaded
    const list = await api.chats.list(limit, 0);
    chatCount.current = list.length;
    setChats(list);
    setChatsHasMore(list.length === limit);
  }, []);
  const loadMoreChats = async () => {
    setChatsLoadingMore(true);
    try {
      const more = await api.chats.list(CHAT_PAGE_SIZE, chats.length);
      chatCount.current = chats.length + more.length;
      setChats(prev => [...prev, ...more]);
      setChatsHasMore(more.length === CHAT_PAGE_SIZE);
    } finally {
      setChatsLoadingMore(false);
    }
  };
  useEffect(() => {
    refreshChats();
  }, [refreshChats]);

  // ---- loading a chat's history ----
  const resync = useCallback(async chatId => {
    const [serverMessages, history] = await Promise.all([
      api.chats.messages(chatId).catch(() => null),
      api.history.runs(chatId, 200, 0).catch(() => null),
    ]);
    if (chatIdRef.current !== chatId) return;
    if (history) {
      const restored = historyToRuns(history);
      commitRuns(mergeRuns(restored, runsRef.current));
      restored.forEach(r => orphans.current.delete(r.runId));
    }
    if (serverMessages) setMessages(prev => mergeMessages(serverMessages, prev, runsRef.current));
  }, [commitRuns]);

  useEffect(() => {
    orphans.current.clear();
    clearTimeout(orphanTimer.current);
    if (!activeChatId) {
      setInput("");
      lastPrompt.current = "";
      setContextBreakdown(null);
      setMessages([]);
      commitRuns([]);
      setContextUsage(null);
      setBreakdownOpen(false);
      setLoadedChatId(null);
      return;
    }
    if (justCreatedChatRef.current === activeChatId) {
      justCreatedChatRef.current = null;
      setLoadedChatId(activeChatId);
      return;
    }
    setMessages([]);
    commitRuns([]);
    setContextUsage(null);
    setContextBreakdown(null);
    setBreakdownOpen(false);
    setLoadedChatId(null);
    setInput(""); // switching chats starts from a clean slate
    lastPrompt.current = "";
    stickToBottom.current = true;
    resync(activeChatId).then(() => {
      if (chatIdRef.current === activeChatId) setLoadedChatId(activeChatId);
    });
  }, [activeChatId, commitRuns, resync]);

  // ---- context usage ----
  const refreshContextUsage = useCallback(() => {
    if (chatIdRef.current) api.chats.contextUsage(chatIdRef.current).then(setContextUsage).catch(() => {});
  }, []);
  const refreshContextBreakdown = useCallback(() => {
    if (chatIdRef.current) api.chats.contextBreakdown(chatIdRef.current).then(setContextBreakdown).catch(() => {});
  }, []);
  useEffect(() => {
    refreshContextUsage();
  }, [refreshContextUsage, messages.length, activeChatId]);
  const toggleBreakdown = () => {
    if (!breakdownOpen) refreshContextBreakdown();
    setBreakdownOpen(open => !open);
  };
  const refreshContextViews = () => {
    refreshContextUsage();
    if (breakdownOpen) refreshContextBreakdown();
  };
  const summarizeChat = async () => {
    if (!activeChatId) return false;
    try {
      const result = await api.chats.summarize(activeChatId);
      const skipped = { already_compact: "This chat is already compact; summarizing wouldn't save anything.", nothing_to_summarize: "Nothing to summarize yet." };
      toast(result.runs_summarized === 0 ? skipped[result.reason] : `Chat history summarized: ${formatTokens(result.used_tokens_before)} → ${formatTokens(result.used_tokens_after)} tokens.`, "success");
      refreshContextViews();
      return true;
    } catch (err) {
      toast(`Couldn't summarize: ${err.message}`, "error");
      return false;
    }
  };
  const copyContext = async () => {
    if (!activeChatId) return false;
    try {
      const { text } = await api.chats.contextText(activeChatId);
      await copyText(text);
      return true;
    } catch (err) {
      toast(`Couldn't copy the context: ${err.message}`, "error");
      return false;
    }
  };
  const dropOlderContext = async () => {
    if (!activeChatId) return false;
    try {
      await api.chats.dropOlderContext(activeChatId);
      toast("Older context dropped. It stays in history, but SOMA no longer reads it.", "success");
      refreshContextViews();
      return true;
    } catch (err) {
      toast(`Couldn't drop older context: ${err.message}`, "error");
      return false;
    }
  };

  // ---- live events ----
  const holdOrphans = useCallback(orphaned => {
    for (const [name, data] of orphaned) {
      const held = orphans.current.get(data.run_id) || [];
      orphans.current.set(data.run_id, [...held, [name, data]]);
    }
    // Normally the POST reply attaches the run id within milliseconds. If it never does (the run was
    // started from another tab), fall back to reloading the chat from the server.
    clearTimeout(orphanTimer.current);
    orphanTimer.current = setTimeout(() => {
      if (orphans.current.size > 0 && chatIdRef.current) resync(chatIdRef.current);
    }, ORPHAN_RESYNC_MS);
  }, [resync]);

  const onSseEvents = useCallback(batch => {
    const finished = batch.some(([name]) => name === "done");
    const { runs: next, orphaned } = applyEvents(runsRef.current, batch.filter(([name]) => name !== "done"));
    if (next !== runsRef.current) commitRuns(next);
    if (orphaned.length) holdOrphans(orphaned);
    if (finished && chatIdRef.current) {
      refreshChats();
      resync(chatIdRef.current);
      refreshContextUsage();
    }
  }, [commitRuns, holdOrphans, refreshChats, refreshContextUsage, resync]);

  const { connected } = useChatStream(activeChatId, onSseEvents, () => activeChatId && resync(activeChatId));
  const connectedRef = useRef(false);
  connectedRef.current = connected;

  // ---- sending: never blocked, every send becomes its own run ----
  const ensureChat = useCallback(prompt => {
    if (chatIdRef.current) return Promise.resolve(chatIdRef.current);
    if (!chatCreation.current) {
      chatCreation.current = api.chats.create(prompt.slice(0, 60)).then(async chat => {
        justCreatedChatRef.current = chat.id;
        chatIdRef.current = chat.id;
        setParams({ c: chat.id });
        refreshChats();
        // The stream has no replay, so the first run's early events would be lost if it started before
        // this chat's connection is up.
        connectedRef.current = false;
        await waitUntil(() => connectedRef.current, 3000);
        return chat.id;
      }).finally(() => {
        chatCreation.current = null;
      });
    }
    return chatCreation.current;
  }, [refreshChats, setParams]);

  const registerRun = useCallback((clientId, runId) => {
    commitRuns(prev => attachRunId(prev, clientId, runId));
    const held = orphans.current.get(runId);
    if (held) {
      orphans.current.delete(runId);
      commitRuns(prev => applyEvents(prev, held).runs);
    }
  }, [commitRuns]);

  const failRun = useCallback((clientId, message) => {
    commitRuns(prev => prev.map(r => r.clientId === clientId ? { ...r, status: "error", error: message, activity: "", finishedAt: Date.now() } : r));
    toast(`Couldn't send that: ${message}`, "error");
  }, [commitRuns, toast]);

  const handleSend = () => {
    const content = input.trim();
    if (!content) return;
    if (contextUsage?.over_limit) {
      toast("Context limit reached for this chat. Summarize it or drop older context first.", "error");
      return;
    }
    const clientId = newClientId();
    lastPrompt.current = content;
    setInput("");
    stickToBottom.current = true;
    setMessages(prev => [...prev, { id: `tmp-${clientId}`, clientId, role: "user", content, created_at: new Date().toISOString() }]);
    commitRuns(prev => [...prev, newRun(clientId)]);
    ensureChat(content)
      .then(chatId => api.chats.send(chatId, content))
      .then(({ run_id }) => registerRun(clientId, run_id))
      .catch(err => failRun(clientId, err.message));
  };

  const handleCancel = useCallback(async runId => {
    const chatId = chatIdRef.current;
    if (!chatId || !runId) return;
    commitRuns(prev => prev.map(r => r.runId === runId ? { ...r, status: "cancelling", activity: "Cancelling" } : r));
    try {
      await api.chats.cancelRun(chatId, runId);
    } catch (err) {
      commitRuns(prev => prev.map(r => r.runId === runId ? { ...r, status: "running" } : r));
      toast(`Couldn't cancel the run: ${err.message}`, "error");
    }
  }, [commitRuns, toast]);

  const handleRespond = useCallback(async (taskId, kind, payload, runId) => {
    if (chatIdRef.current) await api.chats.respond(chatIdRef.current, taskId, kind, payload, runId);
  }, []);

  const handleNew = () => {
    setParams({});
    inputRef.current?.focus();
  };
  const handleDelete = async id => {
    await api.chats.delete(id);
    if (id === activeChatId) setParams({});
    await refreshChats();
  };
  const handleRename = async (id, title) => {
    await api.chats.rename(id, title);
    await refreshChats();
  };

  // ---- derived view state ----
  const timeline = useMemo(() => buildTimeline(messages, runs), [messages, runs]);
  const activeRuns = useMemo(() => runs.filter(r => ACTIVE_STATUSES.includes(r.status)), [runs]);
  const [totalIn, totalOut] = useMemo(() => runs.reduce(([i, o], r) => {
    const s = summarizeRun(r);
    return [i + s.tokensIn, o + s.tokensOut];
  }, [0, 0]), [runs]);

  // The sidebar's SOMA mark and the browser tab both show that work is happening.
  useEffect(() => {
    setActiveRuns(activeRuns.length);
    return () => setActiveRuns(0);
  }, [activeRuns.length, setActiveRuns]);
  const now = useTicker(activeRuns.length > 0);
  useEffect(() => {
    if (activeRuns.length === 0) {
      document.title = "SOMA";
      return;
    }
    const oldest = Math.min(...activeRuns.map(r => r.startedAt));
    document.title = `SOMA · working… ${formatDuration(Math.max(0, Math.round((now - oldest) / 1000)))}`;
  }, [activeRuns, now]);
  useEffect(() => () => {
    document.title = "SOMA";
  }, []);

  // ---- scrolling: follow new content unless the user scrolled up to read ----
  const latestSignature = `${timeline.length}:${runs.length ? runs[runs.length - 1].streamingAnswer.length : 0}:${runs.length ? runs[runs.length - 1].activityAt : 0}`;
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    if (stickToBottom.current) el.scrollTop = el.scrollHeight;
    else setShowJump(true);
  }, [latestSignature]);
  const onScroll = () => {
    const el = scrollRef.current;
    stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < STICK_TO_BOTTOM_PX;
    if (stickToBottom.current) setShowJump(false);
  };
  const jumpToLatest = () => {
    stickToBottom.current = true;
    setShowJump(false);
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  };

  // Sized from the value, so recalled, picked and cleared text fit as well as typed text.
  useLayoutEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    if (input) el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  }, [input]);

  const fillInput = text => {
    setInput(text);
    inputRef.current?.focus();
  };
  const onComposerKey = e => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (e.nativeEvent.isComposing || e.keyCode === 229) return; // Enter is confirming IME text
      handleSend();
    } else if (e.key === "ArrowUp" && !input && lastPrompt.current) {
      e.preventDefault();
      setInput(lastPrompt.current);
    }
  };

  const activeChatTitle = chats.find(c => c.id === activeChatId)?.title;
  const isLoadingChat = Boolean(activeChatId) && loadedChatId !== activeChatId;
  const showEmptyState = !isLoadingChat && timeline.length === 0;

  return <div className="flex h-full">
      <ChatList chats={chats} activeChatId={activeChatId} onSelect={id => setParams({ c: id })} onNew={handleNew} onDelete={handleDelete} onRename={handleRename} hasMore={chatsHasMore} onLoadMore={loadMoreChats} loadingMore={chatsLoadingMore} />

      <div className="flex-1 min-w-0 flex flex-col">
        {activeChatId && <div className="shrink-0 border-b border-line px-3 sm:px-6 py-2.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
            <div className="flex items-center gap-2 min-w-0">
              <div className="text-sm text-text-muted truncate">{activeChatTitle || "New Chat"}</div>
              <span title={connected ? "live updates connected" : "reconnecting..."} className={`inline-block w-1.5 h-1.5 rounded-full shrink-0 ${connected ? "bg-accent-green" : "bg-accent-orange animate-pulse"}`} />
              {!connected && <span className="text-[11px] text-ink-orange">reconnecting…</span>}
            </div>
            {contextUsage && <>
                <ContextUsageBar usage={contextUsage} onToggleBreakdown={toggleBreakdown} breakdownOpen={breakdownOpen} />
                {breakdownOpen && <ContextBreakdownPanel breakdown={contextBreakdown} onSummarize={summarizeChat} onDropOlderContext={dropOlderContext} onCopyContext={copyContext} onClose={() => setBreakdownOpen(false)} />}
              </>}
            <div className="hidden sm:flex text-xs text-text-faint items-center gap-1.5 shrink-0">
              <Icon className="text-secondary-bright">⛁</Icon>
              {totalIn.toLocaleString()}/{totalOut.toLocaleString()} tokens
            </div>
          </div>}

        <div className="relative flex-1 min-h-0">
          <div ref={scrollRef} onScroll={onScroll} className="h-full overflow-y-auto px-3 sm:px-6 py-5 space-y-3">
            {isLoadingChat && <div className="space-y-3 animate-pulse" aria-label="loading chat">
                <div className="ml-auto h-9 w-1/3 rounded-lg bg-bg-raised" />
                <div className="h-14 w-2/3 rounded-lg bg-bg-panel border border-line" />
                <div className="ml-auto h-9 w-1/4 rounded-lg bg-bg-raised" />
              </div>}
            {showEmptyState && <EmptyState onPick={fillInput} />}
            {!isLoadingChat && timeline.map(item => {
            if (item.kind === "message") {
              const m = item.message;
              const isUser = m.role === "user";
              return <div key={item.key} className={`animate-fade-up group flex ${isUser ? "justify-end" : "justify-start"}`}>
                    <div className={`relative max-w-2xl rounded-lg px-4 py-2.5 text-sm ${isUser ? "bg-secondary-dim/40 border border-secondary-dim text-text whitespace-pre-wrap break-words" : "bg-bg-panel border border-line text-text"}`}>
                      {isUser ? m.content : <Markdown text={m.content} />}
                      {!isUser && <CopyButton text={m.content} className="absolute top-1.5 right-2 opacity-0 group-hover:opacity-100" />}
                    </div>
                  </div>;
            }
            if (item.kind === "run") {
              return <RunPanel key={item.key} run={item.run} onRespond={handleRespond} onCancel={handleCancel} />;
            }
            const run = item.run;
            const showDirectReplyTokens = isSettledDirectReply(run) && (run.planningPromptTokens || run.planningCompletionTokens);
            return <div key={item.key} className="animate-fade-up group flex justify-start">
                  <div className="relative max-w-2xl rounded-lg px-4 py-2.5 text-sm bg-bg-panel border border-line text-text">
                    {run.finalAnswer ? <Markdown text={run.finalAnswer} /> : <span className="whitespace-pre-wrap break-words">
                        {run.streamingAnswer}
                        <span className="caret" />
                      </span>}
                    {run.finalAnswer && <CopyButton text={run.finalAnswer} className="absolute top-1.5 right-2 opacity-0 group-hover:opacity-100" />}
                    {showDirectReplyTokens && <div className="text-[10px] text-text-faint mt-1.5 pt-1.5 border-t border-line/60">
                        {run.planningPromptTokens}/{run.planningCompletionTokens} tokens
                      </div>}
                  </div>
                </div>;
          })}
          </div>
          {showJump && <button onClick={jumpToLatest} className="animate-fade-up absolute bottom-3 left-1/2 -translate-x-1/2 px-3 py-1.5 rounded-full border border-secondary-dim bg-bg-panel text-xs text-secondary-bright hover:bg-secondary/10 transition-colors">
              ↓ latest
            </button>}
        </div>

        <div className="border-t border-line p-4">
          <div className="max-w-4xl mx-auto">
            <div className="flex items-end gap-2">
              <textarea ref={inputRef} value={input} aria-label="message SOMA" onChange={e => setInput(e.target.value)} onKeyDown={onComposerKey} placeholder="describe what you want SOMA to do..." rows={1} autoFocus autoComplete="off" autoCorrect="off" spellCheck="false" className="flex-1 min-w-0 resize-none bg-bg-raised border border-line rounded-md px-3 py-2.5 text-sm text-text placeholder:text-text-faint placeholder:whitespace-nowrap placeholder:overflow-hidden focus:outline-none focus:border-secondary" />
              <button onClick={handleSend} disabled={!input.trim()} className="px-4 py-2.5 rounded-md bg-secondary-dim/40 border border-secondary-dim text-secondary-bright text-sm hover:bg-secondary-dim/60 disabled:opacity-40 transition-colors">
                send
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>;
}
