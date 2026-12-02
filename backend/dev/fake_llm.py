"""A scripted stand-in for the model, so the whole app (planning, tool use, validation, streaming) can be
tried without a real LLM. Development only.

    cd backend
    uvicorn dev.fake_llm:app --port 8001      # SOMA_LLM_BASE_URL defaults to http://localhost:8001/v1

It answers each SOMA role (planner, executor, validator, ...) with a plausible reply after a short delay,
so progress is visible in the UI. Greetings get a direct reply; anything else becomes a three-task plan.
"""
import asyncio
import json
import re

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

app = FastAPI(title="SOMA fake LLM")

THINK_SECONDS = {"planner": 1.8, "executor": 1.6, "validator": 1.2, "other": 0.6}
WORD_DELAY = 0.05
FINAL_ANSWER = "All done. I looked through your workspace, wrote a short summary to `summary.md`, and confirmed the file is there."


def role_of(system: str) -> str:
    for role in ("Planner", "Executor", "Validator", "Repairer", "Retrospector"):
        if f"SOMA's {role}" in system[:120]:
            return role.lower()
    return "summary" if system.startswith("Write a brief, natural-language summary") else "other"


def value_for(schema: dict):
    """The smallest valid value for a JSON schema (used for roles that aren't scripted)."""
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "null")
    if kind == "object":
        return {name: value_for(sub) for name, sub in schema.get("properties", {}).items()}
    return {"string": "demo", "boolean": False, "number": 0.5, "integer": 1, "array": [], "null": None}.get(kind)


def schema_in(body: dict, system: str) -> dict:
    response_format = body.get("response_format") or {}
    if "json_schema" in response_format:
        return response_format["json_schema"]["schema"]
    match = re.search(r"schema exactly:\s*(\{.*\})", system, re.S)
    return json.loads(match.group(1)) if match else {}


def plan_for(prompt: str) -> dict:
    if re.match(r"\s*(hi|hello|hey|thanks|thank you)\b", prompt, re.I):
        return {"direct_reply": "Hello! I'm SOMA. Tell me what you'd like done and I'll plan it, do it, and check my own work.", "tasks": []}
    tasks = [
        {"id": 1, "description": "Look through the workspace to see what is there", "depends_on": [], "execution": "blocking",
         "success_criteria": "The workspace contents are listed", "expected_output": "a file listing"},
        {"id": 2, "description": "Write a short summary of the request to summary.md", "depends_on": [1], "execution": "blocking",
         "success_criteria": "summary.md exists and describes the request", "expected_output": "summary.md"},
        {"id": 3, "description": "Confirm summary.md was written correctly", "depends_on": [2], "execution": "blocking",
         "success_criteria": "summary.md can be read back", "expected_output": "confirmation"},
    ]
    return {"direct_reply": None, "tasks": tasks}


def executor_step(user: str) -> dict:
    task = re.search(r"^Task: (.*)$", user, re.M)
    description = task.group(1) if task else ""
    already_called = "Tool log so far:" in user
    if already_called:
        return {"reasoning": "the tool result is enough", "done": True, "result": f"Finished: {description}", "tool_calls": [], "ask": None}
    if re.search(r"look|list|see", description, re.I):
        call = {"tool": "list_dir", "arguments": json.dumps({"path": "."})}
    elif re.search(r"write|summary", description, re.I):
        call = {"tool": "write_file", "arguments": json.dumps({"path": "summary.md", "content": "# Summary\n\nWritten by the demo model.\n"})}
    elif re.search(r"confirm|check|read", description, re.I):
        call = {"tool": "read_file", "arguments": json.dumps({"path": "summary.md"})}
    else:
        call = {"tool": "get_current_time", "arguments": "{}"}
    return {"reasoning": "using a tool", "done": False, "result": "", "tool_calls": [call], "ask": None}


def reply_for(role: str, body: dict, system: str, user: str) -> dict:
    if role == "planner":
        prompt = user.rsplit("## Current prompt\n", 1)[-1]
        return plan_for(prompt)
    if role == "executor":
        return executor_step(user)
    if role == "validator":
        return {"reason": "The result matches the success criteria.", "suggested_fix": "", "passed": True}
    if role == "repairer":
        return {"reasoning": "the approach was fine, execution slipped", "action": "retry", "guidance": "Try once more, carefully.", "subtasks": []}
    return value_for(schema_in(body, system))


def usage_for(system: str, user: str, content: str) -> dict:
    return {"prompt_tokens": (len(system) + len(user)) // 4, "completion_tokens": max(1, len(content) // 4)}


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    body = await request.json()
    system, user = body["messages"][0]["content"], body["messages"][-1]["content"]
    role = role_of(system)
    await asyncio.sleep(THINK_SECONDS.get(role, THINK_SECONDS["other"]))

    if body.get("stream"):
        async def words():
            for word in FINAL_ANSWER.split(" "):
                yield f"data: {json.dumps({'choices': [{'delta': {'content': word + ' '}}]})}\n\n"
                await asyncio.sleep(WORD_DELAY)
            yield "data: [DONE]\n\n"
        return StreamingResponse(words(), media_type="text/event-stream")

    content = json.dumps(reply_for(role, body, system, user))
    return {"choices": [{"message": {"content": content}}], "usage": usage_for(system, user, content)}
