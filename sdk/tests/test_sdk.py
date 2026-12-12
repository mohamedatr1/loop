import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import httpx
import pytest
from loop_sdk import LoopClient, ToolBlocked, run_guarded, GuardedTools, FakeProvider, OpenAICompatibleProvider, AnthropicProvider, LoopDeliveryError


def ok_transport(captured):
    def handler(request: httpx.Request):
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"accepted": 1, "acknowledged_persistence": True})
    return httpx.MockTransport(handler)


def test_flush_and_shutdown_delivery():
    cap = []
    c = LoopClient("http://test", api_key="lp_x", project_id="p1", mode="strict",
                   transport=ok_transport(cap), background=False)
    with c.execution("agent", model="m") as ex:
        ex.record_tool_call("search", {"q": "x"}, result={"hits": 1})
        ex.output = "done"
    c.close()
    assert len(cap) == 1 and len(cap[0]["events"]) >= 3
    assert c.delivered_events >= 3


def test_app_exception_propagates_and_is_recorded():
    cap = []
    c = LoopClient("http://test", api_key="lp_x", project_id="p1", mode="strict",
                   transport=ok_transport(cap), background=False)
    with pytest.raises(ValueError):
        with c.execution("agent") as ex:
            raise ValueError("boom")
    c.close()
    types = [e["type"] for e in cap[0]["events"]]
    assert "error" in types and types[-1] == "execution.finish"


def test_best_effort_never_raises_into_app():
    def boom(request):
        raise httpx.ConnectError("down", request=request)
    c = LoopClient("http://test", api_key="lp_x", project_id="p1", mode="best_effort",
                   transport=httpx.MockTransport(boom), background=False, max_retries=0)
    with c.execution("agent") as ex:
        ex.output = "still fine"
    c.flush()  # must not raise
    assert c.delivered_events == 0


def test_strict_raises_on_delivery_failure():
    def boom(request):
        return httpx.Response(500, text="err")
    c = LoopClient("http://test", api_key="lp_x", project_id="p1", mode="strict",
                   transport=httpx.MockTransport(boom), background=False, max_retries=0)
    with c.execution("agent"):
        pass
    with pytest.raises(LoopDeliveryError):
        c.flush()


def test_bounded_queue_backpressure_best_effort():
    cap = []
    c = LoopClient("http://test", api_key="lp_x", project_id="p1", mode="best_effort",
                   transport=ok_transport(cap), background=False, max_queue=1)
    with c.execution("a1"):
        pass
    with c.execution("a2"):
        pass  # evicts a1's batch
    assert c.dropped_events > 0
    c.close()


def test_guarded_tools():
    tools = GuardedTools(allowlist=["search"], impls={"search": lambda q: [q]}, mocked={"fetch": {"cached": True}})
    assert tools.call("search", {"q": "x"}) == ["x"]
    assert tools.call("fetch", {}) == {"cached": True}
    with pytest.raises(ToolBlocked):
        tools.call("delete_all", {})

    def agent(t):
        return t.call("search", {"q": "y"})
    assert run_guarded(agent, tools) == ["y"]


def test_fake_provider_deterministic():
    p = FakeProvider([{"content": "a"}, {"content": "b"}])
    assert p.complete([])["content"] == "a"
    assert p.complete([])["content"] == "b"


def test_openai_compatible_contract():
    def handler(request: httpx.Request):
        body = json.loads(request.content)
        assert body["model"] == "gpt-4o-mini"
        return httpx.Response(200, json={
            "model": "gpt-4o-mini",
            "choices": [{"message": {"content": None, "tool_calls": [
                {"id": "call_1", "function": {"name": "search", "arguments": "{\"q\": \"hi\"}"}}]}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}})
    prov = OpenAICompatibleProvider("http://localhost/v1", "sk-test", "gpt-4o-mini",
                                    transport=httpx.MockTransport(handler))
    out = prov.complete([{"role": "user", "content": "hi"}], tools=[{"type": "function"}])
    assert out["tool_calls"][0]["name"] == "search"
    assert out["tool_calls"][0]["arguments"] == {"q": "hi"}
    assert out["usage"]["total_tokens"] == 7


def test_anthropic_contract():
    def handler(request: httpx.Request):
        assert request.url.path.endswith("/messages")
        assert request.headers.get("x-api-key") == "test-key"
        assert request.headers.get("anthropic-version") == "2023-06-01"
        body = json.loads(request.content)
        assert body["system"] == "Be brief."
        assert body["tools"][0]["name"] == "search"
        assert body["tools"][0]["input_schema"]["type"] == "object"
        return httpx.Response(200, json={
            "model": "claude-sonnet-4-5",
            "content": [
                {"type": "text", "text": "checking"},
                {"type": "tool_use", "id": "toolu_1", "name": "search", "input": {"q": "hi"}},
            ],
            "usage": {"input_tokens": 14, "output_tokens": 8}})
    prov = AnthropicProvider("test-key", "claude-sonnet-4-5", transport=httpx.MockTransport(handler))
    out = prov.complete(
        [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "search hi"}],
        tools=[{"type": "function", "function": {"name": "search", "parameters": {"type": "object", "properties": {"q": {"type": "string"}}}}}])
    assert out["content"] == "checking"
    assert out["tool_calls"] == [{"id": "toolu_1", "name": "search", "arguments": {"q": "hi"}}]
    assert out["usage"] == {"prompt_tokens": 14, "completion_tokens": 8, "total_tokens": 22}


def test_extra_headers_sent():
    seen = {}
    def handler(request: httpx.Request):
        seen.update(dict(request.headers))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "usage": {}})
    prov = OpenAICompatibleProvider("http://localhost/v1", "k", "m", transport=httpx.MockTransport(handler),
                                    extra_headers={"x-opencode-session": "sess-123"})
    prov.complete([{"role": "user", "content": "hi"}])
    assert seen.get("x-opencode-session") == "sess-123"
    assert seen.get("authorization") == "Bearer k"


def test_openai_responses_contract():
    def handler(request: httpx.Request):
        assert request.url.path.endswith("/responses")
        body = json.loads(request.content)
        assert body["model"] == "muse-ember-1.1-free"
        assert body["tools"][0]["name"] == "search"  # converted from chat-style tool def
        return httpx.Response(200, json={
            "model": "muse-ember-1.1-free",
            "output": [
                {"type": "function_call", "call_id": "call_9", "name": "search", "arguments": "{\"q\": \"orders\"}"},
                {"type": "message", "content": [{"type": "output_text", "text": "checking…"}]},
            ],
            "usage": {"input_tokens": 11, "output_tokens": 6, "total_tokens": 17}})
    prov = OpenAICompatibleProvider("http://localhost/v1", "test-key", "muse-ember-1.1-free",
                                    transport=httpx.MockTransport(handler), api_style="responses")
    out = prov.complete([{"role": "user", "content": "search orders"}],
                        tools=[{"type": "function", "function": {"name": "search", "parameters": {"type": "object", "properties": {"q": {"type": "string"}}}}}])
    assert out["content"] == "checking…"
    assert out["tool_calls"][0] == {"id": "call_9", "name": "search", "arguments": {"q": "orders"}}
    assert out["usage"] == {"prompt_tokens": 11, "completion_tokens": 6, "total_tokens": 17}
