"""Create, edit and delete the user's standing memories."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.memory.library import MdLibrary
from app.models import Memory, User
from app.routers.auth import get_current_user
from app.schemas import MemoryIn, MemoryOut

router = APIRouter(prefix="/api/memories", tags=["memories"])
settings = get_settings()

RECOMMENDED_MAX_TOTAL_CHARS = 2000


@router.get("", response_model=list[MemoryOut])
async def list_memories(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Memory).where(Memory.user_id == user.id).order_by(Memory.updated_at.desc()))
    return [MemoryOut(id=m.id, title=m.title, char_count=m.char_count) for m in result.scalars().all()]


@router.post("", response_model=MemoryOut)
async def create_memory(body: MemoryIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    lib = MdLibrary(settings.memories_dir)
    # Not derived from the title: equal titles would share one file, and a "/" would break the path.
    filename = f"{user.id}-{uuid.uuid4().hex[:12]}.md"
    lib.save(filename, body.title, [], body.body)
    mem = Memory(user_id=user.id, title=body.title, file_path=filename, char_count=len(body.body))
    db.add(mem)
    await db.commit()
    return MemoryOut(id=mem.id, title=mem.title, char_count=mem.char_count)


@router.put("/{memory_id}", response_model=MemoryOut)
async def update_memory(memory_id: str, body: MemoryIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    mem = await db.get(Memory, memory_id)
    if not mem or mem.user_id != user.id:
        raise HTTPException(404, "memory not found")
    lib = MdLibrary(settings.memories_dir)
    lib.save(mem.file_path, body.title, [], body.body)
    mem.title, mem.char_count = body.title, len(body.body)
    await db.commit()
    return MemoryOut(id=mem.id, title=mem.title, char_count=mem.char_count)


@router.delete("/{memory_id}")
async def delete_memory(memory_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    mem = await db.get(Memory, memory_id)
    if not mem or mem.user_id != user.id:
        raise HTTPException(404, "memory not found")
    MdLibrary(settings.memories_dir).delete(mem.file_path)
    await db.delete(mem)
    await db.commit()
    return {"ok": True}


@router.get("/usage-hint")
async def usage_hint(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Memory).where(Memory.user_id == user.id))
    total = sum(m.char_count for m in result.scalars().all())
    return {"total_chars": total, "recommended_max": RECOMMENDED_MAX_TOTAL_CHARS, "over_limit": total > RECOMMENDED_MAX_TOTAL_CHARS}


@router.get("/{memory_id}")
async def get_memory(memory_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    mem = await db.get(Memory, memory_id)
    if not mem or mem.user_id != user.id:
        raise HTTPException(404, "memory not found")
    return {"title": mem.title, "body": MdLibrary(settings.memories_dir).load(mem.file_path).body}
