"""Provider adapters.

- FakeProvider: deterministic, scripted responses for tests/CI (no cost).
  A FakeProvider test proves Loop's recording path, NOT a real provider
  integration — that distinction is documented in REPORT.md.
- OpenAICompatibleProvider: real HTTP client for OpenAI-compatible
  /chat/completions endpoints (OpenAI, Azure OpenAI, local servers).
  Transport is injectable so contract tests run against a stub server.
  Only chat-completion text + tool_calls response shapes are supported.
"""
from __future__ import annotations
from typing import Any
import httpx


class FakeProvider:
    def __init__(self, script: list[dict] | None = None, model: str = "fake-model"):
        self.script = list(script or [{"content": "ok"}])
        self.model = model
        self.calls = 0

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        self.calls += 1
        item = self.script[min(self.calls - 1, len(self.script) - 1)]
        return {"model": self.model, "content": item.get("content"),
                "tool_calls": item.get("tool_calls") or [],
                "usage": item.get("usage") or {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}


class OpenAICompatibleProvider:
    def __init__(self, base_url: str, api_key: str, model: str, *, transport: httpx.BaseTransport | None = None, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self._transport = transport
        self.timeout = timeout

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        if tools:
            body["tools"] = tools
        with httpx.Client(timeout=self.timeout, transport=self._transport) as c:
            r = c.post(f"{self.base_url}/chat/completions", json=body,
                       headers={"Authorization": f"Bearer {self.api_key}"})
            r.raise_for_status()
            data = r.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        tool_calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            import json as _json
            try:
                args = _json.loads(fn.get("arguments") or "{}")
            except Exception:
                args = {"_raw_arguments": fn.get("arguments")}
            tool_calls.append({"id": tc.get("id"), "name": fn.get("name"), "arguments": args})
        return {"model": data.get("model", self.model), "content": msg.get("content"),
                "tool_calls": tool_calls, "usage": data.get("usage") or {}}
