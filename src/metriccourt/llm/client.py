"""OpenAI-compatible chat client for MetricCourt narration.

The narration layer is deliberately non-decisional: this client only asks a
chat-completions-compatible endpoint to phrase an already-decided finding.
All transport, protocol, timeout, and response-shape failures are normalized
to :class:`NarrationUnavailable` so callers can fall back to deterministic
templates without failing a MetricCourt run.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any
from urllib.request import Request, urlopen


class NarrationUnavailable(RuntimeError):
    """Raised when LLM narration cannot be obtained safely."""


def _env_timeout_seconds(default: float) -> float:
    raw_value = os.getenv("OPENAI_TIMEOUT")
    if raw_value is None or raw_value.strip() == "":
        return default
    try:
        parsed = float(raw_value)
    except ValueError:
        return default
    return parsed if parsed > 0 else default


@dataclass(frozen=True)
class OpenAICompatibleChatClient:
    """Minimal OpenAI-compatible ``/chat/completions`` client.

    ``base_url``, ``model``, and ``api_key`` default to the standard OpenAI
    environment variables: ``OPENAI_BASE_URL``, ``OPENAI_MODEL``, and
    ``OPENAI_API_KEY``.

    The client performs one initial request plus one retry. Any exception from
    request construction, transport, JSON decoding, or response extraction is
    surfaced as :class:`NarrationUnavailable`.
    """

    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    timeout_seconds: float | None = None
    max_tokens: int = 240

    def __post_init__(self) -> None:
        base_url = self.base_url
        if base_url is None or str(base_url).strip() == "":
            base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")

        model = self.model
        if model is None or str(model).strip() == "":
            model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

        api_key = self.api_key
        if api_key is None:
            api_key = os.getenv("OPENAI_API_KEY", "")

        timeout_seconds = self.timeout_seconds
        if timeout_seconds is None:
            timeout_seconds = _env_timeout_seconds(default=5.0)
        else:
            try:
                timeout_seconds = float(timeout_seconds)
            except (TypeError, ValueError):
                timeout_seconds = 5.0
            if timeout_seconds <= 0:
                timeout_seconds = 5.0

        object.__setattr__(self, "base_url", str(base_url).strip())
        object.__setattr__(self, "model", str(model).strip())
        object.__setattr__(self, "api_key", str(api_key))
        object.__setattr__(self, "timeout_seconds", float(timeout_seconds))

    @classmethod
    def from_env(cls) -> "OpenAICompatibleChatClient":
        """Build a client from environment variables."""

        return cls()

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        """Send a two-message chat-completion request and return the text.

        Performs one initial request plus one retry; any failure raises
        :class:`NarrationUnavailable`.
        """

        try:
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": str(system_prompt)},
                    {"role": "user", "content": str(user_prompt)},
                ],
                "temperature": 0,
                "max_tokens": self.max_tokens,
            }

            last_error: Exception | None = None
            for _attempt in range(2):
                try:
                    return self._request_once(payload)
                except Exception as exc:  # noqa: BLE001 - normalized below by design
                    last_error = exc

            raise NarrationUnavailable(
                "OpenAI-compatible narration is unavailable"
            ) from last_error
        except NarrationUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - public contract normalizes all errors
            raise NarrationUnavailable("OpenAI-compatible narration is unavailable") from exc

    def _request_once(self, payload: dict[str, Any]) -> str:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        request = Request(
            self._chat_completions_url(),
            data=body,
            headers=headers,
            method="POST",
        )

        with urlopen(request, timeout=float(self.timeout_seconds)) as response:
            response_body = response.read().decode("utf-8")

        decoded = json.loads(response_body)
        content = self._extract_content(decoded).strip()
        if not content:
            raise NarrationUnavailable("LLM returned empty narration")
        return content

    def _chat_completions_url(self) -> str:
        base_url = str(self.base_url).rstrip("/")
        if base_url.endswith("/chat/completions"):
            return base_url
        return f"{base_url}/chat/completions"

    def _extract_content(self, decoded: dict[str, Any]) -> str:
        choices = decoded["choices"]
        if not choices:
            raise NarrationUnavailable("LLM response contained no choices")

        first_choice = choices[0]
        message = first_choice.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                parts: list[str] = []
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        parts.append(part["text"])
                return "".join(parts)

        legacy_text = first_choice.get("text")
        if isinstance(legacy_text, str):
            return legacy_text

        raise NarrationUnavailable("LLM response did not contain text content")


__all__ = [
    "NarrationUnavailable",
    "OpenAICompatibleChatClient",
]
