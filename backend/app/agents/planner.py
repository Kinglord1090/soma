"""Planner: turns a prompt into a task graph, or a direct reply for small talk."""
import os

from app.agents.llm_client import LLMClient, LLMResponse
from app.agents.token_budget import estimate_tokens

TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "direct_reply": {"type": ["string", "null"]},
        "tasks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "description": {"type": "string"},
                    "depends_on": {"type": "array", "items": {"type": "integer"}},
                    "execution": {"type": "string", "enum": ["parallel", "blocking"]},
                    "success_criteria": {"type": "string"},
                    "expected_output": {"type": "string"},
                },
                "required": ["id", "description", "depends_on", "execution", "success_criteria"],
            },
        }
    },
    "required": ["tasks", "direct_reply"],
}


def _normalize_tasks(raw_tasks: list[dict]) -> list[dict]:
    id_map = {t["id"]: i + 1 for i, t in enumerate(raw_tasks)}
    normalized = []
    for i, t in enumerate(raw_tasks):
        t = dict(t)
        t["id"] = id_map[t["id"]]
        t["depends_on"] = [id_map[d] for d in t.get("depends_on", []) if d in id_map]
        t.setdefault("execution", "blocking")
        t.setdefault("success_criteria", "Task completed as described.")
        t.setdefault("expected_output", "")
        normalized.append(t)
    return normalized


class Planner:
    def __init__(self, llm_config=None) -> None:
        self.llm = LLMClient(llm_config.for_role("planner") if llm_config else None)
        with open(os.path.join(os.path.dirname(__file__), "prompts", "planner.md"), encoding="utf-8") as f:
            self.system_prompt = f.read()

    async def room_for_context(self) -> int:
        """Tokens the rendered context may use: a quarter of the input budget is kept free for a replan's extra section."""
        system = self.llm._response_format_and_prompt(self.system_prompt, TASK_SCHEMA)[1]
        return (await self.llm.input_budget() - estimate_tokens(system)) * 3 // 4

    async def plan(self, rendered_context: str) -> tuple[list[dict], str | None, LLMResponse]:
        parsed, usage = await self.llm.complete_json(self.system_prompt, rendered_context, TASK_SCHEMA)
        return _normalize_tasks(parsed["tasks"]), parsed.get("direct_reply"), usage

    async def replan(self, rendered_context: str, failure_summary: str, completed: list[tuple[str, str]], still_needed: list[str]) -> tuple[list[dict], str | None, LLMResponse]:
        """`completed` is (description, result) per finished task. If the full results don't fit the
        window, the Planner sees short previews of them instead (it only needs to know what's done)."""
        system = self.llm._response_format_and_prompt(self.system_prompt, TASK_SCHEMA)[1]
        room = await self.llm.input_budget() - estimate_tokens(system)
        needed = "\n".join(still_needed or ["(replan the rest of the goal)"])
        for preview in (None, 300, 0):
            done = "\n".join(
                f"- {d}" if preview == 0 else f"- {d} -> {r if preview is None or len(r) <= preview else r[:preview] + '...'}"
                for d, r in completed
            ) or "(nothing yet)"
            prompt = (f"{rendered_context}\n\n## Replanning\nPrevious attempt failed:\n{failure_summary}\n\n"
                      f"Remaining work:\nAlready completed — do not redo this:\n{done}\n\nStill needed:\n{needed}")
            if estimate_tokens(prompt) <= room:
                break
        parsed, usage = await self.llm.complete_json(self.system_prompt, prompt, TASK_SCHEMA)
        return _normalize_tasks(parsed["tasks"]), parsed.get("direct_reply"), usage
