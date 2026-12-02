"""End to end, the way the 500 "no user query found in messages" happened: a site whose page is one huge
single-line JSON response, and a mock Ollama that answers exactly that 500 whenever a prompt is over its
context window. The real Executor, Validator, browser tools, paging and LLM client run against both.

The mock counts 2.8 characters per token, denser than SOMA's own estimate, so it is harsher than a real
tokenizer. Set SOMA_E2E_PAGE to a file to serve that text as the page instead of the generated one.
Skipped if Playwright's Chromium isn't installed."""
import http.server
import json
import math
import os
import re
import threading

import pytest

from app.agents import executor as executor_mod
from app.agents.llm_config import ResolvedLLMConfig
from app.agents.token_budget import PromptCap
from app.agents.validator import Validator
from app.tools import browser
from app.tools.paging import CHUNK_TOKEN_BUDGET, _cost

MODEL = "qwen3.8:27b"
WINDOW = 32_768  # Ollama's default window on a 24-48 GB GPU
CHARS_PER_TOKEN = 2.8
OLLAMA_OVERFLOW = '{"error":{"message":"no user query found in messages","type":"api_error","param":null,"code":null}}'


def _big_json_page() -> str:
    path = os.environ.get("SOMA_E2E_PAGE")
    if path:
        return open(path, encoding="utf-8").read()
    item = {"title": "Python Modules and Packages", "status": "approved", "dataset_overview": None,
            "assessment_set": {"assessments": [{"question": "Question 1 : Identify Required Modules to Import\n\n"
                                                + "In Python, a module is a file that contains reusable functions and values. " * 40}]},
            "version": 1, "admin_uri": "http://127.0.0.1:9000/", "updated_at": "2026-07-31T06:57:31.072681"}
    return json.dumps({"assessments": [dict(item, title=f"{item['title']} {i}") for i in range(180)]}, separators=(",", ":"))


class _Site(http.server.BaseHTTPRequestHandler):
    page = ""

    def do_GET(self):
        body, kind = (self.page, "application/json") if self.path.startswith("/get-all-assessments") else ("<h1>Docs</h1>", "text/html")
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class _Ollama(http.server.BaseHTTPRequestHandler):
    """/api/ps (when `detectable`) and /v1/chat/completions, rejecting prompts over WINDOW like Ollama did."""
    site_url = ""
    detectable = True
    rejected: list[int] = []
    accepted: list[int] = []
    calls: list[tuple[str, bool]] = []  # (agent, accepted?) in order

    def _reply(self, status: int, text: str):
        data = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/ps" and self.detectable:
            return self._reply(200, json.dumps({"models": [{"name": MODEL, "model": MODEL, "context_length": WINDOW}]}))
        self._reply(404, "{}")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages = body["messages"]
        tokens = math.ceil(sum(len(m["content"]) for m in messages) / CHARS_PER_TOKEN)
        agent = "validator" if "Validator" in messages[0]["content"] else "executor"
        self.calls.append((agent, tokens <= WINDOW))
        if tokens > WINDOW:
            self.rejected.append(tokens)
            return self._reply(500, OLLAMA_OVERFLOW)
        self.accepted.append(tokens)
        answer = self._validator() if "Validator" in messages[0]["content"] else self._executor(messages[-1]["content"])
        self._reply(200, json.dumps({"choices": [{"message": {"role": "assistant", "content": json.dumps(answer)}}],
                                     "usage": {"prompt_tokens": tokens, "completion_tokens": 20}}))

    @staticmethod
    def _validator():
        return {"reason": "the assessment was found", "suggested_fix": "", "passed": True}

    def _executor(self, prompt: str) -> dict:
        def call(tool, **args):
            return {"reasoning": "", "done": False, "result": "", "tool_calls": [{"tool": tool, "arguments": json.dumps(args)}], "ask": None}

        if "Tool log so far:" not in prompt:
            return call("browser_open", url=f"{self.site_url}/get-all-assessments")
        log = prompt.split("Tool log so far:", 1)[1]
        last_tool = re.findall(r"### \d+\. (\S+) — ", log)[-1]
        if last_tool == "browser_open":
            return call("browser_read", full=True)
        open_chunks = re.findall(r"\[output ref=(\d+), chunk (\d+)/(\d+)\]", log)
        if open_chunks:
            ref, k, n = map(int, open_chunks[-1])
            if k < min(n, 6):  # reads on through a few chunks, like the logged run
                return call("read_more", ref=ref, chunk=k + 1, note=f"chunk {k}: other assessments", confidence=0.2)
        return {"reasoning": "", "done": True, "result": "found the assessment", "tool_calls": [], "ask": None}

    def log_message(self, *args):
        pass


def _serve(handler) -> str:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
async def servers(monkeypatch):
    try:
        await browser._get_browser()
    except Exception as e:
        await browser.shutdown()
        pytest.skip(f"Chromium unavailable: {str(e)[:80]}")
    _Site.page = _big_json_page()
    site = _serve(_Site)
    _Ollama.site_url, _Ollama.rejected, _Ollama.accepted, _Ollama.calls = site, [], [], []
    llm = _serve(_Ollama)

    async def whitelist(db, user_id, kind="browser"):
        return ["127.0.0.1"]
    monkeypatch.setattr(executor_mod, "load_whitelist_patterns", whitelist)
    yield llm
    await browser.shutdown()


async def _run(llm_url: str, tmp_path, conversation_history: str = ""):
    cfg = ResolvedLLMConfig(backend="local", base_url=f"{llm_url}/v1", api_key="", model=MODEL, prompt_cap=PromptCap())
    ex = executor_mod.Executor(str(tmp_path), cfg)
    task, criteria = "Find the 'Python Modules and Packages' assessment on the assessments page", "the assessment is found"
    outcome = await ex.execute_task(task, criteria, {}, None, run_context={"chat_id": "e2e", "run_id": "r1", "user_id": None},
                                   conversation_history=conversation_history)
    verdict, _ = await Validator(cfg).validate(task, criteria, outcome.result, outcome.tool_log)
    return outcome, verdict


async def test_huge_json_page_never_overflows_when_ollama_reports_its_window(servers, tmp_path, monkeypatch):
    monkeypatch.setattr(_Ollama, "detectable", True)
    outcome, verdict = await _run(servers, tmp_path)
    assert outcome.result == "found the assessment" and verdict["passed"]
    assert _Ollama.rejected == []                             # not one over-long prompt was sent
    assert max(_Ollama.accepted) <= WINDOW
    assert all(_cost(str(e["output"])) <= (CHUNK_TOKEN_BUDGET + 200) * 3 for e in outcome.tool_log)


async def test_huge_json_page_alone_fits_even_when_the_window_is_unknown(servers, tmp_path, monkeypatch):
    # no /api/ps: SOMA assumes SOMA_CONTEXT_TOKEN_LIMIT (256k); chunking alone keeps each prompt small
    monkeypatch.setattr(_Ollama, "detectable", False)
    outcome, verdict = await _run(servers, tmp_path)
    assert outcome.result == "found the assessment" and verdict["passed"]
    assert _Ollama.rejected == []


async def test_long_chat_with_unknown_window_recovers_and_the_rest_of_the_run_fits(servers, tmp_path, monkeypatch):
    # no /api/ps and a long chat history: the first big prompt is over the real 32k window, as in the logs
    monkeypatch.setattr(_Ollama, "detectable", False)
    history = "\n".join(f"- run {i}\n  prompt: check assessment set {i}\n  final_answer: " + "details " * 60 for i in range(300))
    outcome, verdict = await _run(servers, tmp_path, conversation_history=history)
    assert outcome.result == "found the assessment" and verdict["passed"]
    assert 1 <= len(_Ollama.rejected) <= 3                     # learns the real size from the first rejection(s)
    last_rejected = max(i for i, (_, ok) in enumerate(_Ollama.calls) if not ok)
    after = _Ollama.calls[last_rejected + 1:]
    assert all(ok for _, ok in after) and ("validator", True) in after   # every later call fits, the Validator's too
