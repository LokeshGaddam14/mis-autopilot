import re
from collections.abc import Callable

import httpx

from app.config import settings

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


class LLMError(Exception):
    """Permanent failure (bad key, bad request). Do not retry."""


class LLMTransient(Exception):
    """Temporary failure (rate limit, timeout, 5xx, garbled JSON). Safe to retry."""


LLMCall = Callable[[str, str], str]


def call_groq(system: str, user: str, max_tokens: int = 200) -> str:
    if not settings.groq_api_key:
        raise LLMError("GROQ_API_KEY is not set")
    try:
        resp = httpx.post(
            GROQ_URL,
            headers={"Authorization": f"Bearer {settings.groq_api_key}"},
            json={
                "model": settings.groq_model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
            },
            timeout=settings.llm_timeout_seconds,
        )
    except (httpx.TimeoutException, httpx.TransportError) as e:
        raise LLMTransient(str(e)) from e
    if resp.status_code == 429 or resp.status_code >= 500:
        raise LLMTransient(f"Groq returned {resp.status_code}")
    if resp.status_code == 400 and "json_validate_failed" in resp.text:
        raise LLMTransient("Groq could not produce valid JSON")
    if resp.status_code >= 400:
        raise LLMError(f"Groq returned {resp.status_code}: {resp.text[:200]}")
    return resp.json()["choices"][0]["message"]["content"]


_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


def extract_json(raw: str) -> str:
    """Strip reasoning blocks and code fences some models add around the JSON."""
    cleaned = _THINK_RE.sub("", raw or "")
    m = _JSON_RE.search(cleaned)
    return m.group(0) if m else cleaned
