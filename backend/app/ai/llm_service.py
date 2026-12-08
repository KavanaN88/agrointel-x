"""Provider-independent LLM client. The key lives only in server settings and is never returned to a client.

Two wire formats: "anthropic" (Messages API) and "openai" (any OpenAI-compatible chat/completions endpoint).
Streaming is real provider streaming (SSE) only. If no key is set, `configured()` is False and callers must say so;
nothing here ever fabricates text."""
from __future__ import annotations

import json
from typing import Iterator, Optional

import httpx

from ..config import settings


class LLMError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def configured() -> bool:
    return bool(settings.llm_api_key and settings.llm_url and settings.llm_model)


def status() -> dict:
    """Safe to send to the browser: never includes the key or the URL."""
    return {"configured": configured(), "provider": settings.llm_provider if configured() else None,
            "model": settings.llm_model if configured() else None, "streaming": configured(),
            "vision": bool(configured() and settings.llm_vision)}


def _client() -> httpx.Client:             # tests replace this to inject a mock transport
    return httpx.Client(timeout=settings.llm_timeout)


def _headers() -> dict:
    if settings.llm_provider == "openai":
        return {"Authorization": f"Bearer {settings.llm_api_key}", "content-type": "application/json"}
    return {"x-api-key": settings.llm_api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"}


def _payload(system: str, messages: list[dict], stream: bool) -> dict:
    """messages: [{role: user|assistant, content: str, images?: [{mime, b64}]}] (images only honoured when vision is on)."""
    vision = bool(settings.llm_vision)
    out = []
    for m in messages:
        imgs = m.get("images") if vision else None
        if not imgs:
            out.append({"role": m["role"], "content": m["content"]})
            continue
        if settings.llm_provider == "openai":
            parts = [{"type": "text", "text": m["content"]}] + [{"type": "image_url", "image_url": {"url": f"data:{i['mime']};base64,{i['b64']}"}} for i in imgs]
        else:
            parts = [{"type": "image", "source": {"type": "base64", "media_type": i["mime"], "data": i["b64"]}} for i in imgs] + [{"type": "text", "text": m["content"]}]
        out.append({"role": m["role"], "content": parts})
    if settings.llm_provider == "openai":
        return {"model": settings.llm_model, "max_tokens": settings.llm_max_tokens, "stream": stream,
                "messages": [{"role": "system", "content": system}] + out}
    return {"model": settings.llm_model, "max_tokens": settings.llm_max_tokens, "stream": stream, "system": system, "messages": out}


def _fail(r: httpx.Response) -> LLMError:
    code = {401: "auth", 403: "auth", 429: "rate_limited"}.get(r.status_code, "provider_error")
    return LLMError(code, f"The language model returned HTTP {r.status_code}.")


def _text_of(data: dict) -> str:
    if settings.llm_provider == "openai":
        return (data["choices"][0]["message"]["content"] or "").strip()
    return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text").strip()


def complete(system: str, messages: list[dict]) -> str:
    if not configured():
        raise LLMError("not_configured", "No language model is configured.")
    try:
        with _client() as c:
            r = c.post(settings.llm_url, headers=_headers(), json=_payload(system, messages, False))
        if r.status_code >= 400:
            raise _fail(r)
        t = _text_of(r.json())
    except LLMError:
        raise
    except (httpx.TimeoutException,):
        raise LLMError("timeout", "The language model took too long to answer.")
    except Exception:
        raise LLMError("provider_error", "The language model could not be reached.")
    if not t:
        raise LLMError("empty", "The language model returned an empty answer.")
    return t


def parse_sse_line(line: str, provider: Optional[str] = None) -> Optional[str]:
    """One SSE line -> a text delta or None. Exposed for tests."""
    provider = provider or settings.llm_provider
    if not line.startswith("data:"):
        return None
    raw = line[5:].strip()
    if not raw or raw == "[DONE]":
        return None
    try:
        ev = json.loads(raw)
    except ValueError:
        return None
    if provider == "openai":
        ch = (ev.get("choices") or [{}])[0].get("delta") or {}
        return ch.get("content") or None
    if ev.get("type") == "content_block_delta":
        d = ev.get("delta") or {}
        return d.get("text") if d.get("type") == "text_delta" else None
    if ev.get("type") == "error":
        raise LLMError("provider_error", "The language model reported an error while streaming.")
    return None


def stream(system: str, messages: list[dict]) -> Iterator[str]:
    """Yields real text deltas as the provider sends them."""
    if not configured():
        raise LLMError("not_configured", "No language model is configured.")
    got = False
    try:
        with _client() as c:
            with c.stream("POST", settings.llm_url, headers=_headers(), json=_payload(system, messages, True)) as r:
                if r.status_code >= 400:
                    r.read()
                    raise _fail(r)
                for line in r.iter_lines():
                    d = parse_sse_line(line)
                    if d:
                        got = True
                        yield d
    except LLMError:
        raise
    except httpx.TimeoutException:
        raise LLMError("timeout", "The language model took too long to answer.")
    except Exception:
        raise LLMError("provider_error", "The language model could not be reached.")
    if not got:
        raise LLMError("empty", "The language model returned an empty answer.")
