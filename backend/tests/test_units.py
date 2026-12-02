"""Pure unit tests (no DB, no LLM, no network) for the small, load-bearing modules."""
import base64
import json
import zipfile

import pytest

from app import auth
from app.agents.json_compat import JSONExtractionError, extract_json_block, try_parse
from app.memory.bm25 import BM25Index, Doc, tokenize
from app.runtime.task_graph import CycleError, TaskGraph
from app.tools import read_tools, write_tools
from app.tools.base import WorkspacePathError, resolve_in_workspace
from app.tools.browser import dedup_key, domain_allowed, parse_whitelist_pattern


# ---- auth -----------------------------------------------------------------

def test_password_hash_roundtrip():
    h, salt = auth.hash_password("s3cret")
    assert auth.verify_password("s3cret", h, salt)
    assert not auth.verify_password("s3cret!", h, salt)
    assert auth.hash_password("s3cret")[1] != salt  # fresh salt each time


def test_token_roundtrip_tamper_and_expiry(monkeypatch):
    token = auth.create_token("user-1")
    assert auth.verify_token(token) == "user-1"

    body_b64, sig = token.split(".")
    forged_body = base64.urlsafe_b64encode(json.dumps({"uid": "admin", "exp": 9e12}).encode()).decode()
    assert auth.verify_token(f"{forged_body}.{sig}") is None
    assert auth.verify_token("no-dot") is None

    monkeypatch.setattr(auth.time, "time", lambda: 9e12)
    assert auth.verify_token(token) is None


def test_token_signed_with_other_secret_rejected(monkeypatch):
    token = auth.create_token("user-1")
    monkeypatch.setattr(auth.settings, "auth_secret_key", "a-different-secret")
    assert auth.verify_token(token) is None


def test_placeholder_secret_is_replaced_by_a_persisted_random_one(tmp_path):
    assert auth.settings.auth_secret_key in auth._PLACEHOLDER_SECRETS  # default config
    first = auth._secret()
    assert first not in auth._PLACEHOLDER_SECRETS and len(first) >= 32
    assert (tmp_path / "auth_secret").read_text().strip() == first
    auth._generated_secret = None  # simulate a restart: same secret is loaded back
    assert auth._secret() == first


def test_configured_secret_is_used_verbatim(monkeypatch, tmp_path):
    monkeypatch.setattr(auth.settings, "auth_secret_key", "my-real-secret")
    assert auth._secret() == "my-real-secret"
    assert not (tmp_path / "auth_secret").exists()


def test_throttle_window(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(auth.time, "monotonic", lambda: now[0])
    t = auth.Throttle(max_events=2, window=60)
    assert t.retry_after("k") == 0
    t.record("k"); t.record("k")
    assert 0 < t.retry_after("k") <= 61
    assert t.retry_after("other") == 0
    now[0] += 61
    assert t.retry_after("k") == 0
    t.record("k"); t.record("k"); t.reset("k")
    assert t.retry_after("k") == 0


def test_unknown_user_login_still_does_a_password_hash(monkeypatch):
    calls = []
    real = auth.hash_password
    monkeypatch.setattr(auth.hashlib, "pbkdf2_hmac", lambda *a, **k: calls.append(1) or b"x" * 32)
    auth._DUMMY_HASH = auth._DUMMY_SALT = None
    auth.dummy_verify("whatever")
    assert len(calls) == 2  # one to build the dummy hash, one to verify against it
    auth.dummy_verify("again")
    assert len(calls) == 3


# ---- task graph -----------------------------------------------------------

def _task(i, deps=(), **kw):
    return {"id": i, "description": f"t{i}", "depends_on": list(deps), "execution": "blocking", "success_criteria": "c", **kw}


def test_graph_rejects_cycles():
    with pytest.raises(CycleError):
        TaskGraph([_task(1, [2]), _task(2, [1])])


def test_graph_ready_order_and_skip_propagation():
    g = TaskGraph([_task(1), _task(2, [1]), _task(3, [2])])
    assert [t.id for t in g.ready_tasks()] == [1]
    g.tasks[1].status = "failed"
    assert g.ready_tasks() == []
    assert g.tasks[2].status == "skipped"
    g.ready_tasks()
    assert g.tasks[3].status == "skipped" and g.all_resolved()


def test_graph_split_rewires_dependents():
    g = TaskGraph([_task(1), _task(2, [1]), _task(3, [2])])
    new_ids = g.split_task(2, [{"description": "a", "success_criteria": "c"}, {"description": "b", "success_criteria": "c"}])
    assert g.tasks[2].status == "skipped"
    assert g.tasks[new_ids[0]].depends_on == [1]
    assert g.tasks[new_ids[1]].depends_on == [new_ids[0]]
    assert g.tasks[3].depends_on == [new_ids[1]]


# ---- json_compat ----------------------------------------------------------

def test_json_extraction_paths():
    assert try_parse('{"a": 1}') == {"a": 1}
    assert try_parse('sure:\n```json\n{"a": {"b": [1, 2]}}\n```') == {"a": {"b": [1, 2]}}
    assert try_parse('prefix {"a": {"b": 1}} suffix') == {"a": {"b": 1}}
    assert try_parse("not json at all") is None
    with pytest.raises(JSONExtractionError):
        extract_json_block("nothing here")


# ---- bm25 -----------------------------------------------------------------

def test_bm25_ranks_and_filters_by_tag():
    docs = [
        Doc("a", "deploy the website to production servers", ["ops"]),
        Doc("b", "bake a chocolate cake with frosting", ["food"]),
        Doc("c", "production database backup procedure", ["ops"]),
    ]
    idx = BM25Index(docs)
    assert idx.search("chocolate cake")[0][0].id == "b"
    assert {d.id for d, _ in idx.search("production")} == {"a", "c"}
    assert idx.search("production", tags=["food"]) == []
    assert idx.search("zzz") == []
    assert tokenize("Hello, World-42!") == ["hello", "world", "42"]


# ---- whitelist matching ---------------------------------------------------

def test_parse_and_dedup_key():
    assert parse_whitelist_pattern("https://Example.com:8443/api/") == ("https", "example.com", 8443, "/api")
    assert parse_whitelist_pattern("example.com") == (None, "example.com", None, "")
    assert dedup_key("EXAMPLE.com/") == dedup_key("example.com")


@pytest.mark.parametrize("url,pattern,expected", [
    ("https://example.com/x", "example.com", True),
    ("https://docs.example.com/x", "example.com", True),
    ("https://evil-example.com/x", "example.com", False),
    ("https://example.com.evil.io/x", "example.com", False),
    ("http://example.com/x", "https://example.com", False),
    ("https://example.com:9000/x", "example.com:8443", False),
    ("https://other.com", "example.com", False),
    # a path in an entry is the START page, not a restriction: the whole origin is allowed
    ("https://app.example.com/anything/else", "https://app.example.com/portal/home", True),
    ("https://app.example.com/", "https://app.example.com/portal/home", True),
    ("https://example.com/apiary", "example.com/api", True),
    ("http://app.example.com/portal/home", "https://app.example.com/portal/home", False),  # scheme still matters
    ("https://example.com/portal/home", "https://app.example.com/portal/home", False),
    ("https://app.example.com.evil.io/portal/home", "https://app.example.com/portal/home", False),
    ("https://app.example.com:8443/x", "https://app.example.com/portal/home", True),  # no port in the entry = any port
])
def test_domain_allowed(url, pattern, expected):
    assert domain_allowed(url, [pattern]) is expected


def test_render_tool_log_reads_as_markdown_not_json_and_dedups_browser_snapshots():
    from app.agents.prompt_format import render_tool_log

    log = [
        {"tool": "browser_read", "arguments": {"full": True}, "success": True, "output": "stale page dump"},
        {"tool": "read_file", "arguments": {"path": "a.txt"}, "success": True, "output": "hello"},
        {"tool": "browser_act", "arguments": {"action": "click"}, "success": True, "output": "Price — €5\nnaïve café 日本語"},
    ]
    out = render_tool_log(log)
    assert "€" in out and "日本語" in out and "\\u" not in out  # nothing lost, nothing escaped
    assert "[snapshot omitted" in out and "stale page dump" not in out  # the older browser_read is deduped...
    assert "Price — €5" in out                 # ...but the newest browser entry stays in full
    assert "{" not in out and "}" not in out   # markdown, not a JSON/dict dump


def test_to_markdown_is_lossless_for_nested_failure_history():
    from app.agents.prompt_format import to_markdown

    history = [{"attempt": 1, "tier": 1, "feedback": {"passed": False, "reason": "no café found", "suggested_fix": "retry"}}]
    out = to_markdown(history)
    for needle in ("attempt: 1", "passed: False", "no café found"):
        assert needle in out


# ---- file tools / workspace scoping --------------------------------------

def test_workspace_path_scoping(tmp_path):
    root = str(tmp_path)
    assert resolve_in_workspace(root, "a/b.txt").startswith(str(tmp_path.resolve()))
    assert resolve_in_workspace(root, "/abs/looks/absolute").startswith(str(tmp_path.resolve()))
    with pytest.raises(WorkspacePathError):
        resolve_in_workspace(root, "../outside")
    with pytest.raises(WorkspacePathError):
        resolve_in_workspace(root, "a/../../outside")


def test_file_tools_roundtrip_and_escape(tmp_path):
    root = str(tmp_path)
    assert write_tools.write_file(root, "d/f.txt", "hello\nworld\n").success
    assert write_tools.write_file(root, "d/f.txt", "more\n", mode="append").success
    assert read_tools.read_file(root, "d/f.txt").output == "hello\nworld\nmore\n"
    assert read_tools.read_file(root, "d/f.txt", start_line=2, end_line=2).output == "world\n"
    assert not write_tools.write_file(root, "../evil.txt", "x").success
    assert not write_tools.delete_file(root, "d").success  # directories are refused
    assert write_tools.delete_file(root, "d/f.txt").success
    assert not (tmp_path.parent / "evil.txt").exists()


def test_extract_archive_blocks_zip_slip(tmp_path):
    root = str(tmp_path)
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../escaped.txt", "pwned")
    res = write_tools.extract_archive(root, "evil.zip", "out")
    assert not res.success and "escapes" in res.error
    assert not (tmp_path.parent / "escaped.txt").exists()


def test_extract_archive_size_limit(tmp_path, monkeypatch):
    root = str(tmp_path)
    with zipfile.ZipFile(tmp_path / "big.zip", "w") as zf:
        zf.writestr("a.txt", "x" * 100)
    monkeypatch.setattr(write_tools, "MAX_EXTRACTED_BYTES", 10)
    res = write_tools.extract_archive(root, "big.zip", "out")
    assert not res.success and "zip-bomb" in res.error


def test_archive_roundtrip(tmp_path):
    root = str(tmp_path)
    write_tools.write_file(root, "src/a.txt", "A")
    assert write_tools.create_archive(root, ["src"], "packed.zip").success
    assert write_tools.extract_archive(root, "packed.zip", "unpacked").success
    assert read_tools.read_file(root, "unpacked/src/a.txt").output == "A"
