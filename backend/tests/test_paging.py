"""Large tool output is read one chunk at a time: the chunk being left is swapped for the model's own
note and confidence, the chunk being read stays in full, and nothing is ever lost for good."""
import json

from app.agents.executor import Executor
from app.agents.llm_client import LLMResponse
from app.tools.paging import CHUNK_TOKEN_BUDGET, STALE_SNAPSHOT, PagedOutputs, _cost, paginate

BIG = "\n".join(f"row {i:05d}" for i in range(6000))


def _paged_log(text=BIG, tool="read_file", browser=False):
    paged, log = PagedOutputs(), []
    log.append({"tool": tool, "arguments": {}, "success": True, "output": paged.page(text, 0, browser=browser)})
    return paged, log


def _read_more(paged, log, **args):
    ok, out = paged.read_more(args, log, len(log))
    log.append({"tool": "read_more", "arguments": args, "success": ok, "output": out})
    return ok, out


def test_paginate_splits_at_line_boundaries_without_dropping_anything():
    pages = paginate(BIG)
    assert len(pages) > 1 and all(_cost(p) <= CHUNK_TOKEN_BUDGET * 3 for p in pages)
    assert "".join(pages) == BIG


def test_small_output_is_untouched():
    assert PagedOutputs().page("small", 0) == "small"


def test_leaving_a_chunk_needs_a_note_and_confidence_and_swaps_it_for_the_note():
    paged, log = _paged_log()
    pages = paginate(BIG)
    assert log[0]["output"].startswith(f"[output ref=1, chunk 1/{len(pages)}]") and pages[0] in log[0]["output"]

    assert _read_more(paged, log, ref=1, chunk=2)[0] is False             # no note/confidence yet
    assert _read_more(paged, log, ref=1, chunk=2, note="x", confidence=1.5)[0] is False
    assert pages[0] in log[0]["output"]                                   # a refused call changes nothing

    ok, out = _read_more(paged, log, ref=1, chunk=2, note="only the first rows", confidence=0.2)
    assert ok and pages[1] in out
    assert log[0]["output"] == f"[output ref=1, chunk 1/{len(pages)} — read; confidence 0.2: only the first rows]"


def test_after_every_chunk_is_seen_a_scoreboard_points_back_to_the_best():
    paged, log = _paged_log()
    n = len(paginate(BIG))
    for k in range(2, n + 1):
        ok, out = _read_more(paged, log, ref=1, chunk=k, note=f"chunk {k - 1}", confidence=0.9 if k == 3 else 0.1)
        assert ok
    assert f"All {n} chunks seen" in out and out.index("chunk 2: 0.9") < out.index("chunk 1: 0.1")

    ok, out = _read_more(paged, log, ref=1, chunk=2, note="last one", confidence=0.1)
    assert ok and paginate(BIG)[1] in out                                  # reopening restores the full text
    assert sum(paginate(BIG)[1] in e["output"] for e in log) == 1         # only ever one chunk in full


def test_a_new_browser_call_makes_an_open_page_read_stale():
    paged, log = _paged_log(tool="browser_read", browser=True)
    _read_more(paged, log, ref=1, chunk=2, note="nav links", confidence=0.1)
    paged.supersede_browser(log)
    assert log[1]["output"] == STALE_SNAPSHOT                             # the open chunk 2 too
    ok, out = paged.read_more({"ref": 1, "chunk": 3, "note": "n", "confidence": 0.5}, log, len(log))
    assert not ok and "out of date" in out


class _ScriptedLLM:
    def __init__(self, responses, budget=10**6):
        self.responses, self.prompts, self.budget = list(responses), [], budget

    async def input_budget(self):
        return self.budget

    def _response_format_and_prompt(self, system_prompt, schema):
        return None, system_prompt

    async def complete_json(self, system_prompt, user_prompt, schema, on_event=None):
        self.prompts.append(user_prompt)
        return self.responses.pop(0), LLMResponse(content="", prompt_tokens=0, completion_tokens=0)


def _call(tool, **args):
    return {"reasoning": "", "done": False, "result": "", "tool_calls": [{"tool": tool, "arguments": json.dumps(args)}], "ask": None}


async def test_executor_keeps_only_the_open_chunk_in_its_prompt(tmp_path):
    (tmp_path / "big.txt").write_text(BIG)
    pages = paginate(BIG)
    ex = Executor(str(tmp_path))
    ex.llm = _ScriptedLLM([
        _call("read_file", path="big.txt"),
        _call("read_more", ref=1, chunk=2, note="rows 0 to the first thousand, not the answer", confidence=0.2),
        {"reasoning": "", "done": True, "result": "found it", "tool_calls": [], "ask": None},
    ])
    outcome = await ex.execute_task("find the row", "row found", {}, None)
    assert outcome.result == "found it"
    last = ex.llm.prompts[-1]
    assert pages[1] in last and pages[0] not in last
    assert "confidence 0.2: rows 0 to the first thousand, not the answer" in last


def test_notes_survive_a_newer_snapshot_but_older_full_snapshots_do_not():
    from app.agents.prompt_format import render_tool_log

    paged, log = PagedOutputs(), []
    log.append({"tool": "browser_open", "arguments": {}, "success": True, "output": "small old page"})
    log.append({"tool": "browser_read", "arguments": {}, "success": True, "output": paged.page(BIG, 1, browser=True)})
    _read_more(paged, log, ref=1, chunk=2, note="price is in the footer", confidence=0.4)
    out = render_tool_log(log)
    assert "small old page" not in out                     # superseded, even though the newest read is now a note
    assert "price is in the footer" in out and paginate(BIG)[1] in out

    paged.supersede_browser(log)
    log.append({"tool": "browser_act", "arguments": {}, "success": True, "output": "clicked"})
    out = render_tool_log(log)
    assert "price is in the footer" in out and paginate(BIG)[1] not in out


async def test_bad_arguments_and_unknown_tools_are_reported_back_to_the_model(tmp_path):
    ex = Executor(str(tmp_path))
    ex.llm = _ScriptedLLM([
        {"reasoning": "", "done": False, "result": "", "tool_calls": [{"tool": "read_file", "arguments": "{not json"}], "ask": None},
        {"reasoning": "", "done": False, "result": "", "tool_calls": [{"tool": "read_file", "arguments": "[1, 2]"}], "ask": None},
        _call("no_such_tool"),
        {"reasoning": "", "done": True, "result": "ok", "tool_calls": [], "ask": None},
    ])
    outcome = await ex.execute_task("t", "c", {}, None)
    last = ex.llm.prompts[-1]
    assert "not valid JSON" in last and "must be a JSON object" in last and "unknown tool: no_such_tool" in last
    assert len(outcome.tool_log) == 3


async def test_resuming_after_a_pause_keeps_the_tool_log_and_paged_outputs(tmp_path):
    (tmp_path / "big.txt").write_text(BIG)
    ex = Executor(str(tmp_path))
    ex.llm = _ScriptedLLM([
        _call("read_file", path="big.txt"),
        {"reasoning": "", "done": False, "result": "", "tool_calls": [], "ask": {"question": "which row?", "options": []}},
    ])
    paused = await ex.execute_task("t", "c", {}, None)
    assert paused.paused and len(paused.tool_log) == 1

    ex.llm = _ScriptedLLM([
        _call("read_more", ref=1, chunk=2, note="first rows", confidence=0.1),
        {"reasoning": "", "done": True, "result": "done", "tool_calls": [], "ask": None},
    ])
    outcome = await ex.execute_task("t", "c", {}, None, repair_guidance="answer: row 1500", resume=paused)
    assert paginate(BIG)[0][:50] in ex.llm.prompts[0]       # the earlier read is still visible after the pause
    assert outcome.tool_log[1]["success"] and paginate(BIG)[1] in outcome.tool_log[1]["output"]


# ---- the prompt always fits the context window ------------------------------------------

def test_one_enormous_line_is_split_near_the_limit_at_a_natural_break():
    line = ",".join(f'{{"id":{i},"title":"assessment {i}"}}' for i in range(20000))  # a raw JSON API response
    pages = paginate(line)
    assert len(pages) > 1 and "".join(pages) == line
    assert all(_cost(p) <= CHUNK_TOKEN_BUDGET * 3 for p in pages)
    assert all(_cost(p) >= CHUNK_TOKEN_BUDGET * 3 * 4 // 5 for p in pages[:-1])   # cut close to the limit...
    assert all(p[-1] in " ,;}]>" for p in pages[:-1])                              # ...at a break, not mid-word


def test_a_line_with_no_break_is_cut_hard_at_the_limit():
    pages = paginate("x" * 50_000)
    assert "".join(pages) == "x" * 50_000 and all(_cost(p) <= CHUNK_TOKEN_BUDGET * 3 for p in pages)


def test_non_ascii_text_gets_smaller_chunks():
    text = "日本語のテキスト。" * 5000
    pages = paginate(text)
    assert "".join(pages) == text and all(_cost(p) <= CHUNK_TOKEN_BUDGET * 3 for p in pages)


def test_a_chunk_that_ends_mid_line_says_so():
    paged, log = _paged_log(text="x" * 50_000)
    assert "ends mid-line; the line continues in chunk 2" in log[0]["output"]


async def test_executor_parks_the_oldest_output_to_fit_and_it_can_be_reopened(tmp_path):
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text(f"{name} " + "y" * 9000)
    ex = Executor(str(tmp_path))
    ex.llm = _ScriptedLLM([
        _call("read_file", path="a.txt"),
        _call("read_file", path="b.txt"),
        _call("read_more", ref=1, chunk=1),
        {"reasoning": "", "done": True, "result": "ok", "tool_calls": [], "ask": None},
    ], budget=6500)
    await ex.execute_task("t", "c", {}, None)
    third = ex.llm.prompts[2]
    assert "a.txt yyy" not in third and "parked to fit the context window" in third and "b.txt yyy" in third
    assert "a.txt yyy" in ex.llm.prompts[3]                  # read_more reopened it; no note needed for parked output
    for prompt in ex.llm.prompts:
        assert _estimate(prompt) <= 6500


def _estimate(text):
    from app.agents.token_budget import estimate_tokens
    return estimate_tokens(text)


async def test_executor_shrinks_and_retries_when_the_server_says_the_prompt_is_too_long(tmp_path):
    from app.agents.llm_client import ContextOverflowError

    (tmp_path / "a.txt").write_text("z" * 3000)

    class _Overflows(_ScriptedLLM):
        async def complete_json(self, system_prompt, user_prompt, schema, on_event=None):
            if len(self.prompts) == 1 and "z" * 3000 in user_prompt:
                self.prompts.append(user_prompt)
                raise ContextOverflowError("500: no user query found in messages")
            return await super().complete_json(system_prompt, user_prompt, schema, on_event)

    ex = Executor(str(tmp_path))
    ex.llm = _Overflows([_call("read_file", path="a.txt"), {"reasoning": "", "done": True, "result": "ok", "tool_calls": [], "ask": None}], budget=5400)
    outcome = await ex.execute_task("t", "c", {}, None)
    assert outcome.result == "ok"
    assert "z" * 3000 in ex.llm.prompts[1] and "z" * 3000 not in ex.llm.prompts[2]   # refitted smaller, not resent


async def test_executor_stops_with_a_clear_error_when_even_the_fixed_parts_cannot_fit(tmp_path):
    import pytest
    from app.agents.llm_client import ContextOverflowError

    ex = Executor(str(tmp_path))
    ex.llm = _ScriptedLLM([], budget=300)
    with pytest.raises(ContextOverflowError, match="context window"):
        await ex.execute_task("t", "c", {}, None)
    assert ex.llm.prompts == []                              # nothing over-long was ever sent


def test_validator_view_leaves_out_oldest_outputs_to_fit():
    from app.agents.prompt_format import render_tool_log

    log = [{"tool": "read_file", "arguments": {}, "success": True, "output": f"file{i} " + "q" * 3000} for i in range(5)]
    out = render_tool_log(log, max_tokens=2500)
    assert _estimate(out) <= 2500 and "file4 qqq" in out and "file0 qqq" not in out


async def test_llm_client_never_sends_an_over_budget_prompt_and_never_retries_an_overflow(monkeypatch):
    import httpx
    import pytest
    from app.agents import llm_client as lc

    client = lc.LLMClient()
    async def budget():
        return 1000
    monkeypatch.setattr(client, "input_budget", budget)
    sent = []
    async def post(self, url, headers=None, json=None):
        sent.append(json)
        return httpx.Response(500, text='{"error":{"message":"no user query found in messages"}}')
    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    with pytest.raises(lc.ContextOverflowError, match="not sent"):
        await client.complete_json("sys", "u" * 10_000, {"type": "object", "properties": {}})
    assert sent == []

    with pytest.raises(lc.ContextOverflowError):
        await client.complete_json("sys", "short", {"type": "object", "properties": {}})
    assert len(sent) == 1                                    # the overflow reply isn't retried


async def test_context_window_uses_ollamas_real_window_when_smaller(monkeypatch):
    from types import SimpleNamespace
    from app.agents import token_budget as tb

    async def detected(base_url, model):
        return 32768
    monkeypatch.setattr(tb, "_ollama_context_length", detected)
    local = SimpleNamespace(backend="local", base_url="http://h:11434/v1", model="m")
    assert await tb.context_window(local) == 32768
    azure = SimpleNamespace(backend="azure_openai", base_url="x", model="m")
    assert await tb.context_window(azure) == tb.get_settings().context_token_limit
    assert tb.input_budget(32768, 32768) < 32768 - 32768 // 4


async def test_a_rejected_size_caps_later_calls_in_the_same_run_only(monkeypatch):
    import httpx
    import pytest
    from dataclasses import replace
    from app.agents import llm_client as lc
    from app.agents.llm_config import _from_env
    from app.agents.token_budget import PromptCap

    async def post(self, url, headers=None, json=None):
        return httpx.Response(500, text='{"error":{"message":"no user query found in messages"}}')
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    monkeypatch.setattr(lc, "context_window", lambda config: _window())

    run_config = replace(_from_env(), prompt_cap=PromptCap())
    other_run = replace(_from_env(), prompt_cap=PromptCap())
    full = await lc.LLMClient(run_config).input_budget()
    with pytest.raises(lc.ContextOverflowError):
        await lc.LLMClient(run_config.for_role("executor")).complete_json("sys", "x" * 30_000, {"type": "object", "properties": {}})
    assert await lc.LLMClient(run_config.for_role("validator")).input_budget() < 10_000 < full   # same run: capped
    assert await lc.LLMClient(other_run).input_budget() == full                                   # another run: untouched


async def _window():
    return 256_000


async def test_ollama_model_names_without_a_tag_match_latest(monkeypatch):
    import httpx
    from app.agents import token_budget as tb

    monkeypatch.setattr(tb, "_detected", {})
    async def get(self, url):
        return httpx.Response(200, json={"models": [{"name": "llama3:latest", "model": "llama3:latest", "context_length": 8192}]})
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    assert await tb._ollama_context_length("http://h:11434/v1", "llama3") == 8192


def test_sse_forgets_a_chat_once_its_last_viewer_leaves():
    from app import sse

    q = sse.subscribe("chat-x")
    sse.unsubscribe("chat-x", q)
    assert "chat-x" not in sse._queues
