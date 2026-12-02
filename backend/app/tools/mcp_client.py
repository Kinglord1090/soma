"""Minimal MCP (Model Context Protocol) client over stdio, plus the registry glue.

SOMA ships with no MCP servers. Listing one in `SOMA_MCP_CONFIG` (default
`./data/mcp_servers.json`) is all it takes: at startup each enabled server is launched as a
local subprocess, its tools are discovered and added to the tool registry as `<server>__<tool>`,
and the Planner/Executor see them like any other tool. No whitelist applies to them — the
whitelist exists to keep the model from wandering the web, and MCP servers are something the
user has explicitly installed and configured.

Config file (same shape as other MCP clients, so an existing `mcpServers` block can be pasted in):

    {"mcpServers": {"notes": {
        "command": "node", "args": ["server.js"],   # required / optional
        "env": {"API_TOKEN": "..."}, "cwd": "/path",  # optional
        "enabled": true,                              # optional, default true
        "tools": ["search", "read"],                  # optional allow-list; omit to expose every tool
        "timeout": 120,                               # optional per-call seconds, default 120
        "startup_timeout": 30                         # optional seconds to wait for the handshake, default 30
    }}}

Exposing fewer tools is how you keep the tool list (and so every prompt) small — nothing is truncated.
Protocol notes: newline-delimited JSON-RPC 2.0 over the child's stdin/stdout, only the `tools`
feature is used, and server requests other than `ping` are answered "method not found".
"""
import asyncio
import json
import logging
import os
import re
import shutil
from collections import deque

from app.config import get_settings
from app.tools.base import ToolResult
from app.tools.registry import REGISTRY, ToolSpec

logger = logging.getLogger("soma.mcp")

CLIENT_PROTOCOL_VERSION = "2025-06-18"
_STREAM_LIMIT = 2**30  # read-buffer high-water mark for one JSON line (not preallocated) so big tool results never overrun it
_SERVER_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_UNSAFE_TOOL_CHARS = re.compile(r"[^A-Za-z0-9_-]")


class McpError(Exception):
    pass


# ---- config ---------------------------------------------------------------

def validate_server_config(name: str, cfg: dict) -> dict:
    """Checks one server's settings and fills in defaults. Raises ValueError with a readable message."""
    if not _SERVER_NAME_RE.match(name):
        raise ValueError(f"server name {name!r} must be 1-32 characters of letters, digits, '_' or '-'")
    if not isinstance(cfg, dict) or not isinstance(cfg.get("command"), str) or not cfg["command"].strip():
        raise ValueError(f"server {name!r}: 'command' (string) is required")
    args = cfg.get("args", [])
    env = cfg.get("env", {})
    tools = cfg.get("tools")
    timeout = cfg.get("timeout", 120)
    startup_timeout = cfg.get("startup_timeout", 30)
    if not (isinstance(args, list) and all(isinstance(a, str) for a in args)):
        raise ValueError(f"server {name!r}: 'args' must be a list of strings")
    if not (isinstance(env, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())):
        raise ValueError(f"server {name!r}: 'env' must be an object of string values")
    if tools is not None and not (isinstance(tools, list) and all(isinstance(t, str) for t in tools)):
        raise ValueError(f"server {name!r}: 'tools' must be a list of tool names")
    for key, value in (("timeout", timeout), ("startup_timeout", startup_timeout)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ValueError(f"server {name!r}: {key!r} must be a positive number of seconds")
    return {
        "command": cfg["command"].strip(), "args": args, "env": env, "cwd": cfg.get("cwd") or None,
        "enabled": bool(cfg.get("enabled", True)), "tools": tools, "timeout": float(timeout),
        "startup_timeout": float(startup_timeout),
    }


def load_config(path: str) -> dict[str, dict]:
    """Parse and validate the config file; returns {server_name: cleaned_settings}. Missing file -> {}."""
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    servers = raw.get("mcpServers", raw) if isinstance(raw, dict) else None
    if not isinstance(servers, dict):
        raise ValueError("config must be a JSON object, optionally under an 'mcpServers' key")
    return {name: validate_server_config(name, cfg) for name, cfg in servers.items()}


def save_config(path: str, configs: dict[str, dict]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"mcpServers": configs}, f, indent=2)


# ---- one server connection ------------------------------------------------

class McpServer:
    def __init__(self, name: str, command: str, args=(), env=None, cwd=None, timeout: float = 120, startup_timeout: float = 30) -> None:
        self.name, self.command, self.args, self.env, self.cwd = name, command, list(args), dict(env or {}), cwd
        self.call_timeout, self.startup_timeout = timeout, startup_timeout
        self.alive = False
        self.on_exit = None            # async callable(server), set by the manager
        self.on_tools_changed = None   # async callable(server), set by the manager
        self.stderr_tail: deque = deque(maxlen=20)
        self._proc: asyncio.subprocess.Process | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 0
        self._write_lock = asyncio.Lock()
        self._tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        exe = shutil.which(self.command)  # resolves PATHEXT on Windows (npx -> npx.cmd)
        if exe is None:
            raise McpError(f"command not found: {self.command}")
        self._proc = await asyncio.create_subprocess_exec(
            exe, *self.args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env={**os.environ, **self.env}, cwd=self.cwd, limit=_STREAM_LIMIT,
        )
        self.alive = True
        self._tasks = [asyncio.ensure_future(self._read_loop()), asyncio.ensure_future(self._stderr_loop())]
        try:
            info = await self.request("initialize", {
                "protocolVersion": CLIENT_PROTOCOL_VERSION, "capabilities": {},
                "clientInfo": {"name": "soma", "version": "1.0"},
            }, timeout=self.startup_timeout)
            logger.info("mcp[%s]: connected (protocol %s, server %s)", self.name, info.get("protocolVersion"), info.get("serverInfo", {}).get("name"))
            await self.notify("notifications/initialized")
        except BaseException:
            await self.stop()
            raise

    async def _send(self, message: dict) -> None:
        if not self.alive or self._proc is None or self._proc.stdin is None:
            raise McpError(f"mcp server '{self.name}' is not running")
        data = (json.dumps(message, separators=(",", ":")) + "\n").encode()
        async with self._write_lock:
            try:
                self._proc.stdin.write(data)
                await self._proc.stdin.drain()
            except (ConnectionError, RuntimeError) as e:
                raise McpError(f"mcp server '{self.name}' closed its input: {e}") from e

    async def request(self, method: str, params: dict | None = None, timeout: float | None = None) -> dict:
        self._next_id += 1
        req_id = self._next_id
        fut = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        try:
            await self._send({"jsonrpc": "2.0", "id": req_id, "method": method, **({"params": params} if params is not None else {})})
            return await asyncio.wait_for(fut, timeout or self.call_timeout)
        except asyncio.TimeoutError:
            try:
                await self._send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": req_id, "reason": "timeout"}})
            except McpError:
                pass
            raise McpError(f"mcp server '{self.name}' did not answer {method} within {timeout or self.call_timeout:g}s") from None
        finally:
            self._pending.pop(req_id, None)

    async def notify(self, method: str, params: dict | None = None) -> None:
        await self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})})

    async def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        try:
            while True:
                line = await self._proc.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    logger.warning("mcp[%s]: ignoring non-JSON line on stdout: %.100r", self.name, line)
                    continue
                if not isinstance(msg, dict):
                    continue
                if "method" in msg:
                    asyncio.ensure_future(self._handle_incoming(msg))
                elif "id" in msg and msg["id"] in self._pending:
                    fut = self._pending[msg["id"]]
                    if fut.done():
                        continue
                    if "error" in msg:
                        err = msg["error"] or {}
                        fut.set_exception(McpError(f"mcp server '{self.name}' error {err.get('code')}: {err.get('message')}"))
                    else:
                        fut.set_result(msg.get("result") or {})
        except Exception:
            logger.exception("mcp[%s]: reader failed", self.name)
        finally:
            await self._on_closed()

    async def _handle_incoming(self, msg: dict) -> None:
        method, msg_id = msg.get("method"), msg.get("id")
        try:
            if msg_id is None:  # notification
                if method == "notifications/tools/list_changed" and self.on_tools_changed:
                    await self.on_tools_changed(self)
                return
            if method == "ping":
                await self._send({"jsonrpc": "2.0", "id": msg_id, "result": {}})
            else:
                await self._send({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"method not supported by SOMA: {method}"}})
        except Exception:
            logger.exception("mcp[%s]: failed handling server message %s", self.name, method)

    async def _stderr_loop(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        try:
            while True:
                line = await self._proc.stderr.readline()
                if not line:
                    break
                text = line.decode(errors="replace").rstrip()
                self.stderr_tail.append(text)
                logger.debug("mcp[%s] stderr: %s", self.name, text)
        except Exception:
            pass

    async def _on_closed(self) -> None:
        was_alive, self.alive = self.alive, False
        for fut in self._pending.values():
            if not fut.done():
                tail = " | ".join(list(self.stderr_tail)[-3:])
                fut.set_exception(McpError(f"mcp server '{self.name}' exited" + (f" (stderr: {tail})" if tail else "")))
        if was_alive and self.on_exit:
            await self.on_exit(self)

    async def stop(self) -> None:
        proc, self.alive = self._proc, False
        if proc is not None and proc.returncode is None:
            try:
                if proc.stdin:
                    proc.stdin.close()
                await asyncio.wait_for(proc.wait(), 3)
            except Exception:
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), 3)
                except Exception:
                    proc.kill()
        current = asyncio.current_task()
        for t in self._tasks:
            if t is not current and not t.done():
                t.cancel()

    async def list_tools(self) -> list[dict]:
        tools: list[dict] = []
        cursor = None
        for _ in range(1000):  # pagination guard against a server that never stops returning a cursor
            result = await self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(result.get("tools") or [])
            cursor = result.get("nextCursor")
            if not cursor:
                return tools
        raise McpError(f"mcp server '{self.name}' kept returning pages of tools without end")

    async def call_tool(self, name: str, arguments: dict) -> dict:
        return await self.request("tools/call", {"name": name, "arguments": arguments})


# ---- schema / result rendering ------------------------------------------

def _type_str(schema: dict) -> str:
    if not isinstance(schema, dict):
        return "any"
    if "enum" in schema:
        return "enum(" + "|".join(str(v) for v in schema["enum"]) + ")"
    for key in ("anyOf", "oneOf"):
        if key in schema:
            return "|".join(dict.fromkeys(_type_str(s) for s in schema[key]))
    t = schema.get("type")
    if isinstance(t, list):
        return "|".join(t)
    if t == "array":
        return f"array<{_type_str(schema['items'])}>" if "items" in schema else "array"
    return t or "any"


def render_parameters(input_schema: dict | None) -> list[str]:
    """One "name: type (optional) — description" entry per parameter, matching how native tools are listed."""
    props = (input_schema or {}).get("properties") or {}
    required = set((input_schema or {}).get("required") or [])
    entries = []
    for name, spec in props.items():
        entry = f"{name}: {_type_str(spec)}"
        if name not in required:
            entry += f" (optional, default={spec['default']!r})" if isinstance(spec, dict) and "default" in spec else " (optional)"
        if isinstance(spec, dict) and spec.get("description"):
            entry += f" — {spec['description']}"
        entries.append(entry)
    return entries


def result_to_tool_result(result: dict) -> ToolResult:
    parts = []
    for item in result.get("content") or []:
        kind = item.get("type")
        if kind == "text":
            parts.append(item.get("text", ""))
        elif kind in ("image", "audio"):
            parts.append(f"[{kind} omitted: {item.get('mimeType', 'unknown type')}]")
        elif kind == "resource":
            res = item.get("resource") or {}
            parts.append(res.get("text") or f"[resource {res.get('uri', '')}]")
        elif kind == "resource_link":
            parts.append(f"[resource {item.get('uri', '')}]")
        else:
            parts.append(f"[{kind} content omitted]")
    text = "\n".join(parts)
    if not text and result.get("structuredContent") is not None:
        text = json.dumps(result["structuredContent"])
    if result.get("isError"):
        return ToolResult(False, "", text or "the tool reported an error")
    return ToolResult(True, text)


# ---- manager: config -> running servers -> registry entries ----------------

class McpManager:
    """Owns the configured servers: starts them, exposes their tools through the registry, and lets the
    settings be changed while SOMA is running (every change is written back to the config file)."""

    def __init__(self) -> None:
        self.config_path: str | None = None
        self.configs: dict[str, dict] = {}       # every configured server, including disabled ones
        self.servers: dict[str, McpServer] = {}  # the ones currently running
        self.status: dict[str, dict] = {}        # name -> {"state": connected|failed|disabled|stopped, "error": str | None}
        self.offered: dict[str, list[dict]] = {} # name -> every tool the server offers (before the allow-list)
        self._registered: dict[str, list[str]] = {}  # server name -> registry keys it owns
        self._lock = asyncio.Lock()

    def _path(self) -> str:
        return self.config_path or get_settings().mcp_config_path

    # -- startup / shutdown --

    async def start_all(self, config_path: str | None = None) -> None:
        self.config_path = config_path or get_settings().mcp_config_path
        try:
            self.configs = load_config(self.config_path)
        except Exception as e:
            logger.error("mcp: ignoring config %s: %s", self.config_path, e)
            self.configs = {}
            return
        async with self._lock:
            for name in self.configs:
                await self._start(name)

    async def stop_all(self) -> None:
        async with self._lock:
            for name in list(self.servers):
                await self._stop(name)
                self.status[name] = {"state": "stopped", "error": None}

    # -- reading state (what the interface shows) --

    def describe(self) -> list[dict]:
        out = []
        for name in sorted(self.configs):
            cfg, status = self.configs[name], self.status.get(name, {"state": "stopped", "error": None})
            allowed = cfg["tools"]
            out.append({
                "name": name, "command": cfg["command"], "args": cfg["args"], "env_keys": sorted(cfg["env"]), "cwd": cfg["cwd"],
                "enabled": cfg["enabled"], "timeout": cfg["timeout"], "startup_timeout": cfg["startup_timeout"],
                "state": status["state"], "error": status["error"],
                "tools": [{**t, "exposed": allowed is None or t["name"] in allowed} for t in self.offered.get(name, [])],
            })
        return out

    # -- changing things at runtime --

    async def upsert(self, name: str, cfg: dict) -> None:
        clean = validate_server_config(name, cfg)
        async with self._lock:
            old_env = self.configs.get(name, {}).get("env", {})
            clean["env"] = {k: (old_env.get(k, "") if v == "" else v) for k, v in clean["env"].items()}  # a blank value keeps the stored secret
            await self._stop(name)
            self.configs[name] = clean
            self._save()
            await self._start(name)

    async def remove(self, name: str) -> None:
        async with self._lock:
            if name not in self.configs:
                raise KeyError(name)
            await self._stop(name)
            for table in (self.configs, self.status, self.offered):
                table.pop(name, None)
            self._save()

    async def set_enabled(self, name: str, enabled: bool) -> None:
        async with self._lock:
            self.configs[name]["enabled"] = enabled
            self._save()
            await self._stop(name)
            await self._start(name)

    async def set_tools(self, name: str, tools: list[str] | None) -> None:
        async with self._lock:
            self.configs[name]["tools"] = tools
            self._save()
            if name in self.servers:
                await self._refresh(self.servers[name])

    async def restart(self, name: str) -> None:
        async with self._lock:
            await self._stop(name)
            await self._start(name)

    async def test(self, name: str, cfg: dict) -> dict:
        """Starts a server just long enough to list its tools; nothing is saved or registered."""
        clean = validate_server_config(name, cfg)
        server = McpServer(name, clean["command"], clean["args"], clean["env"], clean["cwd"], clean["timeout"], clean["startup_timeout"])
        try:
            await server.start()
            tools = await server.list_tools()
            return {"ok": True, "tools": [{"name": t.get("name", ""), "description": t.get("description") or t.get("title") or ""} for t in tools]}
        except Exception as e:
            tail = " | ".join(list(server.stderr_tail)[-3:])
            return {"ok": False, "error": f"{e}" + (f" (stderr: {tail})" if tail else "")}
        finally:
            await server.stop()

    # -- internals (callers hold the lock) --

    def _save(self) -> None:
        save_config(self._path(), self.configs)

    async def _start(self, name: str) -> None:
        cfg = self.configs[name]
        if not cfg["enabled"]:
            self.status[name] = {"state": "disabled", "error": None}
            self.offered.pop(name, None)
            return
        server = McpServer(name, cfg["command"], cfg["args"], cfg["env"], cfg["cwd"], timeout=cfg["timeout"], startup_timeout=cfg["startup_timeout"])
        server.on_exit, server.on_tools_changed = self._on_exit, self._refresh
        try:
            await server.start()
            self.servers[name] = server
            await self._refresh(server)
            self.status[name] = {"state": "connected", "error": None}
            logger.info("mcp[%s]: %d tool(s) available", name, len(self._registered.get(name, [])))
        except Exception as e:
            tail = " | ".join(list(server.stderr_tail)[-3:])
            message = f"{e}" + (f" (stderr: {tail})" if tail else "")
            logger.error("mcp[%s]: could not start, skipping: %s", name, message)
            self.servers.pop(name, None)
            self.offered.pop(name, None)
            self.status[name] = {"state": "failed", "error": message}

    async def _stop(self, name: str) -> None:
        self._unregister(name)
        server = self.servers.pop(name, None)
        if server is not None:
            await server.stop()

    async def _refresh(self, server: McpServer) -> None:
        tools = await server.list_tools()
        self.offered[server.name] = [{"name": t.get("name", ""), "description": t.get("description") or t.get("title") or ""} for t in tools]
        allow = self.configs.get(server.name, {}).get("tools")
        self._unregister(server.name)
        keys = []
        for tool in tools:
            raw_name = tool.get("name", "")
            if allow is not None and raw_name not in allow:
                continue
            key = f"{server.name}__{_UNSAFE_TOOL_CHARS.sub('_', raw_name)}"
            if key in REGISTRY:
                logger.warning("mcp[%s]: tool %r maps to an already registered name %s, skipping it", server.name, raw_name, key)
                continue
            REGISTRY[key] = ToolSpec(
                key, self._make_caller(server, raw_name), blocking=False,
                description=tool.get("description") or tool.get("title") or "",
                parameters=render_parameters(tool.get("inputSchema")), source="mcp", category=f"mcp:{server.name}",
            )
            keys.append(key)
        self._registered[server.name] = keys

    @staticmethod
    def _make_caller(server: McpServer, tool_name: str):
        async def call(**arguments) -> ToolResult:
            try:
                return result_to_tool_result(await server.call_tool(tool_name, arguments))
            except McpError as e:
                return ToolResult(False, "", str(e))
        return call

    def _unregister(self, server_name: str) -> None:
        for key in self._registered.pop(server_name, []):
            REGISTRY.pop(key, None)

    async def _on_exit(self, server: McpServer) -> None:
        logger.warning("mcp[%s]: server exited; its tools were removed", server.name)
        self._unregister(server.name)
        self.servers.pop(server.name, None)
        self.status[server.name] = {"state": "stopped", "error": "the server process exited"}


mcp_manager = McpManager()
