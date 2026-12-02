"""Executor: carries out one task with tools, one model round at a time."""
import asyncio
import inspect
import json
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone

from app.agents.llm_client import ContextOverflowError, LLMClient, LLMResponse
from app.agents.prompt_format import dedup_browser_snapshots, render_tool_log, to_markdown
from app.agents.token_budget import estimate_tokens
from app.runtime.control import PendingInputRequired
from app.runtime.whitelist_utils import load_whitelist_patterns
from app.tools.browser import lease_session
from app.tools.paging import CHUNK_TOKEN_BUDGET, PagedOutputs
from app.tools.registry import REGISTRY, tools_listing_for_prompt

MAX_TOOL_ROUNDS_DEFAULT = 100
_PARK_MIN_CHARS = 300  # smaller output costs less than the note that would replace it

EXECUTOR_SCHEMA = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "done": {"type": "boolean"},
        "result": {"type": "string"},
        "tool_calls": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tool": {"type": "string"},
                    "arguments": {"type": "string", "description": "JSON-encoded object of the tool's parameters, e.g. '{\"path\": \"a.txt\"}'"},
                },
                "required": ["tool", "arguments"],
            },
        },
        "ask": {
            "type": ["object", "null"],
            "properties": {
                "question": {"type": "string"},
                "options": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "2-3 short options (or ['Yes','No']) if there's a natural small "
                    "set of answers. Empty array if not — a free-text answer is always accepted "
                    "either way, this only controls whether quick-pick buttons are also shown.",
                },
            },
        },
    },
    "required": ["reasoning", "done", "result", "tool_calls", "ask"],
}


def _park_next(tool_log: list[dict], paged: PagedOutputs, sections: dict[str, str]) -> bool:
    """Parks one more piece of the prompt to make room: tool output oldest first (the newest last),
    then dependency outputs, conversation history and repair guidance. False when nothing is left."""
    shown = dedup_browser_snapshots(tool_log)
    candidates = [i for i, e in enumerate(shown) if not e.get("chunk_note") and len(str(e["output"])) > _PARK_MIN_CHARS]
    if candidates:
        paged.park_entry(tool_log, candidates[0])
        return True
    for name, text in sections.items():
        if len(text) > _PARK_MIN_CHARS and not text.startswith(f"[{name} parked"):
            sections[name] = paged.park_text(text, name)
            return True
    return False


@dataclass
class ExecutorOutcome:
    result: str
    tool_log: list[dict]
    usage: LLMResponse | None
    paused: dict | None = None
    paged: PagedOutputs | None = None   # kept so a resumed task can still read_more its earlier outputs


class Executor:
    def __init__(self, workspace_root: str, llm_config=None) -> None:
        self.llm = LLMClient(llm_config.for_role("executor") if llm_config else None)
        self.workspace_root = workspace_root
        os.makedirs(self.workspace_root, exist_ok=True)
        self._path_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        with open(os.path.join(os.path.dirname(__file__), "prompts", "executor.md"), encoding="utf-8") as f:
            self.system_prompt = f.read()

    async def _run_blocking(self, name: str, args: dict, lock_path: str | None = None) -> dict:
        spec = REGISTRY[name]
        call_kwargs = {**args, "workspace_root": self.workspace_root}

        async def run() -> dict:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, lambda: spec.fn(**call_kwargs))
            return {"success": result.success, "output": result.output, "error": result.error}

        if lock_path:
            async with self._path_locks[lock_path]:
                return await run()
        return await run()

    async def execute_task(
        self,
        task_description: str,
        success_criteria: str,
        dependency_outputs: dict[int, str],
        validator_feedback: dict | None,
        repair_guidance: str | None = None,
        conversation_history: str = "",
        db=None,
        run_context: dict | None = None,
        on_event=None,
        resume: ExecutorOutcome | None = None,
    ) -> ExecutorOutcome:
        """`resume` continues a task that paused (clarification/approval) with its tool log and paged
        outputs intact, instead of starting over with only a summary of what was done."""
        now = datetime.now(timezone.utc).isoformat()
        feedback_text = to_markdown(validator_feedback) if validator_feedback else "(none)"
        tools_text = tools_listing_for_prompt()
        sections = {
            "dependency outputs": "\n".join(f"- task {k}: {v}" for k, v in dependency_outputs.items()) or "(none)",
            "conversation history": conversation_history,
            "repair guidance": repair_guidance or "(none)",
        }

        tool_log: list[dict] = list(resume.tool_log) if resume else []
        budget = await self.llm.input_budget()
        paged = getattr(resume, "paged", None) or PagedOutputs(max(min(CHUNK_TOKEN_BUDGET, budget // 4), 200))
        total_usage = LLMResponse(content="", prompt_tokens=0, completion_tokens=0)
        system_tokens = estimate_tokens(self.llm._response_format_and_prompt(self.system_prompt, EXECUTOR_SCHEMA)[1])

        def build_prompt() -> str:
            return (
                f"Current date and time (UTC): {now}\n"
                f"Task: {task_description}\nSuccess criteria: {success_criteria}\n"
                f"Dependency outputs:\n{sections['dependency outputs']}\n"
                f"Conversation history:\n{sections['conversation history']}\n"
                f"Validator feedback (if any):\n{feedback_text}\n"
                f"Repair guidance (if any): {sections['repair guidance']}\n"
                f"Available tools (name, real parameters, description):\n{tools_text}"
                + (f"\n\nTool log so far:\n{render_tool_log(tool_log)}" if tool_log else "")
            )

        def fit(limit: int) -> str | None:
            """Parks output, oldest first, until the prompt fits `limit` tokens; None if even the fixed parts don't."""
            while True:
                prompt = build_prompt()
                if system_tokens + estimate_tokens(prompt) <= limit:
                    return prompt
                if not _park_next(tool_log, paged, sections):
                    return None

        for _round in range(MAX_TOOL_ROUNDS_DEFAULT):
            if on_event:
                await on_event("executor_update", {"round": _round + 1})
            while True:
                user_prompt = fit(budget)
                if user_prompt is None:
                    raise ContextOverflowError(
                        f"this task's instructions, task text and tool list alone don't fit an input budget of {budget} tokens: "
                        f"raise the model's context window (and SOMA_CONTEXT_TOKEN_LIMIT) or lower max_tokens"
                    )
                try:
                    parsed, usage = await self.llm.complete_json(self.system_prompt, user_prompt, EXECUTOR_SCHEMA, on_event=on_event)
                    break
                except ContextOverflowError:
                    # the server's real window is smaller than estimated: fit into less and try again
                    budget = min(int(budget * 0.7), await self.llm.input_budget())
                    if on_event:
                        await on_event("log", {"message": f"prompt too long for the model, fitting it into {budget} tokens..."})
            total_usage.prompt_tokens += usage.prompt_tokens
            total_usage.completion_tokens += usage.completion_tokens

            ask = parsed.get("ask")
            if ask:
                return ExecutorOutcome(
                    result="", tool_log=tool_log, usage=total_usage, paged=paged,
                    paused={"kind": "clarification", "question": ask["question"], "options": ask.get("options") or []},
                )

            if not parsed["tool_calls"]:
                if parsed["done"]:
                    return ExecutorOutcome(result=parsed["result"], tool_log=tool_log, usage=total_usage, paged=paged)
                return ExecutorOutcome(result="model returned neither a completion, a tool call, nor a question", tool_log=tool_log, usage=total_usage, paged=paged)

            async def record(entry: dict) -> None:
                tool_log.append(entry)
                if on_event:
                    await on_event("tool_result", entry)

            for call in parsed["tool_calls"]:
                name, raw_args = call["tool"], call["arguments"]
                if isinstance(raw_args, str):
                    try:
                        args = json.loads(raw_args) if raw_args.strip() else {}
                    except json.JSONDecodeError as e:
                        await record({"tool": name, "arguments": {}, "success": False, "output": f"arguments were not valid JSON: {e}"})
                        continue
                else:
                    args = raw_args
                if not isinstance(args, dict):
                    await record({"tool": name, "arguments": {}, "success": False, "output": f"arguments must be a JSON object, got {type(args).__name__}"})
                    continue
                if name == "read_more":
                    success, output = paged.read_more(args, tool_log, len(tool_log))
                    await record({"tool": name, "arguments": args, "success": success, "output": output})
                    continue
                if name not in REGISTRY:
                    await record({"tool": name, "arguments": args, "success": False, "output": f"unknown tool: {name} — use only the tools listed as available"})
                    continue
                spec = REGISTRY[name]
                if on_event:
                    await on_event("tool_call", {"tool": name, "arguments": args})
                try:
                    if spec.source == "mcp":
                        out = await spec.fn(**args)
                        success, output = out.success, out.output or out.error
                    elif spec.network:
                        kwargs = dict(args)
                        if spec.uses_whitelist:
                            kwargs["whitelist"] = await load_whitelist_patterns(db, (run_context or {}).get("user_id"))
                        if "session_id" in inspect.signature(spec.fn).parameters:
                            kwargs["session_id"] = lease_session((run_context or {}).get("chat_id"), (run_context or {}).get("run_id"))
                        out = await spec.fn(**kwargs)
                        success, output = out.success, out.output or out.error
                    elif spec.blocking:
                        lock_path = args.get("path") or args.get("dest_path") or args.get("output_path")
                        result = await self._run_blocking(name, args, lock_path=lock_path)
                        success, output = result.get("success", False), result.get("output") or result.get("error", "")
                    elif "db" in inspect.signature(spec.fn).parameters:
                        injected = {"db": db, "chat_id": (run_context or {}).get("chat_id"), "run_id": (run_context or {}).get("run_id"), "user_id": (run_context or {}).get("user_id")}
                        accepted = inspect.signature(spec.fn).parameters
                        out = await spec.fn(**{**args, **{k: v for k, v in injected.items() if k in accepted}})
                        success, output = out.success, out.output or out.error
                    else:
                        out = spec.fn(**args)
                        success, output = out.success, out.output or out.error
                except PendingInputRequired as pir:
                    entry = {"tool": name, "arguments": args, "success": True, "output": f"paused for {pir.kind} — see pause/resume history for how it was resolved"}
                    tool_log.append(entry)
                    if on_event:
                        await on_event("tool_result", entry)
                    return ExecutorOutcome(result="", tool_log=tool_log, usage=total_usage, paged=paged, paused={"kind": pir.kind, **pir.payload})
                except Exception as e:
                    success, output = False, str(e)
                is_browser = name.startswith("browser_")
                if is_browser and success:
                    paged.supersede_browser(tool_log)
                output = paged.page(str(output), len(tool_log), browser=is_browser)
                await record({"tool": name, "arguments": args, "success": success, "output": output})



        return ExecutorOutcome(result="max tool rounds exceeded without completion", tool_log=tool_log, usage=total_usage, paged=paged)
