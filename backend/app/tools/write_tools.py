"""File tools that change the workspace."""
import os
import shutil
import zipfile

from app.tools.base import ToolResult, WorkspacePathError, resolve_in_workspace

MAX_EXTRACTED_BYTES = 500 * 1024 * 1024


def make_dir(workspace_root: str, path: str) -> ToolResult:
    try:
        target = resolve_in_workspace(workspace_root, path)
        os.makedirs(target, exist_ok=True)
        return ToolResult(True, f"created {path}")
    except Exception as e:
        return ToolResult(False, "", str(e))


def write_file(workspace_root: str, path: str, content: str, mode: str = "overwrite") -> ToolResult:
    if mode not in ("overwrite", "append"):
        return ToolResult(False, "", f"unknown mode: {mode}")
    try:
        target = resolve_in_workspace(workspace_root, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "a" if mode == "append" else "w", encoding="utf-8") as f:
            f.write(content)
        return ToolResult(True, f"wrote {len(content)} bytes to {path}")
    except Exception as e:
        return ToolResult(False, "", str(e))


def move_file(workspace_root: str, source_path: str, dest_path: str) -> ToolResult:
    try:
        src = resolve_in_workspace(workspace_root, source_path)
        dst = resolve_in_workspace(workspace_root, dest_path)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)
        return ToolResult(True, f"moved {source_path} -> {dest_path}")
    except Exception as e:
        return ToolResult(False, "", str(e))


def copy_file(workspace_root: str, source_path: str, dest_path: str) -> ToolResult:
    try:
        src = resolve_in_workspace(workspace_root, source_path)
        dst = resolve_in_workspace(workspace_root, dest_path)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        return ToolResult(True, f"copied {source_path} -> {dest_path}")
    except Exception as e:
        return ToolResult(False, "", str(e))


def delete_file(workspace_root: str, path: str) -> ToolResult:
    try:
        target = resolve_in_workspace(workspace_root, path)
        if os.path.isdir(target):
            return ToolResult(False, "", "delete_file cannot delete directories")
        os.remove(target)
        return ToolResult(True, f"deleted {path}")
    except FileNotFoundError:
        return ToolResult(False, "", f"file not found: {path}")
    except Exception as e:
        return ToolResult(False, "", str(e))


def create_archive(workspace_root: str, paths: list[str], output_path: str) -> ToolResult:
    try:
        out = resolve_in_workspace(workspace_root, output_path)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in paths:
                full = resolve_in_workspace(workspace_root, p)
                if os.path.isdir(full):
                    for dirpath, _dirs, filenames in os.walk(full):
                        for fn in filenames:
                            fp = os.path.join(dirpath, fn)
                            zf.write(fp, os.path.relpath(fp, resolve_in_workspace(workspace_root, ".")))
                else:
                    zf.write(full, os.path.relpath(full, resolve_in_workspace(workspace_root, ".")))
        return ToolResult(True, f"created archive {output_path}")
    except Exception as e:
        return ToolResult(False, "", str(e))


def extract_archive(workspace_root: str, archive_path: str, dest_path: str) -> ToolResult:
    try:
        archive = resolve_in_workspace(workspace_root, archive_path)
        dest = resolve_in_workspace(workspace_root, dest_path)
        os.makedirs(dest, exist_ok=True)
        total_size = 0
        with zipfile.ZipFile(archive, "r") as zf:
            for info in zf.infolist():
                total_size += info.file_size
                if total_size > MAX_EXTRACTED_BYTES:
                    return ToolResult(False, "", "archive exceeds maximum decompressed size (zip-bomb protection)")
                try:
                    resolve_in_workspace(dest, info.filename)
                except WorkspacePathError:
                    return ToolResult(False, "", f"archive entry escapes destination: {info.filename}")
            zf.extractall(dest)
        return ToolResult(True, f"extracted {archive_path} -> {dest_path}")
    except zipfile.BadZipFile:
        return ToolResult(False, "", "not a valid zip archive")
    except Exception as e:
        return ToolResult(False, "", str(e))
