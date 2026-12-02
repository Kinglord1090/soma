"""SkillWriter: saves reusable procedures from successful tasks and runs as markdown skills."""
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm_client import LLMClient
from app.memory.library import MdLibrary
from app.models import SkillRecord
from app.tools.registry import REGISTRY

RUN_CAPTURE_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "is_refinement_of": {"type": ["string", "null"]},
        "body": {"type": "string"},
    },
    "required": ["title", "tags", "is_refinement_of", "body"],
}

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "body": {"type": "string"},
    },
    "required": ["title", "tags", "body"],
}


def _slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"{slug}-{ts}.md"


class SkillWriter:
    def __init__(self, skills_dir: str, llm_config=None) -> None:
        self.llm = LLMClient(llm_config)
        self.lib = MdLibrary(skills_dir)

    def _prompt_common(self) -> str:
        return f"Only ever reference these tools, by exact name — never invent one: {', '.join(REGISTRY.keys())}"

    async def _upsert(self, db: AsyncSession, parsed: dict, existing_doc) -> str:
        if parsed["is_refinement_of"] and existing_doc and parsed["is_refinement_of"] == existing_doc.title:
            self.lib.save(existing_doc.path, parsed["title"], parsed["tags"], parsed["body"], created_at=existing_doc.created_at)
            result_db = await db.execute(select(SkillRecord).where(SkillRecord.file_path == existing_doc.path))
            record = result_db.scalars().first()
            if record:
                record.name, record.tags = parsed["title"], parsed["tags"]
                await db.commit()
            return existing_doc.path

        filename = _slugify(parsed["title"])
        self.lib.save(filename, parsed["title"], parsed["tags"], parsed["body"])
        db.add(SkillRecord(name=parsed["title"], file_path=filename, tags=parsed["tags"], source="agent", approved=True))
        await db.commit()
        return filename

    async def capture_from_run(self, db: AsyncSession, run_prompt: str, final_answer: str) -> str:
        existing = self.lib.search(run_prompt, top_k=1)
        existing_doc = existing[0] if existing else None
        system = (
            "You are SOMA's end-of-run skill-capture step, called once after every "
            "successful run. Generalize what this run actually did into a reusable procedure — "
            "which tools, in what order, checking what — even if the specific request "
            "looks one-off; the underlying approach is still usually worth keeping. If an "
            "existing skill already covers the same underlying procedure, set "
            "is_refinement_of to its EXACT existing title and return the refined body "
            "(or the same body if nothing actually improved) — this UPDATES that skill, it "
            "does not create a new one. Only leave is_refinement_of null when this is "
            "genuinely a new, distinct procedure nothing else covers.\n\n"
            + self._prompt_common()
        )
        prompt = (
            f"User's request: {run_prompt}\nFinal answer / outcome: {final_answer}\n"
            f"Existing closest skill title (if any): {existing_doc.title if existing_doc else None}\n"
            f"Existing closest skill body (if any): {existing_doc.body if existing_doc else None}"
        )
        parsed, _usage = await self.llm.complete_json(system, prompt, RUN_CAPTURE_SCHEMA)
        return await self._upsert(db, parsed, existing_doc)

    async def draft_from_prompt(self, db: AsyncSession, user_prompt: str) -> str:
        system = (
            "You are SOMA's skill-writer agent. The user is describing a procedure they want "
            "turned into a reusable skill — steps to follow and/or tools to use. Write it as a "
            "clear, reusable skill document. " + self._prompt_common()
        )
        parsed, _usage = await self.llm.complete_json(system, user_prompt, DRAFT_SCHEMA)
        filename = _slugify(parsed["title"])
        self.lib.save(filename, parsed["title"], parsed["tags"], parsed["body"])
        db.add(SkillRecord(name=parsed["title"], file_path=filename, tags=parsed["tags"], source="skill_writer_draft", approved=False))
        await db.commit()
        return filename

    async def improve(self, title: str, tags: list[str], body: str) -> dict:
        system = (
            "You are SOMA's skill-improvement step, triggered manually by the user for one "
            "specific existing skill. Improve its CONTENT — clearer steps, better edge-case "
            "coverage, more precisely reusable wording — without changing what the skill "
            "fundamentally does or the tools it uses. Keep the title unless it's genuinely "
            "unclear; keep the same scope, don't expand it into a different procedure.\n\n"
            + self._prompt_common()
        )
        prompt = f"Title: {title}\nTags: {tags}\nBody:\n{body}"
        parsed, _usage = await self.llm.complete_json(system, prompt, DRAFT_SCHEMA)
        return parsed
