"""Password hashing, signed login tokens, and in-process rate limits for register and login."""
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time

from app.config import get_settings

settings = get_settings()
logger = logging.getLogger("soma.auth")
PBKDF2_ITERATIONS = 390_000

# Values that ship in config.py / .env.example — never trusted as a real secret.
_PLACEHOLDER_SECRETS = {"", "change-me", "change-me-in-production"}
_generated_secret: str | None = None


def _secret() -> str:
    """The configured secret, or — if it's still a placeholder — a random one persisted
    under data_dir so tokens can't be forged with a publicly known key and still
    survive restarts."""
    global _generated_secret
    if settings.auth_secret_key not in _PLACEHOLDER_SECRETS:
        return settings.auth_secret_key
    if _generated_secret is None:
        path = os.path.join(settings.data_dir, "auth_secret")
        try:
            with open(path, encoding="utf-8") as f:
                _generated_secret = f.read().strip()
        except FileNotFoundError:
            _generated_secret = ""
        if not _generated_secret:
            _generated_secret = secrets.token_urlsafe(48)
            os.makedirs(settings.data_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(_generated_secret)
            logger.warning("SOMA_AUTH_SECRET_KEY is unset/placeholder; generated a random one at %s", path)
    return _generated_secret


class Throttle:
    """In-process sliding-window limiter: at most `max_events` per key per `window` seconds.

    Per-process state, like the run registries in engine.py — fine for a single worker."""

    def __init__(self, max_events: int, window: float) -> None:
        self.max_events, self.window = max_events, window
        self._events: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        cutoff = time.monotonic() - self.window
        events = [t for t in self._events.get(key, []) if t > cutoff]
        if events:
            self._events[key] = events
        else:
            self._events.pop(key, None)
        return events

    def retry_after(self, *keys: str) -> int:
        """Seconds until the caller may try again, or 0 if not currently limited."""
        wait = 0.0
        for key in keys:
            events = self._recent(key)
            if len(events) >= self.max_events:
                wait = max(wait, events[0] + self.window - time.monotonic())
        return int(wait) + 1 if wait > 0 else 0

    def record(self, *keys: str) -> None:
        now = time.monotonic()
        for key in keys:
            self._events.setdefault(key, []).append(now)

    def reset(self, *keys: str) -> None:
        for key in keys:
            self._events.pop(key, None)

    def clear(self) -> None:
        self._events.clear()


login_failures_per_user = Throttle(max_events=5, window=300)    # keyed ip|username
login_failures_per_ip = Throttle(max_events=30, window=300)
registrations_per_ip = Throttle(max_events=10, window=600)

# Verified against when a username doesn't exist, so login takes the same time either way.
_DUMMY_HASH, _DUMMY_SALT = None, None


def dummy_verify(password: str) -> None:
    global _DUMMY_HASH, _DUMMY_SALT
    if _DUMMY_HASH is None:
        _DUMMY_HASH, _DUMMY_SALT = hash_password(secrets.token_urlsafe(16))
    verify_password(password, _DUMMY_HASH, _DUMMY_SALT)


def hash_password(password: str) -> tuple[str, str]:
    salt = base64.b64encode(os.urandom(16)).decode()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return base64.b64encode(digest).decode(), salt


def verify_password(password: str, hash_: str, salt: str) -> bool:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return hmac.compare_digest(base64.b64encode(digest).decode(), hash_)


def _sign(payload: str) -> str:
    sig = hmac.new(_secret().encode(), payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).decode()


def create_token(user_id: str) -> str:
    body = json.dumps({"uid": user_id, "exp": time.time() + settings.auth_token_ttl_seconds})
    body_b64 = base64.urlsafe_b64encode(body.encode()).decode()
    return f"{body_b64}.{_sign(body_b64)}"


def verify_token(token: str) -> str | None:
    try:
        body_b64, sig = token.split(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(_sign(body_b64), sig):
        return None
    body = json.loads(base64.urlsafe_b64decode(body_b64.encode()))
    if body["exp"] < time.time():
        return None
    return body["uid"]
