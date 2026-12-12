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
    """OpenAI-compatible provider. api_style="chat" uses /chat/completions;
    api_style="responses" uses /responses (newer OpenAI/Bearer endpoints such
    as OpenCode Console inference). Both normalize to the same return dict:
    {"model", "content", "tool_calls":[{"id","name","arguments"}], "usage"}.
    """

    def __init__(self, base_url: str, api_key: str, model: str, *, transport: httpx.BaseTransport | None = None,
                 timeout: float = 30.0, api_style: str = "chat", extra_headers: dict | None = None):
        if api_style not in ("chat", "responses"):
            raise ValueError("api_style must be 'chat' or 'responses'")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self._transport = transport
        self.timeout = timeout
        self.api_style = api_style
        # e.g. OpenCode Go requires an x-opencode-session header for routing.
        self.extra_headers = dict(extra_headers or {})

    def _headers(self) -> dict:
        h = {"Authorization": f"Bearer {self.api_key}"}
        h.update(self.extra_headers)
        return h

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        if self.api_style == "responses":
            return self._complete_responses(messages, tools)
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        if tools:
            body["tools"] = tools
        with httpx.Client(timeout=self.timeout, transport=self._transport) as c:
            r = c.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers())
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

    def _complete_responses(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        import json as _json
        inp = []
        for m in messages:
            if m.get("role") == "tool":
                inp.append({"type": "function_call_output", "call_id": m.get("tool_call_id", "call_1"),
                            "output": m.get("content") or ""})
            else:
                inp.append({"role": m.get("role", "user"), "content": m.get("content") or ""})
        body: dict[str, Any] = {"model": self.model, "input": inp}
        if tools:
            conv = []
            for t in tools:
                fn = t.get("function") or t
                conv.append({"type": "function", "name": fn.get("name"),
                             "description": fn.get("description", ""),
                             "parameters": fn.get("parameters") or {"type": "object", "properties": {}}})
            body["tools"] = conv
        with httpx.Client(timeout=self.timeout, transport=self._transport) as c:
            r = c.post(f"{self.base_url}/responses", json=body, headers=self._headers())
            r.raise_for_status()
            data = r.json()
        content_parts, tool_calls = [], []
        for item in data.get("output") or []:
            if item.get("type") == "message":
                for part in item.get("content") or []:
                    if part.get("type") in ("output_text", "text") and part.get("text"):
                        content_parts.append(part["text"])
            elif item.get("type") == "function_call":
                try:
                    args = _json.loads(item.get("arguments") or "{}")
                except Exception:
                    args = {"_raw_arguments": item.get("arguments")}
                tool_calls.append({"id": item.get("call_id") or item.get("id"), "name": item.get("name"), "arguments": args})
        usage_in = data.get("usage") or {}
        usage = {"prompt_tokens": usage_in.get("input_tokens"), "completion_tokens": usage_in.get("output_tokens"),
                 "total_tokens": usage_in.get("total_tokens")}
        return {"model": data.get("model", self.model), "content": "".join(content_parts) or data.get("output_text"),
                "tool_calls": tool_calls, "usage": usage}


class AnthropicProvider:
    """Anthropic Messages API adapter (/v1/messages).

    Normalizes to the same return shape as OpenAICompatibleProvider:
    {"model", "content", "tool_calls":[{"id","name","arguments"}], "usage"}.
    Chat-style tool definitions are converted to Anthropic tool_use schema;
    tool results come back as user tool_result blocks on the next turn.
    Only text + tool_use content blocks are supported.
    """

    def __init__(self, api_key: str, model: str, *, base_url: str = "https://api.anthropic.com/v1",
                 transport: httpx.BaseTransport | None = None, timeout: float = 60.0, max_tokens: int = 2048):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self._transport = transport
        self.timeout = timeout
        self.max_tokens = max_tokens

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        system_parts, conv = [], []
        pending_results: list[dict] = []
        for m in messages:
            role = m.get("role", "user")
            if role == "system":
                system_parts.append(m.get("content") or "")
            elif role == "tool":
                pending_results.append({"type": "tool_result", "tool_use_id": m.get("tool_call_id") or "tool_1",
                                        "content": m.get("content") or ""})
            elif role == "assistant" and m.get("tool_calls"):
                blocks_debug = [{"type": "tool_use", "id": tc.get("id") or "tool_1", "name": tc.get("name"),
                                 "input": tc.get("arguments") or {}} for tc in m["tool_calls"]]
                conv.append({"role": "assistant", "content": blocks_debug})
            else:
                if pending_results:
                    conv.append({"role": "user", "content": pending_results})
                    pending_results = []
                conv.append({"role": "assistant" if role == "assistant" else "user", "content": m.get("content") or ""})
        if pending_results:
            conv.append({"role": "user", "content": pending_results})
        body: dict[str, Any] = {"model": self.model, "max_tokens": self.max_tokens, "messages": conv}
        if system_parts:
            body["system"] = "\n".join(system_parts)
        if tools:
            body["tools"] = [{"name": (t.get("function") or t).get("name"),
                              "description": (t.get("function") or t).get("description", ""),
                              "input_schema": ((t.get("function") or t).get("parameters") or {"type": "object", "properties": {}})}
                             for t in tools]
        with httpx.Client(timeout=self.timeout, transport=self._transport) as c:
            r = c.post(f"{self.base_url}/messages", json=body,
                       headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                                "content-type": "application/json"})
            r.raise_for_status()
            data = r.json()
        text_parts, tool_calls = [], []
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text_parts.append(block.get("text") or "")
            elif block.get("type") == "tool_use":
                tool_calls.append({"id": block.get("id"), "name": block.get("name"), "arguments": block.get("input") or {}})
        usage_in = data.get("usage") or {}
        usage = {"prompt_tokens": usage_in.get("input_tokens"), "completion_tokens": usage_in.get("output_tokens"),
                 "total_tokens": (usage_in.get("input_tokens") or 0) + (usage_in.get("output_tokens") or 0)}
        return {"model": data.get("model", self.model), "content": "".join(text_parts) or None,
                "tool_calls": tool_calls, "usage": usage}
