"""Pause and resume plumbing: lets a task wait for the user's answer."""
import asyncio

_pending_futures: dict[str, "asyncio.Future"] = {}


class PendingInputRequired(Exception):
    def __init__(self, kind: str, payload: dict) -> None:
        self.kind = kind
        self.payload = payload
        super().__init__(f"pending input required: {kind}")


def register_wait(task_id: str) -> asyncio.Future:
    fut: asyncio.Future = asyncio.get_event_loop().create_future()
    _pending_futures[task_id] = fut
    return fut


def resolve_wait(task_id: str, payload: dict) -> bool:
    fut = _pending_futures.pop(task_id, None)
    if fut is None or fut.done():
        return False
    fut.set_result(payload)
    return True


async def wait_for_input_or_timeout(task_id: str, timeout_seconds: float) -> dict:
    fut = register_wait(task_id)
    try:
        return await asyncio.wait_for(fut, timeout=timeout_seconds)
    except asyncio.TimeoutError:
        _pending_futures.pop(task_id, None)
        return {"approved": False, "answer": None, "timed_out": True}
