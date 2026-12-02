"""Per-chat Server-Sent Events bus: the engine publishes, connected browsers subscribe."""
import asyncio
import json
import time
from collections import defaultdict

HEARTBEAT_SECONDS = 5

_queues: dict[str, list[asyncio.Queue]] = defaultdict(list)

ALLOWED_EVENTS = {
    "chat_started", "memory_loaded", "planning_started", "plan_created",
    "task_started", "executor_update", "tool_call", "tool_result",
    "validation_started", "validation_passed", "validation_failed",
    "retry_started", "task_repair_started", "task_repaired", "task_split",
    "task_skipped", "replan_started", "input_required",
    "clarification_logged", "task_failed", "token", "final_answer",
    "retrospect_created", "done", "log",
}


def _frame(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def publish(chat_id: str, event: str, data: dict) -> None:
    if event not in ALLOWED_EVENTS:
        raise ValueError(f"unregistered SSE event type: {event}")
    frame = _frame(event, data)
    for queue in list(_queues.get(chat_id, [])):
        await queue.put(frame)


def subscribe(chat_id: str) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue()
    _queues[chat_id].append(queue)
    return queue


def unsubscribe(chat_id: str, queue: asyncio.Queue) -> None:
    queues = _queues.get(chat_id)
    if queues and queue in queues:
        queues.remove(queue)
    if not queues:
        _queues.pop(chat_id, None)  # otherwise every chat ever opened keeps an entry


async def stream(chat_id: str):
    """Yields frames for one browser tab. A `heartbeat` event goes out on connect and whenever the
    chat is quiet, so the UI can tell "connected and waiting" apart from "connection lost"."""
    queue = subscribe(chat_id)
    try:
        yield _frame("heartbeat", {"ts": time.time()})
        while True:
            try:
                yield await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
            except asyncio.TimeoutError:
                yield _frame("heartbeat", {"ts": time.time()})
    finally:
        unsubscribe(chat_id, queue)
