"""The tool registry: what the Planner and Executor can call, and how tools are described to the model."""
import inspect
from dataclasses import dataclass
from typing import Callable

from app.tools import read_tools, write_tools, system_tools
from app.tools.browser import browser_act, browser_close, browser_open, browser_read
from app.tools.paging import read_more
from app.tools.whitelist import propose_whitelist_change


@dataclass
class ToolSpec:
    name: str
    fn: Callable
    blocking: bool
    description: str
    network: bool = False
    parameters: list[str] | None = None   # pre-rendered "name: type" entries; introspected from fn's signature if None
    uses_whitelist: bool = False          # the executor injects the user's live browser whitelist as `whitelist=`
    source: str = "native"                # "native" or "mcp"
    category: str | None = None


REGISTRY: dict[str, ToolSpec] = {
    "list_dir": ToolSpec("list_dir", read_tools.list_dir, blocking=True, description="List files and subdirectories at a path."),
    "read_file": ToolSpec("read_file", read_tools.read_file, blocking=True, description="Read a file's contents, optionally just the head or tail."),
    "search_text": ToolSpec("search_text", read_tools.search_text, blocking=True, description="Search for a text pattern across files (grep-like)."),
    "find_files": ToolSpec("find_files", read_tools.find_files, blocking=True, description="Find files by name or glob pattern."),
    "count": ToolSpec("count", read_tools.count, blocking=True, description="Count lines, words, or bytes in a file."),
    "file_info": ToolSpec("file_info", read_tools.file_info, blocking=True, description="Get metadata about a file — size, modified time, type."),
    "diff_files": ToolSpec("diff_files", read_tools.diff_files, blocking=True, description="Show the line-level difference between two files."),
    "get_current_time": ToolSpec("get_current_time", read_tools.get_current_time, blocking=False, description="Get the current date and time."),

    "make_dir": ToolSpec("make_dir", write_tools.make_dir, blocking=True, description="Create a directory (including parent directories)."),
    "write_file": ToolSpec("write_file", write_tools.write_file, blocking=True, description="Write or append content to a file, creating it if needed."),
    "move_file": ToolSpec("move_file", write_tools.move_file, blocking=True, description="Move or rename a file."),
    "copy_file": ToolSpec("copy_file", write_tools.copy_file, blocking=True, description="Copy a file to a new path."),
    "delete_file": ToolSpec("delete_file", write_tools.delete_file, blocking=True, description="Delete a single file — never a directory, never a wildcard."),
    "create_archive": ToolSpec("create_archive", write_tools.create_archive, blocking=True, description="Create a zip archive from one or more files/directories."),
    "extract_archive": ToolSpec("extract_archive", write_tools.extract_archive, blocking=True, description="Extract a zip archive (protected against zip-slip and zip-bomb)."),

    "browser_open": ToolSpec("browser_open", browser_open, blocking=False, network=True, uses_whitelist=True, description="Open a URL in this chat's browser session (the site must be whitelisted first). Returns a diff instead of the full page if you're re-opening the same URL you're already on."),
    "browser_read": ToolSpec("browser_read", browser_read, blocking=False, network=True, uses_whitelist=True, description="Read the current page's visible text and numbered interactive elements. Diffed against the last read/act by default (set full=true for a complete re-read). Element indices work regardless of which chunk of a large read you saw them in."),
    "browser_act": ToolSpec("browser_act", browser_act, blocking=False, network=True, uses_whitelist=True, description="Act on an element: element_index is a [N] from the latest browser_open/browser_read element list (preferred), or target is a CSS selector. Actions: click, double_click, right_click, hover, type, press_key (single key or a Control/Shift/Alt combo), check, uncheck, select, scroll, scroll_into_view, drag_to. Covers full mouse and keyboard access, not just clicking and typing."),
    "browser_close": ToolSpec("browser_close", browser_close, blocking=False, network=True, description="Close this chat's browser session."),
    "propose_whitelist_change": ToolSpec("propose_whitelist_change", propose_whitelist_change, blocking=False, description="Propose adding, removing, or modifying a whitelisted browser site — pauses for the user's approval."),

    "read_more": ToolSpec("read_more", read_more, blocking=False, description="Any tool output too large for one message (a big page, file or search result) comes back one chunk at a time, marked [output ref=R, chunk K/N]. If the chunk you have is enough, don't call this. Otherwise call it with that ref and the chunk you want next, plus `note` (one line: what the chunk you're leaving holds, or why it isn't enough) and `confidence` (0.0-1.0: how well it answers the task). The chunk you leave is replaced by your note; you can reopen any chunk later."),
    "get_task_info": ToolSpec("get_task_info", system_tools.get_task_info, blocking=False, description="Full stored detail by ID: for a run_id, its complete final answer and every task's result; for a task_id, that task's result and history. Run ids come from list_runs."),
    "list_runs": ToolSpec("list_runs", system_tools.list_runs, blocking=False, description="List every run in this chat, including ones running right now in parallel, with status, task progress and a short answer PREVIEW. For a run's full answer and task results, call get_task_info with its run_id."),
}

_INJECTED_PARAMS = {"workspace_root", "db", "whitelist", "chat_id", "user_id", "run_id", "session_id"}


def _type_name(annotation) -> str:
    if annotation is inspect.Parameter.empty:
        return "any"
    return str(annotation).replace("<class '", "").replace("'>", "").replace("NoneType", "null")


def tool_schemas_for_llm() -> list[dict]:
    schemas = []
    for name, spec in REGISTRY.items():
        if spec.parameters is not None:
            schemas.append({"name": name, "description": spec.description, "parameters": spec.parameters})
            continue
        sig = inspect.signature(spec.fn)
        params = []
        for pname, p in sig.parameters.items():
            if pname in _INJECTED_PARAMS:
                continue
            type_str = _type_name(p.annotation)
            optional = p.default is not inspect.Parameter.empty
            entry = f"{pname}: {type_str}"
            if optional:
                entry += f" (optional, default={p.default!r})"
            params.append(entry)
        schemas.append({"name": name, "description": spec.description, "parameters": params})
    return schemas


def tools_listing_for_prompt() -> str:
    lines = []
    for s in tool_schemas_for_llm():
        params_str = ", ".join(s["parameters"]) if s["parameters"] else "no parameters"
        desc = f" — {s['description']}" if s["description"] else ""
        lines.append(f"- {s['name']}({params_str}){desc}")
    return "\n".join(lines)
