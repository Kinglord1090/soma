"""OpenAI-compatible chat client (Ollama, vLLM or any compatible server, or Azure) with JSON repair and streaming.
A prompt over the model's context window is never sent (see token_budget.py)."""
import asyncio
import json
import logging
from dataclasses import dataclass

import httpx

from app.agents.json_compat import try_parse
from app.agents.llm_config import ResolvedLLMConfig, _from_env
from app.agents.schema_utils import make_strict
from app.agents.token_budget import context_window, estimate_tokens, input_budget

logger = logging.getLogger("soma.llm")


class LLMError(Exception):
    pass


class ContextOverflowError(LLMError):
    """The prompt doesn't fit the model's context window. Retrying the same prompt can't help."""


# How servers report a prompt over the context window. Ollama's qwen3.8 renderer answers an
# over-long prompt with "no user query found in messages".
_OVERFLOW_MARKERS = (
    "no user query found in messages", "context length", "context_length_exceeded", "maximum context length",
    "prompt is too long", "too many tokens", "exceeds the context", "input length",
)


@dataclass
class LLMResponse:
    content: str
    prompt_tokens: int
    completion_tokens: int


class LLMClient:
    def __init__(self, config: ResolvedLLMConfig | None = None) -> None:
        self.config = config or _from_env()

    def _endpoint_and_headers(self) -> tuple[str, dict]:
        c = self.config
        base = c.base_url.rstrip("/")
        if c.backend == "azure_openai":
            url = f"{base}/openai/v1/chat/completions"
            headers = {"api-key": c.api_key}
        else:
            url = f"{base}/chat/completions"
            headers = {"Authorization": f"Bearer {c.api_key}"} if c.api_key else {}
        return url, headers

    def _response_format_and_prompt(self, system_prompt: str, json_schema: dict) -> tuple[dict | None, str]:
        c = self.config
        if c.json_strict_schema:
            strict_schema = make_strict(json_schema)
            return {"type": "json_schema", "json_schema": {"name": "response", "strict": True, "schema": strict_schema}}, system_prompt
        if c.json_mode:
            hint = f"\n\nRespond with a single JSON object matching this schema exactly:\n{json.dumps(json_schema)}"
            return {"type": "json_object"}, system_prompt + hint
        hint = f"\n\nRespond with ONLY a single JSON object, no other text, matching this schema exactly:\n{json.dumps(json_schema)}"
        return None, system_prompt + hint

    async def input_budget(self) -> int:
        budget = input_budget(await context_window(self.config), self.config.max_tokens)
        cap = self.config.prompt_cap.tokens.get(self.config.model) if self.config.prompt_cap else None
        return min(budget, cap) if cap else budget

    async def _check_fits(self, *texts: str) -> None:
        """Never sends a prompt over the window: the server would reject it or silently cut its start."""
        budget = await self.input_budget()
        size = sum(estimate_tokens(t) for t in texts)
        if size > budget:
            raise ContextOverflowError(
                f"prompt is about {size} tokens, over this model's input budget of {budget} "
                f"(its context window minus room for the reply), so it was not sent"
            )

    async def _post_chat_recording_overflow(self, url, headers, body, system_prompt, user_prompt, on_event=None) -> dict:
        try:
            return await self._post_chat(url, headers, body, on_event=on_event)
        except ContextOverflowError:
            if self.config.prompt_cap is not None:
                self.config.prompt_cap.lower(self.config.model, estimate_tokens(system_prompt) + estimate_tokens(user_prompt))
            raise

    async def _post_chat(self, url: str, headers: dict, body: dict, on_event=None) -> dict:
        last_exc: Exception | None = None
        async with httpx.AsyncClient(trust_env=False, timeout=self.config.timeout) as client:
            for attempt in range(1, self.config.retries + 1):
                try:
                    resp = await client.post(url, headers=headers, json=body)
                    if resp.status_code >= 400:
                        detail = resp.text[:2000]
                        logger.warning("LLM call to %s got %s: %s", url, resp.status_code, detail)
                        if any(m in detail.lower() for m in _OVERFLOW_MARKERS):
                            raise ContextOverflowError(f"{resp.status_code} from {url}: {detail}")
                        if on_event:
                            await on_event("log", {"message": f"LLM call got {resp.status_code}, retrying..."})
                        raise LLMError(f"{resp.status_code} from {url}: {detail}")
                    try:
                        return resp.json()
                    except json.JSONDecodeError as decode_exc:
                        detail = resp.text[:500]
                        logger.warning("LLM call to %s returned non-JSON body: %s", url, detail)
                        if on_event:
                            await on_event("log", {"message": "LLM call got a malformed response, retrying..."})
                        raise LLMError(f"non-JSON response body from {url}: {detail}") from decode_exc
                except (httpx.HTTPStatusError, httpx.RequestError, LLMError) as exc:
                    if isinstance(exc, ContextOverflowError):
                        raise
                    last_exc = exc
                    if attempt < self.config.retries:
                        logger.warning("LLM call attempt %s/%s failed: %s", attempt, self.config.retries, exc)
                        if on_event:
                            await on_event("log", {"message": f"LLM call attempt {attempt}/{self.config.retries} failed, retrying in a moment..."})
                        await asyncio.sleep(min(2 ** attempt, 10))
        raise LLMError(f"LLM call failed after {self.config.retries} attempts: {last_exc}")

    async def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict,
        temperature: float | None = None,
        on_event=None,
    ) -> tuple[dict, LLMResponse]:
        c = self.config
        url, headers = self._endpoint_and_headers()
        response_format, system_prompt = self._response_format_and_prompt(system_prompt, json_schema)
        await self._check_fits(system_prompt, user_prompt)
        body = {
            "model": c.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if response_format is not None:
            body["response_format"] = response_format
        if c.supports_temperature:
            body["temperature"] = temperature if temperature is not None else c.temperature
        if c.use_max_completion_tokens:
            body["max_completion_tokens"] = c.max_tokens
        else:
            body["max_tokens"] = c.max_tokens

        data = await self._post_chat_recording_overflow(url, headers, body, system_prompt, user_prompt, on_event)
        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        prompt_tokens = usage.get("prompt_tokens", 0)
        completion_tokens = usage.get("completion_tokens", 0)

        parsed = try_parse(content)
        if parsed is not None:
            return parsed, LLMResponse(content=content, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)

        logger.warning("LLM response was not valid JSON, attempting repair")
        repair_system_prompt = system_prompt
        raw = content
        for attempt in range(1, c.json_repair_attempts + 1):
            if on_event:
                await on_event("log", {"message": f"model output wasn't valid JSON, requesting a fix ({attempt}/{c.json_repair_attempts})..."})
            await self._check_fits(repair_system_prompt, user_prompt, raw)
            repair_body = {
                "model": c.model,
                "messages": [
                    {"role": "system", "content": repair_system_prompt},
                    {"role": "user", "content": user_prompt},
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": "That was not valid JSON. Return ONLY the corrected valid JSON object, with no markdown fences and no commentary."},
                ],
            }
            if response_format is not None:
                repair_body["response_format"] = response_format
            if c.supports_temperature:
                repair_body["temperature"] = temperature if temperature is not None else c.temperature
            if c.use_max_completion_tokens:
                repair_body["max_completion_tokens"] = c.max_tokens
            else:
                repair_body["max_tokens"] = c.max_tokens

            data = await self._post_chat(url, headers, repair_body, on_event=on_event)
            raw = data["choices"][0]["message"]["content"]
            repair_usage = data.get("usage", {})
            prompt_tokens += repair_usage.get("prompt_tokens", 0)
            completion_tokens += repair_usage.get("completion_tokens", 0)

            parsed = try_parse(raw)
            if parsed is not None:
                return parsed, LLMResponse(content=raw, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
            logger.warning("JSON repair attempt %s/%s failed", attempt, c.json_repair_attempts)

        raise LLMError("model output could not be parsed as JSON, even after repair attempts")

    async def stream_text(self, system_prompt: str, user_prompt: str, on_token=None) -> str:
        c = self.config
        await self._check_fits(system_prompt, user_prompt)
        url, headers = self._endpoint_and_headers()
        base_body = {
            "model": c.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if c.supports_temperature:
            base_body["temperature"] = c.temperature
        if c.use_max_completion_tokens:
            base_body["max_completion_tokens"] = c.max_tokens
        else:
            base_body["max_tokens"] = c.max_tokens

        try:
            return await self._stream_text_attempt(url, headers, {**base_body, "stream": True}, on_token)
        except Exception:
            logger.warning("streaming completion failed or unsupported by this backend, falling back to non-streamed", exc_info=True)

        async with httpx.AsyncClient(trust_env=False, timeout=self.config.timeout) as client:
            resp = await client.post(url, headers=headers, json=base_body)
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"]
        if on_token:
            await on_token(text)
        return text

    async def _stream_text_attempt(self, url: str, headers: dict, body: dict, on_token) -> str:
        chunks: list[str] = []
        async with httpx.AsyncClient(trust_env=False, timeout=self.config.timeout) as client:
            async with client.stream("POST", url, headers=headers, json=body) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[len("data:"):].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        delta = json.loads(payload)["choices"][0]["delta"].get("content")
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue
                    if delta:
                        chunks.append(delta)
                        if on_token:
                            await on_token(delta)
        text = "".join(chunks)
        if not text:
            raise LLMError("streaming response produced no content")
        return text
