"""Integration smoke tests against a real Postgres.

Set SOMA_TEST_DATABASE_URL (postgresql+asyncpg://user:pass@host:port/db) to run
them; otherwise they are skipped. Each test gets its own throwaway schema that
is dropped afterwards, so an existing database is never touched.
"""
import asyncio
import json
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
import os
import uuid

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agents.executor import ExecutorOutcome
from app.agents.llm_client import LLMResponse
from app.models import Chat, Run, RunStatus, TaskRecord, TaskStatus, User, ValidationAttempt, WhitelistEntry

TEST_URL = os.environ.get("SOMA_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="SOMA_TEST_DATABASE_URL not set")

USAGE = LLMResponse(content="", prompt_tokens=2, completion_tokens=3)


@pytest.fixture
async def db(monkeypatch):
    from app import database
    from app.main import app
    from app.runtime import engine as run_engine

    schema = f"soma_test_{uuid.uuid4().hex[:8]}"
    admin = create_async_engine(TEST_URL)
    async with admin.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    eng = create_async_engine(TEST_URL, connect_args={"server_settings": {"search_path": schema}})
    async with eng.begin() as conn:
        await conn.run_sync(database.Base.metadata.create_all)
    Session = async_sessionmaker(eng, expire_on_commit=False)

    async def override_get_db():
        async with Session() as session:
            yield session

    monkeypatch.setattr(database, "SessionLocal", Session)
    monkeypatch.setattr(run_engine, "SessionLocal", Session)
    app.dependency_overrides[database.get_db] = override_get_db
    try:
        yield Session
    finally:
        app.dependency_overrides.clear()
        await eng.dispose()
        async with admin.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


@pytest.fixture
async def client(db):
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
async def bare_schema():
    """An empty throwaway schema plus an engine pinned to it (no tables created)."""
    schema = f"soma_test_{uuid.uuid4().hex[:8]}"
    admin = create_async_engine(TEST_URL)
    async with admin.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    eng = create_async_engine(TEST_URL, connect_args={"server_settings": {"search_path": schema}})
    yield eng, schema
    await eng.dispose()
    async with admin.begin() as conn:
        await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
    await admin.dispose()


async def test_health(client):
    r = await client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_register_login_me_and_chats(client):
    r = await client.post("/api/auth/register", json={"username": "alice", "password": "pw123456"})
    assert r.status_code == 200
    auth = {"Authorization": f"Bearer {r.json()['access_token']}"}

    assert (await client.post("/api/auth/register", json={"username": "alice", "password": "another-pw"})).status_code == 400
    assert (await client.post("/api/auth/login", json={"username": "alice", "password": "wrong"})).status_code == 401
    assert (await client.post("/api/auth/login", json={"username": "alice", "password": "pw123456"})).status_code == 200

    me = await client.get("/api/auth/me", headers=auth)
    assert me.json()["username"] == "alice"
    assert (await client.get("/api/auth/me")).status_code == 401
    assert (await client.get("/api/auth/me", headers={"Authorization": "Bearer junk"})).status_code == 401

    created = await client.post("/api/chats", json={"title": "hello there"}, headers=auth)
    assert created.status_code == 200
    listed = await client.get("/api/chats", headers=auth)
    assert [c["id"] for c in listed.json()] == [created.json()["id"]]


async def _seed(Session, prompt="do the thing"):
    async with Session() as s:
        user = User(username="bob", password_hash="h", password_salt="s")
        s.add(user)
        await s.flush()
        chat = Chat(user_id=user.id)
        s.add(chat)
        await s.flush()
        run = Run(chat_id=chat.id, prompt=prompt)
        s.add(run)
        await s.commit()
        return user.id, chat.id, run.id


def _fake_planner(tasks, direct_reply):
    class FakePlanner:
        def __init__(self, *a, **k): ...

        async def room_for_context(self):
            return 10**9

        async def plan(self, rendered):
            return tasks, direct_reply, USAGE

    return FakePlanner


@pytest.fixture
def no_side_effects(monkeypatch):
    from app.runtime import engine

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(engine, "_capture_run_skill", noop)

    class BrokenLLM:  # forces the raw-results fallback in _complete_run
        def __init__(self, *a, **k): ...

        async def stream_text(self, *a, **k):
            raise RuntimeError("no llm in tests")

    monkeypatch.setattr(engine, "LLMClient", BrokenLLM)
    return engine


async def test_direct_reply_run_persists(db, no_side_effects, monkeypatch):
    engine = no_side_effects
    user_id, chat_id, run_id = await _seed(db, "hi")
    monkeypatch.setattr(engine, "Planner", _fake_planner([], "hello!"))

    await engine.run_prompt(run_id, user_id, chat_id)

    async with db() as s:
        run = await s.get(Run, run_id)
    assert run.status == RunStatus.completed and run.final_answer == "hello!"
    assert run.planning_prompt_tokens == 2 and run.confidence_rate == 1.0


async def test_task_graph_run_end_to_end(db, no_side_effects, monkeypatch):
    engine = no_side_effects
    user_id, chat_id, run_id = await _seed(db)
    tasks = [
        {"id": 1, "description": "first", "depends_on": [], "execution": "blocking", "success_criteria": "c1"},
        {"id": 2, "description": "second", "depends_on": [1], "execution": "blocking", "success_criteria": "c2"},
    ]
    monkeypatch.setattr(engine, "Planner", _fake_planner(tasks, None))

    seen = []

    class FakeExecutor:
        def __init__(self, *a, **k): ...

        async def execute_task(self, **kw):
            seen.append((kw["task_description"], dict(kw["dependency_outputs"])))
            return ExecutorOutcome(result=f"result of {kw['task_description']}", tool_log=[], usage=USAGE)

    class FakeValidator:
        def __init__(self, *a, **k): ...

        async def validate(self, *a, **k):
            return {"passed": True, "reason": "ok", "suggested_fix": ""}, USAGE

    monkeypatch.setattr(engine, "Executor", FakeExecutor)
    monkeypatch.setattr(engine, "Validator", FakeValidator)

    await engine.run_prompt(run_id, user_id, chat_id)

    assert seen == [("first", {}), ("second", {1: "result of first"})]
    async with db() as s:
        run = await s.get(Run, run_id)
        rows = (await s.execute(
            select(TaskRecord).where(TaskRecord.run_id == run_id).order_by(TaskRecord.task_index)
        )).scalars().all()
        attempts = (await s.execute(select(ValidationAttempt))).scalars().all()
    assert run.status == RunStatus.completed and run.confidence_rate == 1.0
    assert "result of first" in run.final_answer and "result of second" in run.final_answer
    assert [r.status for r in rows] == [TaskStatus.completed, TaskStatus.completed]
    assert rows[0].prompt_tokens == 4 and rows[0].completion_tokens == 6  # executor + validator
    assert len(attempts) == 2 and all(a.passed for a in attempts)


async def test_register_validation(client):
    bad = [
        {"username": "ab", "password": "longenough"},
        {"username": "has space", "password": "longenough"},
        {"username": "x" * 65, "password": "longenough"},
        {"username": "okname", "password": "short"},
    ]
    for body in bad:
        assert (await client.post("/api/auth/register", json=body)).status_code == 422, body


async def test_concurrent_duplicate_registration_is_400_not_500(client):
    body = {"username": "racer", "password": "longenough"}
    results = await asyncio.gather(
        client.post("/api/auth/register", json=body), client.post("/api/auth/register", json=body),
    )
    assert sorted(r.status_code for r in results) == [200, 400]


async def test_login_rate_limit_and_reset(client):
    await client.post("/api/auth/register", json={"username": "carol", "password": "correct-horse"})
    for _ in range(5):
        assert (await client.post("/api/auth/login", json={"username": "carol", "password": "nope"})).status_code == 401
    limited = await client.post("/api/auth/login", json={"username": "carol", "password": "correct-horse"})
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
    # other usernames from the same IP are not locked by the per-user limit
    assert (await client.post("/api/auth/login", json={"username": "dave", "password": "x"})).status_code == 401


async def test_successful_login_clears_failure_count(client):
    await client.post("/api/auth/register", json={"username": "erin", "password": "correct-horse"})
    for _ in range(4):
        await client.post("/api/auth/login", json={"username": "erin", "password": "nope"})
    assert (await client.post("/api/auth/login", json={"username": "erin", "password": "correct-horse"})).status_code == 200
    for _ in range(4):
        assert (await client.post("/api/auth/login", json={"username": "erin", "password": "nope"})).status_code == 401


# ---- no migrations: the DB is rebuilt from the models --------------------------------------

async def test_reset_rebuilds_exactly_the_final_schema_and_drops_everything_else(bare_schema):
    from sqlalchemy import inspect

    from app.database import Base, init_db
    from app.reset_db import reset

    eng, schema = bare_schema
    await init_db(eng)
    Session = async_sessionmaker(eng, expire_on_commit=False)
    async with Session() as s:
        s.add(User(username="old-data", password_hash="h", password_salt="s"))
        await s.commit()
    async with eng.begin() as conn:  # leftovers from older versions of SOMA
        await conn.execute(text("CREATE TABLE messages (id int)"))
        await conn.execute(text("CREATE TYPE old_status AS ENUM ('a')"))

    await reset(eng, schema)

    async with eng.connect() as conn:
        tables = set(await conn.run_sync(lambda c: inspect(c).get_table_names()))
        stale_types = (await conn.execute(text(
            "select typname from pg_type t join pg_namespace n on n.oid = t.typnamespace "
            "where n.nspname = :s and typname = 'old_status'"), {"s": schema})).all()
    assert tables == set(Base.metadata.tables)  # exactly the models' tables: 'messages' is gone, nothing missing
    assert not stale_types
    async with Session() as s:
        assert (await s.execute(select(User))).scalars().all() == []  # data is gone too


async def test_stale_schema_is_reported_with_the_fix(bare_schema):
    from app.database import init_db

    eng, _ = bare_schema
    await init_db(eng)
    await init_db(eng)  # idempotent on an up-to-date database
    async with eng.begin() as conn:
        await conn.execute(text("ALTER TABLE users DROP COLUMN password_salt"))
    with pytest.raises(RuntimeError, match=r"users\.password_salt.*python -m app\.reset_db"):
        await init_db(eng)


async def test_whitelist_context_names_the_start_page(db):
    from app.runtime.context import list_whitelist_for_context

    user_id, _chat, _run = await _seed(db)
    async with db() as s:
        s.add(WhitelistEntry(user_id=user_id, name="Example Portal", pattern="https://app.example.com/portal/home"))
        await s.commit()
        text_ = await list_whitelist_for_context(s, user_id)
    assert "any page on these sites" in text_ and "START page" in text_ and "api" not in text_.lower()
    assert "- Example Portal (https://app.example.com/portal/home)" in text_


async def test_list_runs_shows_every_run_in_the_chat_including_parallel_ones(db):
    from app.models import PlanVersion
    from app.tools.system_tools import list_runs

    user_id, chat_id, first_run = await _seed(db, "first prompt")
    async with db() as s:
        second = Run(chat_id=chat_id, prompt="second prompt", status=RunStatus.running)
        finished = await s.get(Run, first_run)
        finished.status, finished.final_answer = RunStatus.completed, "all done"
        other_chat = Chat(user_id=user_id)
        s.add_all([second, other_chat])
        await s.flush()
        s.add(Run(chat_id=other_chat.id, prompt="belongs to another chat"))
        version = PlanVersion(run_id=second.id, version_index=1, reason="initial plan")
        s.add(version)
        await s.flush()
        for index, (description, status) in enumerate([("open the page", TaskStatus.completed), ("read the totals", TaskStatus.running)], 1):
            s.add(TaskRecord(run_id=second.id, plan_version_id=version.id, task_index=index, description=description,
                             depends_on=[], execution_mode="blocking", success_criteria="c", status=status))
        await s.commit()
        second_id = second.id

    async with db() as s:
        out = (await list_runs(s, chat_id, run_id=second_id)).output
        running_only = (await list_runs(s, chat_id, status="running")).output
    *lines, hint = out.splitlines()
    assert "get_task_info" in hint and "full answer" in hint  # SOMA is told where the full text lives
    assert len(lines) == 2 and "belongs to another chat" not in out
    assert "[completed]" in lines[0] and "answer: 'all done'" in lines[0]
    assert "[running] (this run)" in lines[1] and "tasks 1/2 done" in lines[1] and "working on: read the totals" in lines[1]
    assert running_only.count("prompt:") == 1 and "second prompt" in running_only


# ---- run tools and the summarizer ----------------------------------------------------------

async def _add_run(session, chat_id, prompt, status, answer=None, minutes_ago=0):
    run = Run(chat_id=chat_id, prompt=prompt, status=status, final_answer=answer,
              created_at=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago))
    session.add(run)
    await session.flush()
    return run


async def test_get_task_info_returns_the_full_answer_and_stays_inside_the_callers_data(db):
    from app.tools.system_tools import get_task_info

    user_id, chat_id, run_id = await _seed(db)
    async with db() as s:
        run = await s.get(Run, run_id)
        run.status, run.final_answer = RunStatus.completed, "full answer " + "x" * 500
        stranger = User(username="stranger", password_hash="h", password_salt="s")
        s.add(stranger)
        await s.flush()
        other_chat = Chat(user_id=stranger.id)
        s.add(other_chat)
        await s.flush()
        other_run = await _add_run(s, other_chat.id, "private prompt", RunStatus.completed, "private answer")
        await s.commit()
        other_run_id = other_run.id

    async with db() as s:
        mine = await get_task_info(s, run_id=run_id, user_id=user_id)
        assert mine.success and "full answer " + "x" * 500 in mine.output  # not shortened
        theirs = await get_task_info(s, run_id=other_run_id, user_id=user_id)
        assert not theirs.success and "private answer" not in (theirs.output + (theirs.error or ""))
        assert not (await get_task_info(s, user_id=user_id)).success  # neither id given


async def test_summarize_compacts_finished_runs_keeps_ids_and_leaves_running_ones_live(db):
    from app.runtime.context import COMPACTED_NOTE, assemble_chat_history, summarize_chat_history

    user_id, chat_id, first_run = await _seed(db, "first")
    long_answer = "detail " * 300
    async with db() as s:
        first = await s.get(Run, first_run)
        first.status, first.final_answer, first.created_at = RunStatus.completed, long_answer, datetime.now(timezone.utc) - timedelta(minutes=10)
        b = await _add_run(s, chat_id, "second", RunStatus.completed, long_answer, minutes_ago=5)
        c = await _add_run(s, chat_id, "third, still working", RunStatus.running, minutes_ago=2)
        d = await _add_run(s, chat_id, "fourth, finished after third began", RunStatus.completed, "short answer", minutes_ago=1)
        await s.commit()
        ids = {"a": first.id, "b": b.id, "c": c.id, "d": d.id}

    async with db() as s:
        chat = await s.get(Chat, chat_id)
        result = await summarize_chat_history(s, chat)
        history = await assemble_chat_history(s, chat)
    assert result["runs_summarized"] == 2  # only the runs that finished before the running one began
    assert result["used_tokens_after"] < result["used_tokens_before"]
    summary, since = history.split("(since summarizing)")
    assert f"run {ids['a']}" in summary and f"run {ids['b']}" in summary  # ids kept, so full detail stays reachable
    assert "detail detail" in summary and long_answer not in summary and "..." in summary  # short preview, not the whole answer
    assert COMPACTED_NOTE in summary and "get_task_info" in summary
    assert "third, still working" in since and "status: running" in since and "fourth, finished" in since  # still live

    async with db() as s:  # once the running run finishes, summarizing again picks everything up
        third = await s.get(Run, ids["c"])
        third.status, third.final_answer = RunStatus.completed, "done now"
        await s.commit()
        chat = await s.get(Chat, chat_id)
        again = await summarize_chat_history(s, chat)
        history = await assemble_chat_history(s, chat)
    assert again["runs_summarized"] == 4 and "(since summarizing)" not in history


async def test_drop_older_context_clears_the_summary_and_summarize_respects_the_cutoff(db):
    from app.runtime.context import assemble_chat_history, drop_older_context, summarize_chat_history

    user_id, chat_id, first_run = await _seed(db, "old prompt")
    async with db() as s:
        first = await s.get(Run, first_run)
        first.status, first.final_answer, first.created_at = RunStatus.completed, "old answer " * 200, datetime.now(timezone.utc) - timedelta(minutes=10)
        await s.commit()
        chat = await s.get(Chat, chat_id)
        await summarize_chat_history(s, chat)
        assert chat.is_summarized

        await drop_older_context(s, chat)
        assert not chat.is_summarized and chat.running_summary == ""
        assert "dropped" in await assemble_chat_history(s, chat)

        chat.context_cutoff_at = datetime.now(timezone.utc) - timedelta(minutes=5)  # as if dropped five minutes ago
        await _add_run(s, chat_id, "new prompt", RunStatus.completed, "new answer " * 200, minutes_ago=1)
        await s.commit()
        result = await summarize_chat_history(s, chat)
        history = await assemble_chat_history(s, chat)
    assert result["runs_summarized"] == 1 and "new prompt" in history and "old prompt" not in history


async def test_summarize_and_drop_endpoints(client):
    r = await client.post("/api/auth/register", json={"username": "summarizer", "password": "longenough1"})
    auth = {"Authorization": f"Bearer {r.json()['access_token']}"}
    chat_id = (await client.post("/api/chats", json={"title": "t"}, headers=auth)).json()["id"]

    summarized = await client.post(f"/api/chats/{chat_id}/summarize", headers=auth)
    assert summarized.status_code == 200 and summarized.json()["runs_summarized"] == 0  # nothing to compact yet
    assert summarized.json()["reason"] == "nothing_to_summarize"
    usage = (await client.get(f"/api/chats/{chat_id}/context-usage", headers=auth)).json()
    assert usage["is_summarized"] is False

    assert (await client.post(f"/api/chats/{chat_id}/drop-older-context", headers=auth)).status_code == 200
    assert (await client.get(f"/api/chats/{chat_id}/context-usage", headers=auth)).json()["has_dropped_older_context"] is True

    other = await client.post("/api/auth/register", json={"username": "someoneelse", "password": "longenough1"})
    intruder = {"Authorization": f"Bearer {other.json()['access_token']}"}
    assert (await client.post(f"/api/chats/{chat_id}/summarize", headers=intruder)).status_code == 404


async def test_chats_history_and_memories_are_private_to_their_owner(client, tmp_path, monkeypatch):
    from app.routers import memories as memories_router

    monkeypatch.setattr(memories_router.settings, "memories_dir", str(tmp_path / "memories"))

    async def register(name):
        r = await client.post("/api/auth/register", json={"username": name, "password": "longenough1"})
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    owner, other = await register("owner_a"), await register("intruder_b")
    chat_id = (await client.post("/api/chats", json={"title": "secret"}, headers=owner)).json()["id"]
    for path in ("", "/messages", "/context-usage", "/context-breakdown", "/stream"):
        assert (await client.get(f"/api/chats/{chat_id}{path}")).status_code == 401, path
    for path in ("", "/messages", "/context-usage", "/context-breakdown"):
        assert (await client.get(f"/api/chats/{chat_id}{path}", headers=other)).status_code == 404, path
    answer = {"task_id": 1, "kind": "confirmation", "approved": True}
    assert (await client.post(f"/api/chats/{chat_id}/respond", json=answer, headers=other)).status_code == 404
    assert (await client.get("/api/history/runs")).status_code == 401
    assert (await client.get("/api/history/search?q=a")).status_code == 401

    # Equal titles stay separate memories, and the text comes back for editing.
    ids = [(await client.post("/api/memories", json={"title": "a/b → c", "body": body}, headers=owner)).json()["id"]
           for body in ("first ✓", "second")]
    assert (await client.get(f"/api/memories/{ids[0]}", headers=owner)).json()["body"] == "first ✓"
    assert (await client.get(f"/api/memories/{ids[0]}", headers=other)).status_code == 404
    assert (await client.get("/api/memories/usage-hint", headers=owner)).json()["total_chars"] == 13

    from app.database import get_db
    from app.main import app
    from app.runtime.context import assemble_memories

    async for s in app.dependency_overrides[get_db]():
        mine, theirs = [(await client.get("/api/auth/me", headers=h)).json()["id"] for h in (owner, other)]
        directory = memories_router.settings.memories_dir
        assert "second" in await assemble_memories(s, directory, mine)
        assert "second" not in await assemble_memories(s, directory, theirs)


async def test_summarize_never_makes_the_history_bigger(db):
    from app.runtime.context import assemble_chat_history, estimate_tokens, summarize_chat_history

    user_id, chat_id, first_run = await _seed(db, "hi")
    async with db() as s:
        first = await s.get(Run, first_run)
        first.status, first.final_answer = RunStatus.completed, "hello"
        await s.commit()
        chat = await s.get(Chat, chat_id)
        before = estimate_tokens(await assemble_chat_history(s, chat))
        result = await summarize_chat_history(s, chat)
        assert result["runs_summarized"] == 0 and result["reason"] == "already_compact"
        assert chat.is_summarized is False  # nothing was written
        assert estimate_tokens(await assemble_chat_history(s, chat)) == before


# ---- skills and retrospects are written once per run, after it ends --------------------------

@pytest.fixture
def writers(no_side_effects, monkeypatch):
    """Counts end-of-run skill and retrospect writes."""
    engine = no_side_effects
    calls = {"skill": [], "retrospect": []}

    async def capture_skill(run_id, chat_id, prompt, answer, llm_config):
        calls["skill"].append(run_id)

    class FakeRetrospector:
        def __init__(self, *a, **k): ...

        async def write_retrospect(self, prompt, failures):
            calls["retrospect"].append((prompt, failures))
            return "lesson.md"

    monkeypatch.setattr(engine, "_capture_run_skill", capture_skill)
    monkeypatch.setattr(engine, "Retrospector", FakeRetrospector)
    engine._failure_notes.clear()
    return engine, calls


async def test_a_successful_run_writes_one_skill_and_no_retrospect(db, writers, monkeypatch):
    engine, calls = writers
    user_id, chat_id, run_id = await _seed(db)
    tasks = [{"id": i, "description": f"task {i}", "depends_on": [], "execution": "parallel", "success_criteria": "c"} for i in (1, 2, 3)]
    monkeypatch.setattr(engine, "Planner", _fake_planner(tasks, None))

    class Executor:
        def __init__(self, *a, **k): ...

        async def execute_task(self, **kw):
            return ExecutorOutcome(result="ok", tool_log=[], usage=USAGE)

    class Validator:
        def __init__(self, *a, **k): ...

        async def validate(self, *a, **k):
            return {"passed": True, "reason": "ok", "suggested_fix": ""}, USAGE

    monkeypatch.setattr(engine, "Executor", Executor)
    monkeypatch.setattr(engine, "Validator", Validator)
    await engine.run_prompt(run_id, user_id, chat_id)
    assert calls["skill"] == [run_id]  # once for the run, not once per task
    assert calls["retrospect"] == []


async def test_a_run_with_failed_tasks_writes_one_retrospect_covering_all_of_them(db, writers, monkeypatch):
    engine, calls = writers
    monkeypatch.setattr(engine.settings, "repair_tier1_retries", 0)
    monkeypatch.setattr(engine.settings, "repair_tier2_retries", 0)
    user_id, chat_id, run_id = await _seed(db, "do two hard things")
    tasks = [{"id": i, "description": f"hard task {i}", "depends_on": [], "execution": "parallel", "success_criteria": "c"} for i in (1, 2)]
    monkeypatch.setattr(engine, "Planner", _fake_planner(tasks, None))

    class Executor:
        def __init__(self, *a, **k): ...

        async def execute_task(self, **kw):
            return ExecutorOutcome(result="wrong", tool_log=[], usage=USAGE)

    class Validator:
        def __init__(self, *a, **k): ...

        async def validate(self, *a, **k):
            return {"passed": False, "reason": "not good enough", "suggested_fix": "try harder"}, USAGE

    class Repairer:
        def __init__(self, *a, **k): ...

        async def repair(self, *a, **k):
            return {"action": "retry", "guidance": "again", "subtasks": []}

    monkeypatch.setattr(engine, "Executor", Executor)
    monkeypatch.setattr(engine, "Validator", Validator)
    monkeypatch.setattr(engine, "Repairer", Repairer)
    await engine.run_prompt(run_id, user_id, chat_id)

    assert calls["skill"] == []
    (prompt, failures), = calls["retrospect"]  # one lesson for the run, not one per failed task
    assert prompt == "do two hard things"
    assert sorted(f["task"] for f in failures) == ["hard task 1", "hard task 2"]
    assert run_id not in engine._failure_notes  # cleaned up once the run is over


# ---- MCP management API ----------------------------------------------------------------------

FAKE_MCP = os.path.join(os.path.dirname(__file__), "fake_mcp_server.py")


@pytest.fixture
async def mcp_api(client, tmp_path):
    import sys

    from app.tools.mcp_client import mcp_manager
    from app.tools.registry import REGISTRY

    before = set(REGISTRY)
    mcp_manager.config_path = str(tmp_path / "mcp_servers.json")
    for table in (mcp_manager.configs, mcp_manager.status, mcp_manager.offered, mcp_manager.servers):
        table.clear()

    async def register(username):
        r = await client.post("/api/auth/register", json={"username": username, "password": "longenough1"})
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    admin = await register("theadmin")   # the first account created is the administrator
    member = await register("amember")
    body = lambda **extra: {"name": "fake", "command": sys.executable, "args": [FAKE_MCP], **extra}  # noqa: E731
    yield SimpleNamespace(admin=admin, member=member, body=body, config_file=mcp_manager.config_path)
    await mcp_manager.stop_all()
    for table in (mcp_manager.configs, mcp_manager.status, mcp_manager.offered, mcp_manager.servers):
        table.clear()
    assert set(REGISTRY) == before


async def test_everyone_can_look_but_only_the_admin_can_change_mcp_servers(client, mcp_api):
    assert (await client.get("/api/mcp", headers=mcp_api.admin)).json()["can_manage"] is True
    assert (await client.get("/api/mcp", headers=mcp_api.member)).json() == {"can_manage": False, "servers": []}
    for call in (client.post("/api/mcp", json=mcp_api.body(), headers=mcp_api.member),
                 client.post("/api/mcp/test", json=mcp_api.body(), headers=mcp_api.member),
                 client.delete("/api/mcp/fake", headers=mcp_api.member)):
        assert (await call).status_code == 403
    assert (await client.post("/api/mcp", json=mcp_api.body())).status_code == 401


async def test_adding_a_server_connects_it_lists_its_tools_and_never_returns_secrets(client, mcp_api):
    from app.tools.registry import REGISTRY

    res = await client.post("/api/mcp", json=mcp_api.body(env={"API_TOKEN": "s3cret"}), headers=mcp_api.admin)
    assert res.status_code == 200
    server = res.json()
    assert server["state"] == "connected" and server["error"] is None
    assert {"echo", "add", "boom"} <= {t["name"] for t in server["tools"]} and all(t["exposed"] for t in server["tools"])
    assert server["env_keys"] == ["API_TOKEN"] and "s3cret" not in res.text  # secrets stay on the server
    assert "fake__echo" in REGISTRY
    assert json.load(open(mcp_api.config_file))["mcpServers"]["fake"]["env"] == {"API_TOKEN": "s3cret"}  # persisted for the next start

    listed = (await client.get("/api/mcp", headers=mcp_api.member)).json()["servers"]
    assert [s["name"] for s in listed] == ["fake"] and "s3cret" not in json.dumps(listed)


async def test_re_saving_with_a_blank_secret_keeps_the_stored_one(client, mcp_api):
    await client.post("/api/mcp", json=mcp_api.body(env={"API_TOKEN": "s3cret"}), headers=mcp_api.admin)
    await client.post("/api/mcp", json=mcp_api.body(env={"API_TOKEN": ""}, timeout=60), headers=mcp_api.admin)
    saved = json.load(open(mcp_api.config_file))["mcpServers"]["fake"]
    assert saved["env"] == {"API_TOKEN": "s3cret"} and saved["timeout"] == 60


async def test_test_connection_shows_tools_or_the_reason_it_failed_without_saving(client, mcp_api):
    from app.tools.registry import REGISTRY

    ok = (await client.post("/api/mcp/test", json=mcp_api.body(), headers=mcp_api.admin)).json()
    assert ok["ok"] and "echo" in {t["name"] for t in ok["tools"]}
    bad = (await client.post("/api/mcp/test", json={"name": "x", "command": "definitely-not-a-real-command-xyz"}, headers=mcp_api.admin)).json()
    assert bad["ok"] is False and "not found" in bad["error"]
    assert not os.path.exists(mcp_api.config_file) and "fake__echo" not in REGISTRY  # a test changes nothing
    assert (await client.post("/api/mcp/test", json={"name": "bad name!", "command": "x"}, headers=mcp_api.admin)).status_code == 422


async def test_a_server_that_cannot_start_is_listed_with_its_error(client, mcp_api):
    res = await client.post("/api/mcp", json={"name": "ghost", "command": "definitely-not-a-real-command-xyz"}, headers=mcp_api.admin)
    assert res.status_code == 200 and res.json()["state"] == "failed" and "not found" in res.json()["error"]


async def test_the_tool_allow_list_controls_what_soma_can_see(client, mcp_api):
    from app.tools.registry import REGISTRY

    await client.post("/api/mcp", json=mcp_api.body(), headers=mcp_api.admin)
    narrowed = await client.patch("/api/mcp/fake", json={"tools": ["echo"]}, headers=mcp_api.admin)
    exposed = {t["name"] for t in narrowed.json()["tools"] if t["exposed"]}
    assert exposed == {"echo"} and {k for k in REGISTRY if k.startswith("fake__")} == {"fake__echo"}
    assert len(narrowed.json()["tools"]) > 1  # the others are still discoverable, just not exposed
    assert json.load(open(mcp_api.config_file))["mcpServers"]["fake"]["tools"] == ["echo"]

    everything = await client.patch("/api/mcp/fake", json={"tools": None}, headers=mcp_api.admin)
    assert all(t["exposed"] for t in everything.json()["tools"]) and "fake__add" in REGISTRY


async def test_disable_enable_restart_and_remove(client, mcp_api):
    from app.tools.registry import REGISTRY

    await client.post("/api/mcp", json=mcp_api.body(), headers=mcp_api.admin)
    off = (await client.patch("/api/mcp/fake", json={"enabled": False}, headers=mcp_api.admin)).json()
    assert off["state"] == "disabled" and "fake__echo" not in REGISTRY
    on = (await client.patch("/api/mcp/fake", json={"enabled": True}, headers=mcp_api.admin)).json()
    assert on["state"] == "connected" and "fake__echo" in REGISTRY
    assert (await client.post("/api/mcp/fake/restart", headers=mcp_api.admin)).json()["state"] == "connected"

    assert (await client.delete("/api/mcp/fake", headers=mcp_api.admin)).status_code == 200
    assert (await client.get("/api/mcp", headers=mcp_api.admin)).json()["servers"] == []
    assert "fake__echo" not in REGISTRY and json.load(open(mcp_api.config_file))["mcpServers"] == {}
    assert (await client.delete("/api/mcp/fake", headers=mcp_api.admin)).status_code == 404


async def test_context_text_returns_what_soma_carries_and_only_to_the_owner(client, db):
    r = await client.post("/api/auth/register", json={"username": "copier", "password": "longenough1"})
    owner = {"Authorization": f"Bearer {r.json()['access_token']}"}
    chat_id = (await client.post("/api/chats", json={"title": "t"}, headers=owner)).json()["id"]
    async with db() as s:
        for i in range(4):
            await _add_run(s, chat_id, f"question {i}", RunStatus.completed, "long answer " * 100, minutes_ago=10 - i)
        await s.commit()

    full = (await client.get(f"/api/chats/{chat_id}/context-text", headers=owner)).json()["text"]
    assert "question 0" in full and "long answer " * 100 in full
    await client.post(f"/api/chats/{chat_id}/summarize", headers=owner)
    compact = (await client.get(f"/api/chats/{chat_id}/context-text", headers=owner)).json()["text"]
    assert "question 0" in compact and len(compact) < len(full) and "list_runs" in compact  # what SOMA reads now, note included

    other = await client.post("/api/auth/register", json={"username": "nosy", "password": "longenough1"})
    stranger = {"Authorization": f"Bearer {other.json()['access_token']}"}
    assert (await client.get(f"/api/chats/{chat_id}/context-text", headers=stranger)).status_code == 404
    assert (await client.get(f"/api/chats/{chat_id}/context-text")).status_code == 401
