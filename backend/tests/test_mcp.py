"""MCP client + registry glue, tested against tests/fake_mcp_server.py (a real subprocess speaking real stdio JSON-RPC)."""
import asyncio
import json
import os
import sys

import pytest

from app.tools.mcp_client import McpManager, load_config, render_parameters
from app.tools.registry import REGISTRY, tools_listing_for_prompt

FAKE = os.path.join(os.path.dirname(__file__), "fake_mcp_server.py")


def cfg(**overrides):
    base = {"command": sys.executable, "args": [FAKE], "env": {}, "cwd": None, "enabled": True, "tools": None, "timeout": 20.0, "startup_timeout": 30.0}
    return {**base, **overrides}


async def start_server(manager, name, config):
    """Configures and starts one server; True if it connected."""
    await manager.upsert(name, config)
    return manager.status[name]["state"] == "connected"


@pytest.fixture
async def manager(tmp_path):
    before = set(REGISTRY)
    m = McpManager()
    m.config_path = str(tmp_path / "mcp_servers.json")
    yield m
    await m.stop_all()
    assert set(REGISTRY) == before  # nothing leaks into the shared registry


async def wait_for(predicate, timeout=5.0):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if predicate():
            return True
        await asyncio.sleep(0.05)
    return predicate()


# ---- config ---------------------------------------------------------------

def test_no_config_file_means_no_servers(tmp_path):
    assert load_config(str(tmp_path / "missing.json")) == {}


def test_config_accepts_mcpservers_wrapper_or_bare_object_and_fills_defaults(tmp_path):
    body = {"a": {"command": "node", "args": ["s.js"]}}
    for doc in ({"mcpServers": body}, body):
        path = tmp_path / "c.json"
        path.write_text(json.dumps(doc))
        assert load_config(str(path))["a"] == {"command": "node", "args": ["s.js"], "env": {}, "cwd": None, "enabled": True, "tools": None, "timeout": 120.0, "startup_timeout": 30.0}


@pytest.mark.parametrize("bad", [
    {"bad name!": {"command": "x"}},
    {"a": {}},
    {"a": {"command": ""}},
    {"a": {"command": "x", "args": "nope"}},
    {"a": {"command": "x", "env": {"K": 1}}},
    {"a": {"command": "x", "tools": "search"}},
    {"a": {"command": "x", "timeout": 0}},
    {"a": {"command": "x", "timeout": True}},
    {"a": {"command": "x", "startup_timeout": -1}},
    {"x" * 33: {"command": "x"}},
])
def test_invalid_config_is_rejected(tmp_path, bad):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"mcpServers": bad}))
    with pytest.raises(ValueError):
        load_config(str(path))


def test_bundled_example_config_is_valid_and_disabled():
    example = os.path.join(os.path.dirname(__file__), "..", "mcp_servers.example.json")
    servers = load_config(example)
    assert servers and all(not s["enabled"] for s in servers.values())


async def test_start_all_survives_a_broken_config_and_starts_nothing(tmp_path, manager, caplog):
    path = tmp_path / "c.json"
    path.write_text("{not json")
    await manager.start_all(str(path))
    assert not manager.servers


# ---- schema rendering -----------------------------------------------------

def test_render_parameters():
    schema = {"properties": {
        "q": {"type": "string", "description": "query"},
        "n": {"type": "integer", "default": 5},
        "mode": {"enum": ["a", "b"]},
        "tags": {"type": "array", "items": {"type": "string"}},
        "either": {"anyOf": [{"type": "string"}, {"type": "number"}]},
    }, "required": ["q"]}
    assert render_parameters(schema) == [
        "q: string — query", "n: integer (optional, default=5)", "mode: enum(a|b) (optional)",
        "tags: array<string> (optional)", "either: string|number (optional)",
    ]
    assert render_parameters(None) == [] and render_parameters({}) == []


# ---- discovery + registry -------------------------------------------------

async def test_tools_from_every_page_are_registered_like_native_tools(manager):
    assert await start_server(manager, "fake", cfg())
    for name in ("echo", "add", "boom", "slow", "big", "img", "die", "ask_ping", "add_tool"):  # page 1 and page 2
        spec = REGISTRY[f"fake__{name}"]
        assert spec.source == "mcp" and spec.category == "mcp:fake"
        assert not spec.network and not spec.uses_whitelist  # no whitelist involvement
    assert REGISTRY["fake__echo"].description == "Echo text back."
    assert REGISTRY["fake__add"].parameters == ["a: integer", "b: integer", "mode: enum(fast|exact) (optional, default='exact')"]
    listing = tools_listing_for_prompt()
    assert "- fake__echo(text: string — what to echo) — Echo text back." in listing
    assert "- fake__boom(no parameters)" in listing


async def test_tool_names_are_sanitized(manager):
    await start_server(manager, "fake", cfg())
    assert "fake__weird_name_" in REGISTRY
    assert (await REGISTRY["fake__weird_name_"].fn()).output == "weird ok"  # calls the server's real name


async def test_allow_list_exposes_only_named_tools(manager):
    await start_server(manager, "fake", cfg(tools=["echo", "add"]))
    assert {k for k in REGISTRY if k.startswith("fake__")} == {"fake__echo", "fake__add"}


async def test_disabled_servers_are_not_started(tmp_path, manager):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"mcpServers": {"fake": {"command": sys.executable, "args": [FAKE], "enabled": False}}}))
    await manager.start_all(str(path))
    assert not manager.servers and not any(k.startswith("fake__") for k in REGISTRY)


async def test_start_all_reads_the_config_file(tmp_path, manager):
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"mcpServers": {"fake": {"command": sys.executable, "args": [FAKE]}}}))
    await manager.start_all(str(path))
    assert "fake__echo" in REGISTRY


# ---- calling --------------------------------------------------------------

async def test_calls_and_result_conversion(manager):
    await start_server(manager, "fake", cfg())
    call = lambda name, **kw: REGISTRY[f"fake__{name}"].fn(**kw)  # noqa: E731

    assert (await call("echo", text="héllo")).output == "héllo"
    assert (await call("add", a=2, b=40)).output == "42"

    res = await call("boom")
    assert not res.success and res.error == "kaboom" and res.output == ""

    res = await call("img")
    assert res.success and res.output == "[image omitted: image/png]\ncaption"

    big = await call("big", n=300_000)  # far past asyncio's default 64KB line limit
    assert big.success and len(big.output) == 300_000


async def test_server_initiated_ping_is_answered(manager):
    await start_server(manager, "fake", cfg())
    res = await REGISTRY["fake__ask_ping"].fn()
    assert res.success and "client answered ping with {}" in res.output


async def test_concurrent_calls_are_matched_to_the_right_replies(manager):
    await start_server(manager, "fake", cfg())
    results = await asyncio.gather(*(REGISTRY["fake__echo"].fn(text=f"m{i}") for i in range(20)))
    assert [r.output for r in results] == [f"m{i}" for i in range(20)]


async def test_call_timeout_returns_an_error_and_the_server_recovers(manager):
    await start_server(manager, "fake", cfg(timeout=0.3))
    res = await REGISTRY["fake__slow"].fn(seconds=1.0)
    assert not res.success and "did not answer" in res.error
    await asyncio.sleep(1.0)  # the single-threaded fake finishes `slow` now and sends a late reply nobody is waiting for
    assert (await REGISTRY["fake__echo"].fn(text="still alive")).output == "still alive"


async def test_list_changed_notification_refreshes_the_tools(manager):
    await start_server(manager, "fake", cfg())
    assert "fake__extra" not in REGISTRY
    await REGISTRY["fake__add_tool"].fn()
    assert await wait_for(lambda: "fake__extra" in REGISTRY)
    assert (await REGISTRY["fake__extra"].fn()).output == "extra ok"


# ---- failure handling -----------------------------------------------------

async def test_a_crashing_server_loses_its_tools_but_not_other_servers(manager):
    await start_server(manager, "a", cfg())
    await start_server(manager, "b", cfg())
    res = await REGISTRY["a__die"].fn()
    assert not res.success and "exited" in res.error
    assert await wait_for(lambda: not any(k.startswith("a__") for k in REGISTRY))
    assert "a" not in manager.servers
    assert (await REGISTRY["b__echo"].fn(text="b is fine")).output == "b is fine"


async def test_missing_command_is_skipped_without_raising(manager):
    assert not await start_server(manager, "ghost", cfg(command="definitely-not-a-real-command-xyz"))
    assert "ghost" not in manager.servers and manager.status["ghost"]["state"] == "failed"


async def test_server_that_never_answers_initialize_is_skipped(manager):
    ok = await start_server(manager, "mute", cfg(env={"FAKE_MCP_MODE": "silent"}, startup_timeout=0.5))
    assert not ok and "mute" not in manager.servers


async def test_stop_all_terminates_processes_and_removes_tools(manager):
    await start_server(manager, "fake", cfg())
    proc = manager.servers["fake"]._proc
    await manager.stop_all()
    assert proc.returncode is not None
    assert not any(k.startswith("fake__") for k in REGISTRY)


async def test_calling_a_stopped_server_gives_a_clean_error(manager):
    await start_server(manager, "fake", cfg())
    fn = REGISTRY["fake__echo"].fn
    await manager.stop_all()
    res = await fn(text="x")
    assert not res.success and "not running" in res.error


# ---- through the executor ------------------------------------------------

async def test_executor_dispatches_mcp_tools_without_touching_the_whitelist(manager, monkeypatch, tmp_path):
    from app.agents import executor as executor_mod

    async def must_not_be_called(*a, **k):
        raise AssertionError("MCP tools must not load or apply any whitelist")

    monkeypatch.setattr(executor_mod, "load_whitelist_patterns", must_not_be_called)
    await start_server(manager, "fake", cfg())
    ex = executor_mod.Executor(str(tmp_path))
    usage = executor_mod.LLMResponse(content="", prompt_tokens=0, completion_tokens=0)
    replies = iter([
        # the model also tries to smuggle in an argument the server doesn't declare; the server decides what to do with it
        ({"tool_calls": [{"tool": "fake__add", "arguments": '{"a": 1, "b": 2}'}, {"tool": "fake__boom", "arguments": {}}], "done": False, "result": ""}, usage),
        ({"tool_calls": [], "done": True, "result": "done"}, usage),
    ])

    async def fake_complete_json(*a, **k):
        return next(replies)

    monkeypatch.setattr(ex.llm, "complete_json", fake_complete_json)
    outcome = await ex.execute_task("t", "c", {}, None, run_context={"user_id": "u", "chat_id": "c"}, db=object())
    add, boom = outcome.tool_log
    assert add["success"] and add["output"] == "3"
    assert not boom["success"] and boom["output"] == "kaboom"
    assert outcome.result == "done"
