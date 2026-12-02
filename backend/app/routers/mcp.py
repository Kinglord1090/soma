"""See, add, test and remove MCP servers. Anyone can look; only the administrator can change them,
because a server is a program SOMA launches on the host machine."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.models import User
from app.routers.auth import get_current_user
from app.tools.mcp_client import mcp_manager

router = APIRouter(prefix="/api/mcp", tags=["mcp"])


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "only the administrator (the first account created) can change MCP servers")
    return user


class ServerIn(BaseModel):
    name: str
    command: str
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = None
    enabled: bool = True
    tools: list[str] | None = None
    timeout: float = 120
    startup_timeout: float = 30

    def config(self) -> dict:
        return self.model_dump(exclude={"name"})


class ServerPatch(BaseModel):
    enabled: bool | None = None
    tools: list[str] | None = None


def _server(name: str) -> dict:
    found = next((s for s in mcp_manager.describe() if s["name"] == name), None)
    if found is None:
        raise HTTPException(404, "no such MCP server")
    return found


@router.get("")
async def list_servers(user: User = Depends(get_current_user)):
    return {"can_manage": user.is_admin, "servers": mcp_manager.describe()}


@router.post("")
async def add_server(body: ServerIn, _admin: User = Depends(require_admin)):
    try:
        await mcp_manager.upsert(body.name, body.config())
    except ValueError as e:
        raise HTTPException(422, str(e))
    return _server(body.name)


@router.post("/test")
async def test_server(body: ServerIn, _admin: User = Depends(require_admin)):
    try:
        return await mcp_manager.test(body.name, body.config())
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.patch("/{name}")
async def update_server(name: str, body: ServerPatch, _admin: User = Depends(require_admin)):
    _server(name)
    if body.enabled is not None:
        await mcp_manager.set_enabled(name, body.enabled)
    if "tools" in body.model_fields_set:
        await mcp_manager.set_tools(name, body.tools)
    return _server(name)


@router.post("/{name}/restart")
async def restart_server(name: str, _admin: User = Depends(require_admin)):
    _server(name)
    await mcp_manager.restart(name)
    return _server(name)


@router.delete("/{name}")
async def remove_server(name: str, _admin: User = Depends(require_admin)):
    _server(name)
    await mcp_manager.remove(name)
    return {"ok": True}
