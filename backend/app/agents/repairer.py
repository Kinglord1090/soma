"""Repairer: after failed retries, chooses between retrying with guidance, splitting the task, or giving up."""
import os

from app.agents.llm_client import LLMClient
from app.agents.prompt_format import to_markdown

REPAIRER_SCHEMA = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "action": {"type": "string", "enum": ["retry", "split", "give_up"]},
        "guidance": {"type": "string"},
        "subtasks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "success_criteria": {"type": "string"},
                    "kind": {"type": "string", "enum": ["action", "clarification"]},
                },
                "required": ["description", "success_criteria"],
            },
        },
    },
    "required": ["reasoning", "action", "guidance", "subtasks"],
}


class Repairer:

    def __init__(self, llm_config=None) -> None:
        self.llm = LLMClient(llm_config)
        with open(os.path.join(os.path.dirname(__file__), "prompts", "repairer.md"), encoding="utf-8") as f:
            self.system_prompt = f.read()

    async def repair(self, task_description: str, success_criteria: str, failure_history: list[dict]) -> dict:
        history_text = to_markdown(failure_history) if failure_history else "(none)"
        prompt = f"Task: {task_description}\nSuccess criteria: {success_criteria}\nFailure history:\n{history_text}"
        parsed, _usage = await self.llm.complete_json(self.system_prompt, prompt, REPAIRER_SCHEMA)
        return parsed
