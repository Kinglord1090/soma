"""Loads a user's whitelist patterns."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WhitelistEntry


async def load_whitelist_patterns(db: AsyncSession, user_id: str) -> list[str]:
    result = await db.execute(select(WhitelistEntry).where(WhitelistEntry.user_id == user_id))
    return [e.pattern for e in result.scalars().all()]
