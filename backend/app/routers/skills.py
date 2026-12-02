"""Browse, edit, draft and improve skills."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.skill_writer import SkillWriter
from app.config import get_settings
from app.database import get_db
from app.memory.library import MdLibrary
from app.models import SkillRecord, User
from app.routers.auth import get_current_user
from app.schemas import SkillDraftIn, SkillOut

router = APIRouter(prefix="/api/skills", tags=["skills"])
settings = get_settings()


@router.get("", response_model=list[SkillOut])
async def list_skills(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SkillRecord).order_by(SkillRecord.updated_at.desc()))
    return [SkillOut(id=s.id, name=s.name, tags=s.tags, source=s.source, approved=s.approved) for s in result.scalars().all()]


@router.get("/{skill_id}/content")
async def get_skill_content(skill_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    skill = await db.get(SkillRecord, skill_id)
    if not skill:
        raise HTTPException(404, "skill not found")
    doc = MdLibrary(settings.skills_dir).load(skill.file_path)
    return {"title": doc.title, "tags": doc.tags, "body": doc.body}


@router.put("/{skill_id}")
async def edit_skill(skill_id: str, body: dict, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    skill = await db.get(SkillRecord, skill_id)
    if not skill:
        raise HTTPException(404, "skill not found")
    lib = MdLibrary(settings.skills_dir)
    lib.save(skill.file_path, body.get("title", skill.name), body.get("tags", skill.tags), body.get("body", ""))
    skill.name, skill.tags = body.get("title", skill.name), body.get("tags", skill.tags)
    await db.commit()
    return {"ok": True}


@router.post("/{skill_id}/improve")
async def improve_skill(skill_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    skill = await db.get(SkillRecord, skill_id)
    if not skill:
        raise HTTPException(404, "skill not found")
    doc = MdLibrary(settings.skills_dir).load(skill.file_path)
    writer = SkillWriter(settings.skills_dir)
    improved = await writer.improve(doc.title, doc.tags, doc.body)
    return improved


@router.delete("/{skill_id}")
async def delete_skill(skill_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    skill = await db.get(SkillRecord, skill_id)
    if not skill:
        raise HTTPException(404, "skill not found")
    MdLibrary(settings.skills_dir).delete(skill.file_path)
    await db.delete(skill)
    await db.commit()
    return {"ok": True}


@router.post("/draft", response_model=SkillOut)
async def draft_skill(body: SkillDraftIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    writer = SkillWriter(settings.skills_dir)
    filename = await writer.draft_from_prompt(db, body.prompt)
    result = await db.execute(select(SkillRecord).where(SkillRecord.file_path == filename))
    skill = result.scalars().first()
    return SkillOut(id=skill.id, name=skill.name, tags=skill.tags, source=skill.source, approved=skill.approved)


@router.post("/{skill_id}/approve")
async def approve_skill(skill_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    skill = await db.get(SkillRecord, skill_id)
    if not skill:
        raise HTTPException(404, "skill not found")
    skill.approved = True
    await db.commit()
    return {"ok": True}
