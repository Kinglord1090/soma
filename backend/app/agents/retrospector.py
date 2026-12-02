"""Retrospector: writes a reusable lesson when a task finally fails."""
import os
import re
from datetime import datetime, timezone

from app.agents.llm_client import LLMClient
from app.agents.prompt_format import to_markdown
from app.memory.library import MdLibrary

RETROSPECTOR_SCHEMA = {
    "type": "object",
    "properties": {
        "lesson": {"type": "string"},
        "title": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "success_score": {"type": "number"},
    },
    "required": ["lesson", "title", "tags", "success_score"],
}


def _slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"{slug}-{ts}.md"


def _next_file_number(lib: MdLibrary) -> int:
    max_n = 0
    for fn in lib.list_files():
        try:
            n = int(lib.load(fn).extra.get("file_number", 0))
            max_n = max(max_n, n)
        except (ValueError, TypeError):
            continue
    return max_n + 1


class Retrospector:

    def __init__(self, retrospects_dir: str, llm_config=None) -> None:
        self.llm = LLMClient(llm_config)
        self.lib = MdLibrary(retrospects_dir)
        with open(os.path.join(os.path.dirname(__file__), "prompts", "retrospector.md"), encoding="utf-8") as f:
            self.system_prompt = f.read()

    async def write_retrospect(self, run_prompt: str, failures: list[dict]) -> str:
        """One lesson for a whole run that ended with failed tasks."""
        prompt = f"User's request: {run_prompt}\nTasks that failed, after retries and repair attempts:\n{to_markdown(failures)}"
        parsed, _usage = await self.llm.complete_json(self.system_prompt, prompt, RETROSPECTOR_SCHEMA)
        filename = _slugify(parsed["title"])
        file_number = _next_file_number(self.lib)
        score = max(0.0, min(1.0, float(parsed.get("success_score", 0.5))))
        self.lib.save(filename, parsed["title"], parsed["tags"], parsed["lesson"], extra={"file_number": file_number, "success_score": score})
        return filename
