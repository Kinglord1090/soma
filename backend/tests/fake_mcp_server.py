"""A tiny stdio MCP server used only by tests. Speaks newline-delimited JSON-RPC 2.0.

FAKE_MCP_MODE=silent  -> never answers `initialize` (startup-timeout test)
"""
import json
import os
import sys
import time

TOOLS_PAGE_1 = [
    {"name": "echo", "description": "Echo text back.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string", "description": "what to echo"}}, "required": ["text"]}},
]
TOOLS_PAGE_2 = [
    {"name": "add", "description": "Add two integers.",
     "inputSchema": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}, "mode": {"type": "string", "enum": ["fast", "exact"], "default": "exact"}}, "required": ["a", "b"]}},
    {"name": "boom", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "slow", "inputSchema": {"type": "object", "properties": {"seconds": {"type": "number"}}, "required": ["seconds"]}},
    {"name": "big", "inputSchema": {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}},
    {"name": "img", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "die", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "ask_ping", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "add_tool", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "weird name!", "inputSchema": {"type": "object", "properties": {}}},
]
EXTRA_TOOLS: list = []


def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def text(t, is_error=False):
    return {"content": [{"type": "text", "text": t}], **({"isError": True} if is_error else {})}


def call(name, args):
    if name == "echo":
        return text(args["text"])
    if name == "add":
        return text(str(args["a"] + args["b"]))
    if name == "boom":
        return text("kaboom", is_error=True)
    if name == "slow":
        time.sleep(args["seconds"])
        return text("finally")
    if name == "big":
        return text("x" * args["n"])
    if name == "img":
        return {"content": [{"type": "image", "data": "AAAA", "mimeType": "image/png"}, {"type": "text", "text": "caption"}]}
    if name == "die":
        sys.exit(3)
    if name == "ask_ping":
        send({"jsonrpc": "2.0", "id": 9001, "method": "ping"})
        reply = json.loads(sys.stdin.readline())
        return text(f"client answered ping with {json.dumps(reply.get('result'))}")
    if name == "add_tool":
        EXTRA_TOOLS.append({"name": "extra", "description": "added later", "inputSchema": {"type": "object", "properties": {}}})
        send({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
        return text("added")
    if name == "weird name!":
        return text("weird ok")
    if name == "extra":
        return text("extra ok")
    return {"content": [{"type": "text", "text": f"unknown tool {name}"}], "isError": True}


sys.stderr.write("noisy startup log line\n" * 20000)  # ~460KB on stderr: the client must drain it or this server would block
sys.stderr.flush()

for line in sys.stdin:
    msg = json.loads(line)
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        if os.environ.get("FAKE_MCP_MODE") == "silent":
            continue
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {"listChanged": True}},
            "serverInfo": {"name": "fake", "version": "0"}}})
    elif method == "tools/list":
        cursor = (msg.get("params") or {}).get("cursor")
        if not cursor:
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS_PAGE_1, "nextCursor": "page2"}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS_PAGE_2 + EXTRA_TOOLS}})
    elif method == "tools/call":
        p = msg["params"]
        send({"jsonrpc": "2.0", "id": mid, "result": call(p["name"], p.get("arguments") or {})})
    elif mid is not None:
        send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "nope"}})
