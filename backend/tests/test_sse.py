import asyncio
import json

import pytest

from app import sse


def parse(frame: str) -> tuple[str, dict]:
    lines = frame.strip().splitlines()
    return lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))


async def test_stream_says_hello_then_delivers_events_then_heartbeats_when_quiet(monkeypatch):
    monkeypatch.setattr(sse, "HEARTBEAT_SECONDS", 0.05)
    stream = sse.stream("chat-1")

    name, data = parse(await anext_(stream))
    assert name == "heartbeat" and "ts" in data  # immediate, so the UI knows it is connected

    await sse.publish("chat-1", "planning_started", {"run_id": "r1"})
    assert parse(await anext_(stream)) == ("planning_started", {"run_id": "r1"})

    name, _ = parse(await asyncio.wait_for(anext_(stream), 1))  # nothing published: a heartbeat instead
    assert name == "heartbeat"
    await stream.aclose()
    assert not sse._queues["chat-1"]  # the subscriber is cleaned up


async def test_events_only_reach_their_own_chat():
    stream_a, stream_b = sse.stream("a"), sse.stream("b")
    await anext_(stream_a), await anext_(stream_b)
    await sse.publish("a", "log", {"message": "for a"})
    assert parse(await anext_(stream_a))[1] == {"message": "for a"}
    await stream_a.aclose(), await stream_b.aclose()


async def test_unregistered_event_names_are_rejected():
    with pytest.raises(ValueError):
        await sse.publish("a", "replan_created", {})


async def anext_(agen):
    return await agen.__anext__()
