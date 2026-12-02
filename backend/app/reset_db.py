"""Recreate the database from the current models. SOMA has no migrations.

    python -m app.reset_db          # asks for confirmation
    python -m app.reset_db --yes    # no prompt (scripts, testing)

Drops the whole schema (tables, stale tables from older versions, enum types, data) and rebuilds
it, so the result is always exactly the final schema in app/models.py. Files under data/ (skills,
retrospects, memories, workspaces) are not touched.
"""
import argparse
import asyncio
import sys

from sqlalchemy import text
from sqlalchemy.engine import make_url

import app.models  # noqa: F401  (registers every table on Base.metadata)
from app.database import engine as default_engine
from app.database import init_db, settings


async def reset(eng=None, schema: str = "public") -> None:
    eng = eng or default_engine
    async with eng.begin() as conn:
        await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    await init_db(eng)


def main() -> int:
    parser = argparse.ArgumentParser(description="Drop and recreate SOMA's database schema from the current models.")
    parser.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    args = parser.parse_args()

    target = make_url(settings.database_url)
    where = f"{target.host}:{target.port}/{target.database} (user {target.username})"
    if not args.yes:
        print(f"This DELETES ALL DATA in {where} and rebuilds it from the current models.")
        if input("Type 'reset' to continue: ").strip() != "reset":
            print("aborted")
            return 1
    asyncio.run(reset())
    print(f"recreated {where}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
