"""REAL provider E2E for Loop (no mocks on the provider leg).

Prereqs: Loop backend running + bootstrapped; .env.provider filled (see
.env.provider.example). Any OpenAI-compatible provider works.

Flow: live chat completion -> live tool call (if the model emits one) ->
SDK recording (strict) -> deterministic evaluation of the recorded output ->
recorded replay -> quality gate. Prints a JSON evidence report; exit 0 only
if every leg actually succeeded.
"""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import httpx
from loop_sdk import LoopClient, OpenAICompatibleProvider


def load_env(path=".env.provider"):
    env = {}
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    env.update({k: v for k, v in os.environ.items() if k not in env})
    return env


def main() -> int:
    env = load_env()
    for req in ("PROVIDER_BASE_URL", "PROVIDER_API_KEY", "PROVIDER_MODEL", "LOOP_PROJECT_ID", "LOOP_API_KEY"):
        if not env.get(req) or "REPLACE" in env[req]:
            print(json.dumps({"ok": False, "error": f"missing/invalid {req} — copy .env.provider.example to .env.provider and fill it"}))
            return 2
    report = {"provider_base_url": env["PROVIDER_BASE_URL"], "model": env["PROVIDER_MODEL"]}
    import uuid as _uuid
    extra_headers = {}
    if env.get("PROVIDER_OPENCODE_SESSION") == "auto" or env.get("PROVIDER_BASE_URL", "").rstrip("/").endswith("zen/go/v1"):
        extra_headers["x-opencode-session"] = env.get("SESSION_ID") or str(_uuid.uuid4())
    provider = OpenAICompatibleProvider(env["PROVIDER_BASE_URL"], env["PROVIDER_API_KEY"], env["PROVIDER_MODEL"], timeout=60,
                                        api_style=env.get("PROVIDER_API_STYLE", "chat"), extra_headers=extra_headers)
    client = LoopClient(env.get("LOOP_BASE_URL", "http://localhost:8000"), api_key=env["LOOP_API_KEY"],
                        project_id=env["LOOP_PROJECT_ID"], mode="strict")

    tools = [{"type": "function", "function": {"name": "get_order_status",
             "description": "Look up order status", "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}}]
    messages = [{"role": "user", "content": "What is the status of order A-1042? Use the tool if needed, then answer in one short sentence."}]
    with client.execution("real-provider-e2e", model=env["PROVIDER_MODEL"], environment="live-test") as ex:
        with ex.span("provider-turn") as span:
            resp = provider.complete(messages, tools=tools)
            span.record_model_call(env["PROVIDER_MODEL"], {"messages": len(messages), "tools": True},
                                   {"content": resp.get("content"), "tool_calls": resp.get("tool_calls")}, usage=resp.get("usage") or {})
            report["turn1"] = {"content": resp.get("content"), "tool_calls": resp.get("tool_calls"), "usage": resp.get("usage")}
            final = resp
            if resp.get("tool_calls"):
                tc = resp["tool_calls"][0]
                tool_result = {"order_id": (tc.get("arguments") or {}).get("order_id", "A-1042"), "status": "shipped"}
                span.record_tool_call(tc.get("name") or "get_order_status", tc.get("arguments") or {}, result=tool_result)
                messages2 = messages + [{"role": "assistant", "content": resp.get("content") or ""},
                                        {"role": "tool", "tool_call_id": tc.get("id"), "content": json.dumps(tool_result)}]
                final = provider.complete(messages2)
                span.record_model_call(env["PROVIDER_MODEL"], {"messages": len(messages2)},
                                       {"content": final.get("content")}, usage=final.get("usage") or {})
                report["turn2_tool_result"] = tool_result
            ex.output = final.get("content")
            report["final_content"] = final.get("content")
    client.close()
    report["sdk_delivered_events"] = client.delivered_events
    if client.delivered_events == 0:
        report["ok"] = False; report["error"] = "SDK delivered 0 events"
        print(json.dumps(report, indent=2)); return 1

    H = {"Authorization": f"Bearer {env['LOOP_API_KEY']}"}
    base = env.get("LOOP_BASE_URL", "http://localhost:8000")
    exs = httpx.get(f"{base}/v1/projects/{env['LOOP_PROJECT_ID']}/executions?limit=5", headers=H, timeout=10).json()["executions"]
    recorded = exs[0]
    report["recorded_execution"] = {"id": recorded["id"], "status": recorded["status"], "output_matches": recorded.get("output") == final.get("content")}
    run = httpx.post(f"{base}/v1/projects/{env['LOOP_PROJECT_ID']}/evaluations/run", headers=H, timeout=30, json={
        "execution_ids": [recorded["id"]],
        "evaluators": [{"type": "exact_match", "config": {"expected": final.get("content")}},
                       {"type": "length_check", "config": {"min": 1}}]}).json()
    report["evaluation_metrics"] = run.get("metrics")
    rep = httpx.post(f"{base}/v1/projects/{env['LOOP_PROJECT_ID']}/replays", headers=H, timeout=30, json={
        "execution_id": recorded["id"], "mode": "recorded"}).json()
    report["recorded_replay_event_count"] = (rep.get("result") or {}).get("event_count")
    gate = httpx.post(f"{base}/v1/projects/{env['LOOP_PROJECT_ID']}/gates/run", headers=H, timeout=30, json={
        "config": {"min_pass_rate": 0.8, "min_samples": 1}, "candidate_run_id": run.get("id")}).json()
    report["gate_passed"] = gate.get("passed")
    report["ok"] = bool(recorded.get("output") == final.get("content")
                        and (run.get("metrics") or {}).get("deterministic_pass_rate") == 1.0
                        and gate.get("passed") is True)
    print(json.dumps(report, indent=2, default=str))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
