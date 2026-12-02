"""Keeps every prompt inside the model's real context window. The token estimate is deliberately high,
and for a local Ollama server the window it actually loaded the model with is used when it's smaller
than SOMA_CONTEXT_TOKEN_LIMIT (an over-long prompt is otherwise cut from the start, or rejected)."""
import time
from dataclasses import dataclass, field

import httpx

from app.config import get_settings

_detected: dict[tuple[str, str], tuple[float, int | None]] = {}


@dataclass
class PromptCap:
    """Carried by one run's LLM config: once the server rejects a prompt as too long, every later
    call in that run (retries, the Validator, a replan) stays under that size. Other runs, and the
    runs after this one, aren't affected, so it applies only where it was actually needed."""
    tokens: dict[str, int] = field(default_factory=dict)  # per model: role models can differ

    def lower(self, model: str, rejected_tokens: int) -> None:
        cap = int(rejected_tokens * 0.7)
        self.tokens[model] = min(cap, self.tokens.get(model, cap))


def estimate_tokens(text: str) -> int:
    """About 3 ASCII characters per token (real text is nearer 4) and 2 tokens per non-ASCII character."""
    ascii_chars = len(text.encode("ascii", "ignore"))
    return ascii_chars // 3 + (len(text) - ascii_chars) * 2 + 1


async def _ollama_context_length(base_url: str, model: str) -> int | None:
    """The context length Ollama loaded `model` with (from /api/ps); None if it isn't loaded or this isn't Ollama."""
    key = (base_url, model)
    hit = _detected.get(key)
    if hit and time.monotonic() - hit[0] < (60 if hit[1] else 10):
        return hit[1]
    root = base_url.rstrip("/")
    root = root[:-3] if root.endswith("/v1") else root
    found = None
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=2) as client:
            resp = await client.get(f"{root}/api/ps")
            wanted = {model, model if ":" in model else f"{model}:latest"}  # Ollama lists "llama3" as "llama3:latest"
            for m in resp.json().get("models", []):
                if wanted & {m.get("name"), m.get("model")} and m.get("context_length"):
                    found = int(m["context_length"])
    except Exception:
        found = None
    _detected[key] = (time.monotonic(), found)
    return found


async def context_window(config) -> int:
    window = get_settings().context_token_limit
    if config.backend != "azure_openai":
        detected = await _ollama_context_length(config.base_url, config.model)
        if detected:
            window = min(window, detected)
    return window



def input_budget(window: int, max_tokens: int) -> int:
    """Tokens a prompt may use: the window minus room for the reply, with a margin for the chat template."""
    reserve = min(max_tokens, window // 4)
    return max(int((window - reserve) * 0.95) - 256, 256)
