"""Validator: checks a task's result against its success criteria."""
import os

from app.agents.llm_client import LLMClient
from app.agents.prompt_format import render_tool_log, to_markdown
from app.agents.token_budget import estimate_tokens

VALIDATOR_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string"},
        "suggested_fix": {"type": "string"},
        "passed": {"type": "boolean"},
    },
    "required": ["reason", "suggested_fix", "passed"],
}


class Validator:
    def __init__(self, llm_config=None) -> None:
        self.llm = LLMClient(llm_config.for_role("validator") if llm_config else None)
        with open(os.path.join(os.path.dirname(__file__), "prompts", "validator.md"), encoding="utf-8") as f:
            self.system_prompt = f.read()

    async def validate(self, task_description: str, success_criteria: str, result: str, tool_log: list[dict], pause_history: list[dict] | None = None):
        head = f"Task: {task_description}\nSuccess criteria: {success_criteria}\nResult: {result}\nTool log:\n"
        tail = ""
        if pause_history:
            tail = f"\nPause/resume history for this task (approvals, whitelist changes, clarifications actually resolved):\n{to_markdown(pause_history)}"
        system = self.llm._response_format_and_prompt(self.system_prompt, VALIDATOR_SCHEMA)[1]
        room = await self.llm.input_budget() - estimate_tokens(system) - estimate_tokens(head) - estimate_tokens(tail)
        prompt = head + render_tool_log(tool_log, max_tokens=room) + tail
        parsed, usage = await self.llm.complete_json(self.system_prompt, prompt, VALIDATOR_SCHEMA)
        return parsed, usage
