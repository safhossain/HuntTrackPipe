"""Structured output clients for posting extraction and application Q&A.

Haiku 5.5: adaptive thinking is on by default, so ``output_config.effort`` is
set low; ``temperature`` / ``top_p`` / ``top_k`` must not be sent.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Any

from ..config import ModelProvider, Settings, TaskName, api_key

CHARS_PER_TOKEN = 3.5
log = logging.getLogger("htp.llm")
_CLAUDE_KEY = "ANTHROPIC_API_KEY"
_OPENAI_KEY = "OPENAI_API_KEY"
_CREDIT_PREFIX = {_CLAUDE_KEY: "claude", _OPENAI_KEY: "openai"}
_credit_lock = Lock()
_unsaved_credit: dict[Path, bool] = {}


class LLMError(RuntimeError):
    pass


@dataclass
class LLMResult:
    model: str
    output: dict[str, Any]
    usage: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    sources: list[dict[str, str]] = field(default_factory=list)
    web_search_used: bool = False
    fallback_reason: str | None = None


def estimate_tokens(*texts: str) -> int:
    return int(sum(len(t) for t in texts) / CHARS_PER_TOKEN)


def _credit_marker(cfg: Settings, key_name: str, key: str) -> Path:
    fingerprint = sha256(key.encode("utf-8")).hexdigest()
    return cfg.applications_abs / ".htp_state" / f"{_CREDIT_PREFIX[key_name]}-low-credit-{fingerprint}"


def claude_credit_low(cfg: Settings) -> bool:
    return _credit_low(cfg, _CLAUDE_KEY)


def openai_credit_low(cfg: Settings) -> bool:
    return _credit_low(cfg, _OPENAI_KEY)


def _credit_low(cfg: Settings, key_name: str) -> bool:
    """Return the last observed low-credit state for the active API key."""
    key = os.environ.get(key_name)
    if not key:
        return False
    marker = _credit_marker(cfg, key_name, key)
    with _credit_lock:
        if marker in _unsaved_credit:
            return _unsaved_credit[marker]
        try:
            return marker.is_file()
        except OSError:
            return False


def _record_credit(marker: Path, *, low: bool) -> None:
    # Exclusive creation and removal avoid read/modify/write races with the CLI.
    with _credit_lock:
        try:
            if low:
                marker.parent.mkdir(parents=True, exist_ok=True)
                try:
                    marker.touch(exist_ok=False)
                except FileExistsError:
                    if marker.is_dir():
                        raise
            else:
                marker.unlink(missing_ok=True)
        except OSError as exc:
            _unsaved_credit[marker] = low
            log.warning("Could not persist provider credit status: %s", exc.strerror or type(exc).__name__)
        else:
            _unsaved_credit.pop(marker, None)


def _is_claude_low_credit_error(exc: Exception) -> bool:
    if getattr(exc, "status_code", None) != 400:
        return False
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        body = body.get("error", body)
        if isinstance(body, dict):
            body = body.get("message")
    return isinstance(body, str) and "credit balance is too low" in body.casefold()


class ClaudeClient:
    def __init__(self, cfg: Settings, key: str | None = None):
        import anthropic  # lazy: keeps CLI start-up fast when --no-llm

        self.cfg = cfg.llm
        key = key or api_key(_CLAUDE_KEY)
        self._credit_marker = _credit_marker(cfg, _CLAUDE_KEY, key)
        self._client = anthropic.Anthropic(api_key=key)

    def structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> LLMResult:
        warnings: list[str] = []
        est = estimate_tokens(system, user, json.dumps(schema))
        if est > self.cfg.token_warn:
            warnings.append(f"Estimated {est} input tokens exceeds warn threshold {self.cfg.token_warn}.")

        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens or self.cfg.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {
                "format": {"type": "json_schema", "schema": schema},
                "effort": self.cfg.effort,
            },
        }

        last_err: str | None = None
        t0 = time.perf_counter()
        for attempt in range(2):
            try:
                msg = self._client.messages.create(**kwargs)
            except Exception as exc:  # transport / API error -> one retry
                if _is_claude_low_credit_error(exc):
                    _record_credit(self._credit_marker, low=True)
                last_err = f"{type(exc).__name__}: {exc}"
                log.warning("llm attempt %d failed: %s", attempt + 1, last_err)
                continue
            _record_credit(self._credit_marker, low=False)
            text = "".join(getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text")
            if not text:
                last_err = f"No text block (stop_reason={getattr(msg, 'stop_reason', None)})"
                log.warning("llm attempt %d: %s", attempt + 1, last_err)
                continue
            try:
                output = json.loads(text)
            except json.JSONDecodeError as exc:
                last_err = f"Invalid JSON from model: {exc}"
                log.warning("llm attempt %d: %s", attempt + 1, last_err)
                continue
            usage = getattr(msg, "usage", None)
            result = LLMResult(
                model=getattr(msg, "model", model),
                output=output,
                usage={
                    "input_tokens": getattr(usage, "input_tokens", None),
                    "output_tokens": getattr(usage, "output_tokens", None),
                },
                warnings=warnings,
            )
            log.info(
                "llm ok model=%s est_in=%d in=%s out=%s attempt=%d %.1fs",
                result.model, est, result.usage["input_tokens"], result.usage["output_tokens"], attempt + 1, time.perf_counter() - t0,
            )
            return result
        raise LLMError(f"LLM call failed: {last_err}")

    def web_search_structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> LLMResult:
        """Structured call with Anthropic's built-in web_search tool. Falls back to
        plain ``structured()`` with ``fallback_reason`` set if web search is unavailable."""
        warnings: list[str] = []
        est = estimate_tokens(system, user, json.dumps(schema))
        if est > self.cfg.token_warn:
            warnings.append(f"Estimated {est} input tokens exceeds warn threshold {self.cfg.token_warn}.")
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens or self.cfg.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}],
            "output_config": {
                "format": {"type": "json_schema", "schema": schema},
                "effort": self.cfg.effort,
            },
        }
        t0 = time.perf_counter()
        try:
            msg = self._client.messages.create(**kwargs)
            _record_credit(self._credit_marker, low=False)
            text = "".join(getattr(b, "text", "") for b in msg.content if getattr(b, "type", "") == "text")
            output = json.loads(text)
            sources = _extract_anthropic_sources(msg.content)
            usage = getattr(msg, "usage", None)
            result = LLMResult(
                model=getattr(msg, "model", model),
                output=output,
                usage={
                    "input_tokens": getattr(usage, "input_tokens", None),
                    "output_tokens": getattr(usage, "output_tokens", None),
                },
                warnings=warnings,
                sources=sources,
                web_search_used=True,
            )
            log.info(
                "llm web_search ok model=%s sources=%d in=%s out=%s %.1fs",
                result.model, len(sources), result.usage["input_tokens"], result.usage["output_tokens"], time.perf_counter() - t0,
            )
            return result
        except Exception as exc:
            if _is_claude_low_credit_error(exc):
                _record_credit(self._credit_marker, low=True)
                raise LLMError(f"LLM call failed: {type(exc).__name__}: {exc}") from exc
            reason = f"Web search unavailable on Claude ({type(exc).__name__}); used model knowledge instead."
            log.warning("claude web_search fallback: %s", type(exc).__name__)
            res = self.structured(model=model, system=system, user=user, schema=schema, max_tokens=max_tokens)
            res.fallback_reason = reason
            res.warnings.append(reason)
            return res


class OpenAIClient:
    def __init__(self, cfg: Settings, key: str | None = None):
        import openai

        self.cfg = cfg.openai
        key = key or api_key(_OPENAI_KEY)
        self._credit_marker = _credit_marker(cfg, _OPENAI_KEY, key)
        self._client = openai.OpenAI(api_key=key, max_retries=0)

    def structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> LLMResult:
        warnings: list[str] = []
        est = estimate_tokens(system, user, json.dumps(schema))
        if est > self.cfg.token_warn:
            warnings.append(f"Estimated {est} input tokens exceeds warn threshold {self.cfg.token_warn}.")

        last_err: str | None = None
        t0 = time.perf_counter()
        for attempt in range(2):
            try:
                response = self._client.responses.create(
                    model=model,
                    instructions=system,
                    input=user,
                    reasoning={"effort": self.cfg.effort},
                    max_output_tokens=max_tokens or self.cfg.max_tokens,
                    text={"format": {"type": "json_schema", "name": "structured_output", "schema": schema, "strict": True}},
                    store=False,
                )
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                if getattr(exc, "status_code", None) == 429 and getattr(exc, "code", None) == "credit_balance_exhausted":
                    _record_credit(self._credit_marker, low=True)
                    raise LLMError(f"OpenAI call failed: {last_err}") from exc
                log.warning("OpenAI attempt %d failed: %s", attempt + 1, last_err)
                continue

            _record_credit(self._credit_marker, low=False)
            text = response.output_text
            if response.status not in (None, "completed") or not text:
                last_err = f"No complete structured output (status={response.status})"
                log.warning("OpenAI attempt %d: %s", attempt + 1, last_err)
                continue
            try:
                output = json.loads(text)
                if not isinstance(output, dict):
                    raise ValueError("expected a JSON object")
            except ValueError as exc:
                last_err = f"Invalid JSON from model: {exc}"
                log.warning("OpenAI attempt %d: %s", attempt + 1, last_err)
                continue

            usage = response.usage
            result = LLMResult(
                model=response.model,
                output=output,
                usage={
                    "input_tokens": getattr(usage, "input_tokens", None),
                    "output_tokens": getattr(usage, "output_tokens", None),
                },
                warnings=warnings,
            )
            log.info(
                "OpenAI ok model=%s est_in=%d in=%s out=%s attempt=%d %.1fs",
                result.model, est, result.usage["input_tokens"], result.usage["output_tokens"], attempt + 1, time.perf_counter() - t0,
            )
            return result
        raise LLMError(f"OpenAI call failed: {last_err}")

    def web_search_structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> LLMResult:
        """Structured call with OpenAI Responses API web_search tool. Falls back to
        plain ``structured()`` with ``fallback_reason`` set if web search is unavailable."""
        warnings: list[str] = []
        est = estimate_tokens(system, user, json.dumps(schema))
        if est > self.cfg.token_warn:
            warnings.append(f"Estimated {est} input tokens exceeds warn threshold {self.cfg.token_warn}.")
        t0 = time.perf_counter()
        try:
            response = self._client.responses.create(
                model=model,
                instructions=system,
                input=user,
                tools=[{"type": "web_search"}],
                reasoning={"effort": self.cfg.effort},
                max_output_tokens=max_tokens or self.cfg.max_tokens,
                text={"format": {"type": "json_schema", "name": "structured_output", "schema": schema, "strict": True}},
                store=False,
            )
            _record_credit(self._credit_marker, low=False)
            text = response.output_text
            if response.status not in (None, "completed") or not text:
                raise ValueError(f"No complete structured output (status={response.status})")
            output = json.loads(text)
            if not isinstance(output, dict):
                raise ValueError("expected a JSON object")
            sources = _extract_openai_sources(getattr(response, "output", None) or [])
            usage = response.usage
            result = LLMResult(
                model=response.model,
                output=output,
                usage={
                    "input_tokens": getattr(usage, "input_tokens", None),
                    "output_tokens": getattr(usage, "output_tokens", None),
                },
                warnings=warnings,
                sources=sources,
                web_search_used=True,
            )
            log.info(
                "OpenAI web_search ok model=%s sources=%d in=%s out=%s %.1fs",
                result.model, len(sources), result.usage["input_tokens"], result.usage["output_tokens"], time.perf_counter() - t0,
            )
            return result
        except Exception as exc:
            if getattr(exc, "status_code", None) == 429 and getattr(exc, "code", None) == "credit_balance_exhausted":
                _record_credit(self._credit_marker, low=True)
                raise LLMError(f"OpenAI call failed: {type(exc).__name__}: {exc}") from exc
            reason = f"Web search unavailable on OpenAI ({type(exc).__name__}); used model knowledge instead."
            log.warning("openai web_search fallback: %s", type(exc).__name__)
            res = self.structured(model=model, system=system, user=user, schema=schema, max_tokens=max_tokens)
            res.fallback_reason = reason
            res.warnings.append(reason)
            return res


def _extract_anthropic_sources(blocks: Any) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for block in blocks or []:
        for cite in getattr(block, "citations", None) or []:
            url = getattr(cite, "url", None) or (cite.get("url") if isinstance(cite, dict) else None)
            title = getattr(cite, "title", None) or (cite.get("title") if isinstance(cite, dict) else None)
            if url and url not in seen:
                seen.add(url)
                out.append({"title": str(title or url), "url": str(url)})
        if getattr(block, "type", "") == "web_search_tool_result":
            for item in getattr(block, "content", None) or []:
                url = getattr(item, "url", None) or (item.get("url") if isinstance(item, dict) else None)
                title = getattr(item, "title", None) or (item.get("title") if isinstance(item, dict) else None)
                if url and url not in seen:
                    seen.add(url)
                    out.append({"title": str(title or url), "url": str(url)})
    return out[:10]


def _extract_openai_sources(output_items: Any) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for item in output_items or []:
        for content in getattr(item, "content", None) or []:
            for ann in getattr(content, "annotations", None) or []:
                url = getattr(ann, "url", None) or (ann.get("url") if isinstance(ann, dict) else None)
                title = getattr(ann, "title", None) or (ann.get("title") if isinstance(ann, dict) else None)
                if url and url not in seen:
                    seen.add(url)
                    out.append({"title": str(title or url), "url": str(url)})
    return out[:10]


_ollama_probe_lock = Lock()
_ollama_probe_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_OLLAMA_PROBE_TTL_S = 5.0


def ollama_status(cfg: Settings, *, force: bool = False, timeout_s: float = 0.8) -> dict[str, Any]:
    """Cached reachability check against local Ollama ``/api/tags``."""
    base = cfg.ollama.base_url.rstrip("/")
    now = time.monotonic()
    with _ollama_probe_lock:
        cached = _ollama_probe_cache.get(base)
        if not force and cached and (now - cached[0]) < _OLLAMA_PROBE_TTL_S:
            return dict(cached[1])
    import httpx

    try:
        resp = httpx.get(f"{base}/api/tags", timeout=timeout_s)
        resp.raise_for_status()
        data = resp.json()
        models = [str(m.get("name")) for m in (data.get("models") or []) if m.get("name")]
        status = {"reachable": True, "models": models, "error": None}
    except Exception as exc:
        status = {"reachable": False, "models": [], "error": f"{type(exc).__name__}: {exc}"}
    with _ollama_probe_lock:
        _ollama_probe_cache[base] = (now, status)
    return dict(status)


class OllamaClient:
    """Local Ollama structured-output client using ``/api/chat`` + JSON-schema ``format``."""

    def __init__(self, cfg: Settings):
        import httpx

        self._httpx = httpx
        self.cfg = cfg.ollama
        self._base = cfg.ollama.base_url.rstrip("/")

    def structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int | None = None,
    ) -> LLMResult:
        warnings: list[str] = []
        est = estimate_tokens(system, user, json.dumps(schema))
        if est > self.cfg.token_warn:
            warnings.append(f"Estimated {est} input tokens exceeds Ollama warn threshold {self.cfg.token_warn}.")

        options: dict[str, Any] = {"num_predict": max_tokens or self.cfg.max_tokens}
        if self.cfg.num_ctx:
            options["num_ctx"] = self.cfg.num_ctx
        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "think": self.cfg.think,
            "format": schema,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": options,
        }

        last_err: str | None = None
        t0 = time.perf_counter()
        for attempt in range(2):
            try:
                resp = self._httpx.post(f"{self._base}/api/chat", json=payload, timeout=self.cfg.timeout_s)
                if 400 <= resp.status_code < 500:
                    err_msg = None
                    try:
                        err_msg = resp.json().get("error")
                    except Exception:
                        pass
                    detail = err_msg or f"HTTP {resp.status_code}"
                    raise LLMError(f"Ollama rejected request ({resp.status_code}): {detail}")
                resp.raise_for_status()
                body = resp.json()
            except LLMError:
                raise
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                log.warning("Ollama attempt %d failed: %s", attempt + 1, type(exc).__name__)
                continue
            text = ((body.get("message") or {}).get("content") or "").strip()
            if not text:
                last_err = "Ollama returned empty content"
                log.warning("Ollama attempt %d: empty content", attempt + 1)
                continue
            try:
                output = json.loads(text)
                if not isinstance(output, dict):
                    raise ValueError("expected a JSON object")
            except ValueError as exc:
                last_err = f"Invalid JSON from Ollama: {exc}"
                log.warning("Ollama attempt %d: invalid JSON", attempt + 1)
                continue
            usage = {
                "input_tokens": body.get("prompt_eval_count"),
                "output_tokens": body.get("eval_count"),
            }
            result = LLMResult(
                model=str(body.get("model") or model),
                output=output,
                usage=usage,
                warnings=warnings,
            )
            log.info(
                "Ollama ok model=%s est_in=%d in=%s out=%s think=%s attempt=%d %.1fs",
                result.model, est, usage["input_tokens"], usage["output_tokens"], self.cfg.think, attempt + 1, time.perf_counter() - t0,
            )
            return result
        raise LLMError(f"Ollama call failed: {last_err}")


AnyLLMClient = ClaudeClient | OpenAIClient | OllamaClient


def client_for_provider(cfg: Settings, provider: ModelProvider) -> AnyLLMClient:
    if provider == "openai":
        return OpenAIClient(cfg)
    if provider == "ollama":
        return OllamaClient(cfg)
    return ClaudeClient(cfg)


def client_for_task(cfg: Settings, task: TaskName) -> tuple[AnyLLMClient, str]:
    provider, model = cfg.resolve_task(task)
    return client_for_provider(cfg, provider), model


def selected_client(cfg: Settings) -> AnyLLMClient:
    return client_for_provider(cfg, cfg.llm.extract_provider)
