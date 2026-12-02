"""Deterministic markdown rendering for data structures re-injected into a later prompt (a task's own
tool log fed back to itself, a failure history fed to the Repairer/Retrospector). Model *outputs* stay
JSON-schema-constrained (see llm_client.py) — this is only about what a Python dict/list looks like once
it's on the other side, read back by a model. Plain markdown reads more naturally than a JSON or repr()
dump and costs fewer tokens; nothing here drops information, it only reformats it."""
from app.agents.token_budget import estimate_tokens
from app.tools.paging import STALE_SNAPSHOT


def to_markdown(value, level: int = 0) -> str:
    indent = "  " * level
    if isinstance(value, dict):
        if not value:
            return f"{indent}(none)"
        lines = []
        for k, v in value.items():
            if isinstance(v, (dict, list)) and v:
                lines.append(f"{indent}- {k}:")
                lines.append(to_markdown(v, level + 1))
            else:
                lines.append(f"{indent}- {k}: {v}")
        return "\n".join(lines)
    if isinstance(value, list):
        if not value:
            return f"{indent}(none)"
        lines = []
        for i, item in enumerate(value, 1):
            if isinstance(item, (dict, list)) and item:
                lines.append(f"{indent}{i}.")
                lines.append(to_markdown(item, level + 1))
            else:
                lines.append(f"{indent}{i}. {item}")
        return "\n".join(lines)
    return f"{indent}{value}"


def dedup_browser_snapshots(tool_log: list[dict]) -> list[dict]:
    """Keep only the newest browser snapshot in full; older ones are stubbed so they aren't resent
    every round, as the tool log grows. A failed browser call isn't a snapshot, so it neither
    supersedes the page read before it nor gets stubbed itself; the model's one-line notes on
    chunks it already read are kept, since they're tiny and may hold what it found."""
    def is_snapshot(e):
        return e["tool"].startswith("browser_") and e["success"]

    latest = max((i for i, e in enumerate(tool_log) if is_snapshot(e)), default=-1)
    return [
        {**e, "output": STALE_SNAPSHOT} if is_snapshot(e) and i != latest and not e.get("chunk_note") else e
        for i, e in enumerate(tool_log)
    ]


def _render(entries: list[dict]) -> str:
    blocks = []
    for i, e in enumerate(entries, 1):
        status = "ok" if e["success"] else "FAILED"
        header = f"### {i}. {e['tool']} — {status}"
        arg_lines = [f"- {k}: {v}" for k, v in (e.get("arguments") or {}).items()]
        blocks.append("\n".join([header, *arg_lines, "", str(e["output"])]))
    return "\n\n".join(blocks)


def render_tool_log(tool_log: list[dict], max_tokens: int | None = None) -> str:
    """Markdown rendering of a tool log, shared by the executor's own next round and the Validator's
    prompt so both see the same browser-snapshot-deduped view. With `max_tokens` (the Validator, which
    can't page), the oldest outputs are left out of this view until it fits; the newest always stays."""
    if not tool_log:
        return "(none)"
    entries = dedup_browser_snapshots(tool_log)
    text = _render(entries)
    if max_tokens is None:
        return text
    for i in range(len(entries) - 1):
        if estimate_tokens(text) <= max_tokens:
            break
        if len(str(entries[i]["output"])) > 200:
            entries[i] = {**entries[i], "output": "[output left out of this view to fit the context window]"}
            text = _render(entries)
    return text
