"""Database engine and sessions. There are no migrations: the schema is rebuilt with `python -m app.reset_db`."""
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

settings = get_settings()
engine = create_async_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


class Base(DeclarativeBase):
    pass


def schema_problems(sync_conn) -> list[str]:
    """Columns the models expect that the existing database doesn't have (table-level gaps are fixed by create_all)."""
    inspector = inspect(sync_conn)
    problems = []
    for table in Base.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue
        existing = {c["name"] for c in inspector.get_columns(table.name)}
        problems += [f"{table.name}.{c.name}" for c in table.columns if c.name not in existing]
    return problems


async def init_db(eng=None) -> None:
    """Create any missing tables. SOMA has no migrations: the schema in app/models.py is always the final
    one, and a database built from an older version is recreated (`python -m app.reset_db`), not patched."""
    eng = eng or engine
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        problems = await conn.run_sync(schema_problems)
    if problems:
        raise RuntimeError(
            f"the database schema is out of date (missing: {', '.join(problems)}). SOMA has no migrations — "
            "recreate the database from the current models with `python -m app.reset_db` (this deletes all its data)."
        )


async def get_db():
    async with SessionLocal() as session:
        yield session
