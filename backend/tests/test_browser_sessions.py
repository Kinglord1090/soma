"""Concurrent runs in one chat must not drive the same browser page."""
import pytest

from app.tools import browser


@pytest.fixture(autouse=True)
def clean_leases():
    browser._shared_session_owner.clear()
    yield
    browser._shared_session_owner.clear()


def test_first_run_owns_the_chats_shared_session_later_concurrent_runs_get_private_ones():
    assert browser.lease_session("chat", "run-a") == "chat"
    assert browser.lease_session("chat", "run-a") == "chat"  # the same run keeps getting it
    assert browser.lease_session("chat", "run-b") == "chat:run-b"
    assert browser.lease_session("chat", "run-c") == "chat:run-c"
    assert browser.lease_session("other-chat", "run-b") == "other-chat"  # leases are per chat


async def test_releasing_the_owner_lets_the_next_run_reuse_the_shared_session():
    browser.lease_session("chat", "run-a")
    await browser.release_run("chat", "run-a")
    assert browser.lease_session("chat", "run-b") == "chat"


async def test_releasing_a_private_run_leaves_the_owner_alone():
    browser.lease_session("chat", "run-a")
    browser.lease_session("chat", "run-b")
    await browser.release_run("chat", "run-b")
    assert browser.lease_session("chat", "run-a") == "chat"
    assert browser.lease_session("chat", "run-c") == "chat:run-c"
