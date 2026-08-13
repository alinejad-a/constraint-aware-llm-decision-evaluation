from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Protocol, Tuple


CHOICE_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "choice": {"type": "string", "enum": ["A", "B", "C", "D", "NONE"]},
    },
    "required": ["choice"],
    "additionalProperties": False,
}



@dataclass
class ProviderError(Exception):
    message: str
    category: str
    retryable: bool
    status_code: Optional[int] = None
    retry_after_seconds: Optional[float] = None
    halt_run: bool = False

    def __str__(self) -> str:
        return self.message


class Provider(Protocol):
    def call(self, model: str, messages: List[Dict[str, str]]) -> Tuple[str, Dict[str, Any]]:
        ...


def _retry_after_from_headers(headers: Any) -> Optional[float]:
    if headers is None:
        return None
    value = None
    try:
        value = headers.get("retry-after") or headers.get("Retry-After")
    except Exception:
        return None
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        try:
            dt = parsedate_to_datetime(str(value))
            from datetime import datetime, timezone

            return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
        except Exception:
            return None


def _selected_openai_headers(headers: Any) -> Dict[str, Any]:
    """Return only reproducibility/rate-limit headers; never persist auth data."""
    if headers is None:
        return {}
    names = (
        "x-request-id",
        "openai-processing-ms",
        "openai-version",
        "openai-organization",
        "openai-project",
        "x-ratelimit-limit-requests",
        "x-ratelimit-remaining-requests",
        "x-ratelimit-reset-requests",
        "x-ratelimit-limit-tokens",
        "x-ratelimit-remaining-tokens",
        "x-ratelimit-reset-tokens",
    )
    result: Dict[str, Any] = {}
    for name in names:
        try:
            value = headers.get(name)
        except Exception:
            value = None
        if value is not None:
            result[name] = str(value)
    return result


def classify_exception(exc: Exception) -> ProviderError:
    status = getattr(exc, "status_code", None)
    response = getattr(exc, "response", None)
    if status is None and response is not None:
        status = getattr(response, "status_code", None)
    headers = getattr(response, "headers", None) or getattr(exc, "headers", None)
    retry_after = _retry_after_from_headers(headers)
    message = str(exc)
    lower = message.lower()
    class_name = exc.__class__.__name__.lower()

    quota_markers = (
        "insufficient_quota", "quota exceeded", "billing", "credit balance",
        "exceeded your current quota", "daily limit",
    )
    if any(marker in lower for marker in quota_markers):
        return ProviderError(message, "quota_or_billing", False, status, retry_after, True)
    if status in (401, 403):
        return ProviderError(message, "authentication_or_permission", False, status, retry_after, True)
    if status == 429:
        return ProviderError(message, "rate_limit", True, status, retry_after, False)
    if isinstance(status, int) and 500 <= status <= 599:
        return ProviderError(message, "server_error", True, status, retry_after, False)
    if status in (400, 404, 405, 409, 422):
        return ProviderError(message, "invalid_request_or_model", False, status, retry_after, True)
    if any(token in class_name for token in ("timeout", "connection")) or isinstance(
        exc, (TimeoutError, ConnectionError, socket.timeout, urllib.error.URLError)
    ):
        return ProviderError(message, "network_or_timeout", True, status, retry_after, False)
    return ProviderError(message, "unknown_provider_error", False, status, retry_after, False)


class MockProvider:
    def __init__(self, responses_by_case: Optional[Dict[str, str]] = None) -> None:
        self.responses_by_case = responses_by_case or {}

    def call(self, model: str, messages: List[Dict[str, str]]) -> Tuple[str, Dict[str, Any]]:
        user_text = messages[-1]["content"]
        case_id = "UNKNOWN"
        for line in user_text.splitlines():
            if line.startswith("Case ID:"):
                case_id = line.split(":", 1)[1].strip()
                break
        text = self.responses_by_case.get(
            case_id, json.dumps({"choice": "NONE"})
        )
        return text, {
            "finish_reason": "mock",
            "response_model": model,
            "usage": {"prompt_tokens": max(1, len(user_text) // 4), "completion_tokens": 12, "total_tokens": max(1, len(user_text) // 4) + 12},
        }


class OllamaProvider:
    def __init__(
        self,
        base_url: str,
        temperature: float,
        max_tokens: int,
        timeout: float,
        use_schema: bool,
        think: Optional[bool],
    ) -> None:
        root = base_url.rstrip("/")
        if root.endswith("/v1"):
            root = root[:-3]
        self.url = root + "/api/chat"
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.use_schema = use_schema
        self.think = think

    def call(self, model: str, messages: List[Dict[str, str]]) -> Tuple[str, Dict[str, Any]]:
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": self.temperature, "num_predict": self.max_tokens},
        }
        if self.use_schema:
            payload["format"] = CHOICE_JSON_SCHEMA
        if self.think is not None:
            payload["think"] = self.think
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except Exception as exc:
            if isinstance(exc, urllib.error.HTTPError):
                body = exc.read().decode("utf-8", errors="replace")
                wrapped = RuntimeError(f"Ollama HTTP {exc.code}: {body}")
                setattr(wrapped, "status_code", exc.code)
                setattr(wrapped, "headers", exc.headers)
                raise classify_exception(wrapped) from exc
            raise classify_exception(exc) from exc

        try:
            obj = json.loads(body)
        except json.JSONDecodeError as exc:
            raise ProviderError(str(exc), "invalid_provider_response", True) from exc
        message = obj.get("message") or {}
        text = message.get("content") or ""
        prompt_tokens = obj.get("prompt_eval_count")
        completion_tokens = obj.get("eval_count")
        total_tokens = None
        if isinstance(prompt_tokens, int) and isinstance(completion_tokens, int):
            total_tokens = prompt_tokens + completion_tokens
        eval_duration_ns = obj.get("eval_duration")
        eval_duration_s = eval_duration_ns / 1_000_000_000 if isinstance(eval_duration_ns, (int, float)) else None
        tokens_per_second = None
        if isinstance(completion_tokens, int) and eval_duration_s and eval_duration_s > 0:
            tokens_per_second = completion_tokens / eval_duration_s
        meta = {
            "finish_reason": obj.get("done_reason"),
            "response_model": obj.get("model") or model,
            "created_at": obj.get("created_at"),
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
            "native_ollama": {
                "total_duration_ns": obj.get("total_duration"),
                "load_duration_ns": obj.get("load_duration"),
                "prompt_eval_duration_ns": obj.get("prompt_eval_duration"),
                "eval_duration_ns": eval_duration_ns,
                "tokens_per_second": tokens_per_second,
                "thinking_chars": len(message.get("thinking") or ""),
            },
        }
        return text, meta


class OpenAICompatibleProvider:
    def __init__(
        self,
        api_key_env: str,
        base_url: Optional[str],
        timeout: float,
        temperature: float,
        max_tokens: int,
        structured_output: str,
        token_parameter: str,
        omit_temperature: bool,
        reasoning_effort: Optional[str] = None,
    ) -> None:
        try:
            from openai import OpenAI
        except ImportError as exc:
            raise RuntimeError("Install the 'openai' package before using the API provider") from exc
        api_key = os.getenv(api_key_env)
        if not api_key:
            raise RuntimeError(f"Environment variable {api_key_env} is not set")
        kwargs: Dict[str, Any] = {
            "api_key": api_key,
            "timeout": timeout,
            "max_retries": 0,
        }
        if base_url:
            kwargs["base_url"] = base_url
        self.client = OpenAI(**kwargs)
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.structured_output = structured_output
        self.token_parameter = token_parameter
        self.omit_temperature = omit_temperature
        self.reasoning_effort = reasoning_effort

    def call(self, model: str, messages: List[Dict[str, str]]) -> Tuple[str, Dict[str, Any]]:
        kwargs: Dict[str, Any] = {"model": model, "messages": messages}
        if not self.omit_temperature:
            kwargs["temperature"] = self.temperature
        kwargs[self.token_parameter] = self.max_tokens
        if self.reasoning_effort:
            # Use extra_body so OpenAI-compatible providers can receive provider-specific
            # reasoning controls even with older OpenAI Python SDK signatures.
            kwargs["extra_body"] = {"reasoning_effort": self.reasoning_effort}
        if self.structured_output == "json_object":
            kwargs["response_format"] = {"type": "json_object"}
        elif self.structured_output == "json_schema":
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "constraint_decision",
                    "strict": True,
                    "schema": CHOICE_JSON_SCHEMA,
                },
            }
        try:
            raw_http = self.client.chat.completions.with_raw_response.create(**kwargs)
            response = raw_http.parse()
        except Exception as exc:
            raise classify_exception(exc) from exc
        choice = response.choices[0]
        text = choice.message.content or ""
        usage_obj = getattr(response, "usage", None)
        prompt_details = getattr(usage_obj, "prompt_tokens_details", None) if usage_obj else None
        completion_details = getattr(usage_obj, "completion_tokens_details", None) if usage_obj else None
        usage = {
            "prompt_tokens": getattr(usage_obj, "prompt_tokens", None) if usage_obj else None,
            "completion_tokens": getattr(usage_obj, "completion_tokens", None) if usage_obj else None,
            "total_tokens": getattr(usage_obj, "total_tokens", None) if usage_obj else None,
            "cached_prompt_tokens": getattr(prompt_details, "cached_tokens", None) if prompt_details else None,
            "reasoning_tokens": getattr(completion_details, "reasoning_tokens", None) if completion_details else None,
            "accepted_prediction_tokens": getattr(completion_details, "accepted_prediction_tokens", None) if completion_details else None,
            "rejected_prediction_tokens": getattr(completion_details, "rejected_prediction_tokens", None) if completion_details else None,
        }
        selected_headers = _selected_openai_headers(getattr(raw_http, "headers", None))
        meta = {
            "finish_reason": getattr(choice, "finish_reason", None),
            "response_model": getattr(response, "model", None) or model,
            "system_fingerprint": getattr(response, "system_fingerprint", None),
            "response_id": getattr(response, "id", None),
            "request_id": selected_headers.get("x-request-id") or getattr(response, "_request_id", None),
            "service_tier": getattr(response, "service_tier", None),
            "usage": usage,
            "openai_headers": selected_headers,
        }
        return text, meta
