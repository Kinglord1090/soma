"""File tools that only read."""
import fnmatch
import os
import re
from datetime import datetime, timezone

from app.tools.base import ToolResult, resolve_in_workspace


def list_dir(workspace_root: str, path: str = ".") -> ToolResult:
    try:
        target = resolve_in_workspace(workspace_root, path)
        if not os.path.isdir(target):
            return ToolResult(False, "", f"not a directory: {path}")
        entries = sorted(os.listdir(target))
        lines = []
        for e in entries:
            full = os.path.join(target, e)
            lines.append(f"{'d' if os.path.isdir(full) else 'f'}  {e}")
        return ToolResult(True, "\n".join(lines) or "(empty)")
    except Exception as e:
        return ToolResult(False, "", str(e))


def read_file(workspace_root: str, path: str, start_line: int | None = None, end_line: int | None = None) -> ToolResult:
    try:
        target = resolve_in_workspace(workspace_root, path)
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        if start_line is not None or end_line is not None:
            s = (start_line or 1) - 1
            e = end_line if end_line is not None else len(lines)
            lines = lines[max(s, 0):e]
        return ToolResult(True, "".join(lines))
    except FileNotFoundError:
        return ToolResult(False, "", f"file not found: {path}")
    except Exception as e:
        return ToolResult(False, "", str(e))


def search_text(workspace_root: str, pattern: str, path: str = ".", recursive: bool = True, case_insensitive: bool = False) -> ToolResult:
    try:
        target = resolve_in_workspace(workspace_root, path)
        flags = re.IGNORECASE if case_insensitive else 0
        regex = re.compile(pattern, flags)
        matches = []
        walker = os.walk(target) if recursive and os.path.isdir(target) else [(os.path.dirname(target), [], [os.path.basename(target)])]
        for dirpath, _dirs, filenames in walker:
            for fn in filenames:
                fp = os.path.join(dirpath, fn)
                try:
                    with open(fp, "r", encoding="utf-8", errors="replace") as f:
                        for i, line in enumerate(f, 1):
                            if regex.search(line):
                                rel = os.path.relpath(fp, resolve_in_workspace(workspace_root, "."))
                                matches.append(f"{rel}:{i}: {line.rstrip()}")
                except (UnicodeDecodeError, IsADirectoryError):
                    continue
        return ToolResult(True, "\n".join(matches) or "(no matches)")
    except Exception as e:
        return ToolResult(False, "", str(e))


def find_files(workspace_root: str, path: str = ".", name_glob: str = "*") -> ToolResult:
    try:
        target = resolve_in_workspace(workspace_root, path)
        matches = []
        for dirpath, _dirs, filenames in os.walk(target):
            for fn in filenames:
                if fnmatch.fnmatch(fn, name_glob):
                    rel = os.path.relpath(os.path.join(dirpath, fn), resolve_in_workspace(workspace_root, "."))
                    matches.append(rel)
        return ToolResult(True, "\n".join(sorted(matches)) or "(no matches)")
    except Exception as e:
        return ToolResult(False, "", str(e))


def count(workspace_root: str, path: str, mode: str = "lines") -> ToolResult:
    try:
        target = resolve_in_workspace(workspace_root, path)
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        if mode == "lines":
            n = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
        elif mode == "words":
            n = len(content.split())
        elif mode == "chars":
            n = len(content)
        else:
            return ToolResult(False, "", f"unknown mode: {mode}")
        return ToolResult(True, str(n))
    except Exception as e:
        return ToolResult(False, "", str(e))


def file_info(workspace_root: str, path: str) -> ToolResult:
    try:
        target = resolve_in_workspace(workspace_root, path)
        st = os.stat(target)
        modified = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
        return ToolResult(True, f"size_bytes={st.st_size} modified={modified} is_dir={os.path.isdir(target)}")
    except Exception as e:
        return ToolResult(False, "", str(e))


def diff_files(workspace_root: str, path_a: str, path_b: str) -> ToolResult:
    import difflib
    try:
        a = resolve_in_workspace(workspace_root, path_a)
        b = resolve_in_workspace(workspace_root, path_b)
        with open(a, "r", encoding="utf-8", errors="replace") as fa, open(b, "r", encoding="utf-8", errors="replace") as fb:
            diff = list(difflib.unified_diff(fa.readlines(), fb.readlines(), fromfile=path_a, tofile=path_b))
        return ToolResult(True, "".join(diff) or "(no differences)")
    except Exception as e:
        return ToolResult(False, "", str(e))


def get_current_time() -> ToolResult:
    return ToolResult(True, datetime.now(timezone.utc).isoformat())
