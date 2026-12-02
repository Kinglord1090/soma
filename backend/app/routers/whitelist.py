"""Create, edit and delete whitelist entries."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User, WhitelistEntry
from app.routers.auth import get_current_user

router = APIRouter(prefix="/api/whitelist", tags=["whitelist"])


class WhitelistIn(BaseModel):
    pattern: str
    note: str | None = None
    name: str | None = None


def _out(e: WhitelistEntry) -> dict:
    return {"id": e.id, "name": e.name, "pattern": e.pattern, "note": e.note, "added_by": e.added_by}


@router.get("")
async def list_whitelist(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == user.id))
    return [_out(e) for e in result.scalars().all()]


@router.post("")
async def add_whitelist(body: WhitelistIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not body.pattern.strip():
        raise HTTPException(422, "pattern cannot be empty")
    from app.tools.browser import dedup_key

    result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == user.id))
    existing = next((e for e in result.scalars().all() if dedup_key(e.pattern) == dedup_key(body.pattern)), None)
    if existing:
        return _out(existing)
    entry = WhitelistEntry(user_id=user.id, name=body.name, pattern=body.pattern, note=body.note, added_by="user")
    db.add(entry)
    await db.commit()
    return _out(entry)


@router.patch("/{entry_id}")
async def update_whitelist(entry_id: str, body: WhitelistIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if not body.pattern.strip():
        raise HTTPException(422, "pattern cannot be empty")
    entry = await db.get(WhitelistEntry, entry_id)
    if not entry or entry.user_id != user.id:
        raise HTTPException(404, "entry not found")
    from app.tools.browser import dedup_key

    result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == user.id, WhitelistEntry.id != entry_id))
    collision = next((e for e in result.scalars().all() if dedup_key(e.pattern) == dedup_key(body.pattern)), None)
    if collision:
        raise HTTPException(409, f"another entry already covers this pattern: {collision.name or collision.pattern}")
    entry.pattern, entry.note, entry.name = body.pattern, body.note, body.name
    await db.commit()
    return _out(entry)


@router.delete("/{entry_id}")
async def remove_whitelist(entry_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    entry = await db.get(WhitelistEntry, entry_id)
    if not entry or entry.user_id != user.id:
        raise HTTPException(404, "entry not found")
    await db.delete(entry)
    await db.commit()
    return {"ok": True}
