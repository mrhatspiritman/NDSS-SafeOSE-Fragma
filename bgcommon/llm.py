"""One small interface over the language models the agents use.

    text, model = complete(system, user, json_mode=False)

Provider is chosen per agent by environment variables:
  LLM_PROVIDER  mock | ollama | anthropic     (default: mock)
  LLM_MODEL     model name for that provider (defaults below)
  OLLAMA_URL    default http://localhost:11434

`mock` needs no network or keys and returns deterministic text, so the whole
system (and the evaluation) is reproducible offline. Every agent treats model
output as untrusted: callers validate it and fall back to rules if it is wrong.

OpenAI is used only by the alternate credit agent, through LangChain, so that a
second framework is represented (agents/credit_alt).
"""

from __future__ import annotations

import json
import os

import httpx

DEFAULT_MODELS = {"ollama": "llama3.2", "anthropic": "claude-opus-5-5", "mock": "mock"}


class LLMError(Exception):
    pass


def provider() -> str:
    return os.environ.get("LLM_PROVIDER", "mock").lower()


def model_name() -> str:
    p = provider()
    return os.environ.get("LLM_MODEL") or DEFAULT_MODELS.get(p, "mock")  # empty string = default


def describe() -> str | None:
    """Value for result provenance.model (None when no model is involved)."""
    return None if provider() == "mock" else f"{provider()}/{model_name()}"


def _ollama(system: str, user: str, json_mode: bool, timeout_s: float) -> str:
    url = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/") + "/api/chat"
    body = {
        "model": model_name(),
        "stream": False,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "options": {"temperature": 0, "seed": 7},
    }
    if json_mode:
        body["format"] = "json"
    try:
        r = httpx.post(url, json=body, timeout=timeout_s)
        r.raise_for_status()
        return r.json()["message"]["content"]
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise LLMError(f"ollama: {type(exc).__name__}: {exc}") from exc


def _anthropic(system: str, user: str, json_mode: bool, timeout_s: float) -> str:
    import anthropic  # imported lazily: only needed when this provider is selected

    client = anthropic.Anthropic(timeout=timeout_s, max_retries=1)
    if json_mode:
        system += "\nRespond with a single JSON object and nothing else."
    try:
        response = client.beta.messages.create(
            model=model_name(),
            max_tokens=2000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.APIStatusError as exc:
        raise LLMError(f"anthropic: HTTP {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError(f"anthropic: connection error: {exc}") from exc
    if response.stop_reason == "refusal":
        raise LLMError("anthropic: model declined the request")
    return "".join(b.text for b in response.content if b.type == "text")


def _mock(system: str, user: str, json_mode: bool) -> str:
    # Deterministic stand-in: the caller's rule-based fallback produces the real answer.
    return "{}" if json_mode else ""


def complete(system: str, user: str, *, json_mode: bool = False, timeout_s: float = 90.0) -> tuple[str, str | None]:
    p = provider()
    if p == "mock":
        return _mock(system, user, json_mode), None
    if p == "ollama":
        return _ollama(system, user, json_mode, timeout_s), describe()
    if p == "anthropic":
        return _anthropic(system, user, json_mode, timeout_s), describe()
    raise LLMError(f"unknown LLM_PROVIDER {p!r}")


def complete_json(system: str, user: str, **kw) -> tuple[dict, str | None]:
    text, model = complete(system, user, json_mode=True, **kw)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise LLMError(f"model did not return JSON: {text[:120]!r}")
    try:
        return json.loads(text[start:end + 1]), model
    except ValueError as exc:
        raise LLMError(f"model returned invalid JSON: {exc}") from exc
