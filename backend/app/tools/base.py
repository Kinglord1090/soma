"""ToolResult, and the path check that keeps file tools inside the user's workspace."""
import os
from dataclasses import dataclass


class WorkspacePathError(ValueError):
    pass


@dataclass
class ToolResult:
    success: bool
    output: str
    error: str | None = None


def resolve_in_workspace(workspace_root: str, relative_path: str) -> str:
    root = os.path.realpath(workspace_root)
    candidate = os.path.realpath(os.path.join(root, relative_path.lstrip("/")))
    if candidate != root and not candidate.startswith(root + os.sep):
        raise WorkspacePathError(f"path '{relative_path}' escapes the workspace root")
    return candidate
