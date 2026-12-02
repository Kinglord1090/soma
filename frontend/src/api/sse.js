import { useEffect, useRef, useState } from "react";
import { getToken } from "./client.js";

const EVENTS = ["chat_started", "memory_loaded", "planning_started", "plan_created", "task_started", "executor_update", "tool_call", "tool_result", "validation_started", "validation_passed", "validation_failed", "retry_started", "task_repair_started", "task_repaired", "task_split", "task_skipped", "replan_started", "input_required", "clarification_logged", "task_failed", "token", "final_answer", "retrospect_created", "done", "log"];

// Events arrive in bursts (one per streamed token, several per tool call). They are collected for a
// few milliseconds and handed over as one batch so React renders once per batch, not once per event.
const BATCH_MS = 30;

export function useChatStream(chatId, onEvents, onReconnect) {
  const [connected, setConnected] = useState(false);
  const onEventsRef = useRef(onEvents);
  onEventsRef.current = onEvents;
  const onReconnectRef = useRef(onReconnect);
  onReconnectRef.current = onReconnect;

  useEffect(() => {
    if (!chatId) return;
    const token = getToken();
    const source = new EventSource(`/api/chats/${chatId}/stream${token ? `?token=${encodeURIComponent(token)}` : ""}`);
    let queue = [];
    let timer = null;
    let hasConnectedBefore = false;

    const flush = () => {
      timer = null;
      const batch = queue;
      queue = [];
      onEventsRef.current?.(batch);
    };
    const enqueue = (name, data) => {
      queue.push([name, data]);
      if (timer === null) timer = setTimeout(flush, BATCH_MS);
    };

    source.onopen = () => {
      setConnected(true);
      if (hasConnectedBefore) onReconnectRef.current?.();
      hasConnectedBefore = true;
    };
    source.onerror = () => setConnected(false);
    source.addEventListener("heartbeat", () => setConnected(true));
    for (const name of EVENTS) {
      source.addEventListener(name, e => {
        let data = {};
        try {
          data = JSON.parse(e.data);
        } catch {}
        enqueue(name, data);
      });
    }

    return () => {
      clearTimeout(timer);
      source.close();
      setConnected(false);
    };
  }, [chatId]);

  return { connected };
}
