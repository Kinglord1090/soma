"""Read-only list of the tools SOMA can call."""
from fastapi import APIRouter, Depends

from app.models import User
from app.routers.auth import get_current_user
from app.tools.registry import REGISTRY, tool_schemas_for_llm

router = APIRouter(prefix="/api/tools", tags=["tools"])

_CATEGORY = {
    "list_dir": "files", "read_file": "files", "search_text": "files", "find_files": "files",
    "count": "files", "file_info": "files", "diff_files": "files", "get_current_time": "files",
    "make_dir": "files", "write_file": "files", "move_file": "files", "copy_file": "files",
    "delete_file": "files", "create_archive": "files", "extract_archive": "files",
    "browser_open": "browser", "browser_read": "browser", "browser_act": "browser", "browser_close": "browser",
    "propose_whitelist_change": "network policy",
    "get_task_info": "system", "list_runs": "system", "read_more": "system",
}


@router.get("")
async def list_tools(user: User = Depends(get_current_user)):
    schemas = tool_schemas_for_llm()
    out = []
    for s in schemas:
        spec = REGISTRY[s["name"]]
        out.append({
            "name": s["name"],
            "description": s["description"],
            "parameters": s["parameters"],
            "network": spec.network,
            "category": spec.category or _CATEGORY.get(s["name"], "other"),
        })
    return out
