"""Pulls JSON out of model replies that wrap it in prose or code fences."""
import json
import re
from typing import Any


class JSONExtractionError(Exception):
    pass


def extract_json_block(text: str) -> str:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)

    start_chars = "{["
    for i, ch in enumerate(text):
        if ch in start_chars:
            close = "}" if ch == "{" else "]"
            depth = 0
            for j in range(i, len(text)):
                if text[j] == ch:
                    depth += 1
                elif text[j] == close:
                    depth -= 1
                    if depth == 0:
                        return text[i : j + 1]
            break
    raise JSONExtractionError("No balanced JSON block found in model output")


def try_parse(text: str) -> dict[str, Any] | None:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        return json.loads(extract_json_block(text))
    except (JSONExtractionError, json.JSONDecodeError):
        return None
