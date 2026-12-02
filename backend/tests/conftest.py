import os

import pytest

# Let a local, git-ignored backend/.env.test supply SOMA_TEST_DATABASE_URL to the DB tests.
_env = os.path.join(os.path.dirname(__file__), "..", ".env.test")
if os.path.exists(_env):
    with open(_env, encoding="utf-8") as f:
        for line in f:
            key, sep, value = line.strip().partition("=")
            if sep and key == "SOMA_TEST_DATABASE_URL":
                os.environ.setdefault(key, value)


@pytest.fixture(autouse=True)
def isolated_auth_state(tmp_path, monkeypatch):
    """Keep generated secrets out of the real data dir and start each test with clean rate limits."""
    from app import auth

    monkeypatch.setattr(auth.settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(auth, "_generated_secret", None)
    for throttle in (auth.login_failures_per_user, auth.login_failures_per_ip, auth.registrations_per_ip):
        throttle.clear()
