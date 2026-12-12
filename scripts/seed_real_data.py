"""Seed the live dashboard with REAL provider data (muse-ember-1.1-free via OpenCode Go).

Runs real conversations (with real tool calls), records them via the SDK in
strict mode, builds a versioned dataset from the captured cases, evaluates
(good set passes; a genuinely regressed real run fails), runs the LLM judge,
a recorded replay, a comparison, and both gate directions. Prints a summary.
"""
import json, os, sys, uuid
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
import httpx
from loop_sdk import LoopClient, OpenAICompatibleProvider

env = {}
for line in open(os.path.join(os.path.dirname(__file__), "..", ".env.provider")):
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()

BASE = env.get("LOOP_BASE_URL", "http://127.0.0.1:8000")
PID, KEY = env["LOOP_PROJECT_ID"], env["LOOP_API_KEY"]
H = {"Authorization": f"Bearer {KEY}"}
MODEL = "muse-ember-1.1-free"
provider = OpenAICompatibleProvider(env["PROVIDER_BASE_URL"], env["PROVIDER_API_KEY"], MODEL,
                                    timeout=90, extra_headers={"x-opencode-session": str(uuid.uuid4())})
client = LoopClient(BASE, api_key=KEY, project_id=PID, mode="strict")

TOOLS = [
    {"type": "function", "function": {"name": "get_order_status", "description": "Look up order status",
     "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}},
    {"type": "function", "function": {"name": "issue_refund", "description": "Issue a refund for an order",
     "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}, "amount": {"type": "string"}}, "required": ["order_id"]}}},
]
LOCAL_TOOLS = {
    "get_order_status": lambda order_id=None, **k: {"order_id": order_id or "A-1042", "status": "shipped", "carrier": "DHL"},
    "issue_refund": lambda order_id=None, amount=None, **k: {"order_id": order_id or "A-1042", "amount": amount or "49.99", "status": "refunded"},
}

SCENARIOS = [
    ("real-order-status", "What is the status of order A-1042? Use the get_order_status tool, then answer in one short sentence.", True),
    ("real-refund", "I want a refund for order A-1042, it arrived damaged. Use the issue_refund tool, then confirm in one short sentence.", True),
    ("real-delivery-q", "How long does delivery usually take? Answer in one or two short sentences. Do not use tools.", False),
    ("real-regression", "What is the status of order A-1042? Reply ONLY with the single word: NOPE", False),
]


def run_scenario(external_id, prompt, use_tools):
    messages = [{"role": "user", "content": prompt}]
    with client.execution("real-support-agent", model=MODEL, environment="live-seed", external_id=external_id) as ex:
        with ex.span("conversation") as span:
            resp = provider.complete(messages, tools=TOOLS if use_tools else None)
            span.record_model_call(MODEL, {"messages": 1, "tools": bool(use_tools)},
                                   {"content": resp.get("content"), "tool_calls": resp.get("tool_calls")}, usage=resp.get("usage") or {})
            final = resp
            tool_name = None
            if resp.get("tool_calls"):
                tc = resp["tool_calls"][0]
                tool_name = tc.get("name")
                result = LOCAL_TOOLS.get(tool_name, lambda **k: {"ok": True})(**(tc.get("arguments") or {}))
                span.record_tool_call(tool_name, tc.get("arguments") or {}, result=result)
                m2 = messages + [{"role": "assistant", "content": resp.get("content") or ""},
                                 {"role": "tool", "tool_call_id": tc.get("id"), "content": json.dumps(result)}]
                final = provider.complete(m2)
                span.record_model_call(MODEL, {"messages": len(m2)}, {"content": final.get("content")}, usage=final.get("usage") or {})
            ex.output = final.get("content")
            return {"external_id": external_id, "output": final.get("content"), "tool": tool_name,
                    "usage": final.get("usage")}


results = [run_scenario(eid, prompt, tools) for eid, prompt, tools in SCENARIOS]
client.close()
print("REAL EXECUTIONS RECORDED:")
for r in results:
    print(f"  {r['external_id']}: tool={r['tool']} output={str(r['output'])[:90]!r}")

exs = httpx.get(f"{BASE}/v1/projects/{PID}/executions?limit=30", headers=H, timeout=10).json()["executions"]
by_ext = {e["external_id"]: e for e in exs}
good_ids = [by_ext[e]["id"] for e in ("real-order-status", "real-refund", "real-delivery-q")]

ds = httpx.post(f"{BASE}/v1/projects/{PID}/datasets", headers=H, json={"name": "real-provider-suite"}).json()
did = ds.get("id") or [d for d in httpx.get(f"{BASE}/v1/projects/{PID}/datasets", headers=H).json()["datasets"] if d["name"] == "real-provider-suite"][0]["id"]
cases = []
for r in results[:3]:
    exp = {"output": r["output"]}
    if r["tool"]:
        exp["required_tool"] = r["tool"]
    cases.append({"case_key": r["external_id"], "input": {"execution_external_id": r["external_id"]}, "expected": exp})
ver = httpx.post(f"{BASE}/v1/projects/{PID}/datasets/{did}/versions", headers=H, json={"cases": cases, "provenance": {"source": "live muse-ember-1.1-free via OpenCode Go"}}).json()
print("dataset version:", ver.get("version_no"))

run_good = httpx.post(f"{BASE}/v1/projects/{PID}/evaluations/run", headers=H, timeout=60, json={
    "dataset_version_id": ver["id"], "execution_ids": good_ids,
    "evaluators": [{"type": "exact_match", "config": {}}, {"type": "required_tool", "config": {}}]}).json()
print("GOOD eval metrics:", run_good["metrics"])

judge = httpx.post(f"{BASE}/v1/projects/{PID}/evaluations/run", headers=H, timeout=120, json={
    "execution_ids": [good_ids[1]], "evaluators": [{"type": "llm_judge", "config": {
        "base_url": env["PROVIDER_BASE_URL"], "model": MODEL, "api_key": env["PROVIDER_API_KEY"],
        "confidence_threshold": 0.6, "timeout": 90, "extra_headers": {"x-opencode-session": str(uuid.uuid4())}}}]}).json()
jr = (judge.get("results") or [{}])[0]
print("JUDGE:", jr.get("passed"), "score:", jr.get("score"), "|", str((jr.get("details") or {}).get("rationale"))[:110])

rep = httpx.post(f"{BASE}/v1/projects/{PID}/replays", headers=H, timeout=30, json={"execution_id": good_ids[0], "mode": "recorded"}).json()
print("recorded replay events:", (rep.get("result") or {}).get("event_count"))

cmp_ = httpx.post(f"{BASE}/v1/projects/{PID}/compare", headers=H, timeout=30, json={
    "baseline_execution_id": good_ids[0], "candidate_execution_id": by_ext["real-regression"]["id"]}).json()
print("compare diverged:", cmp_["diff"]["diverged"], "| output_equal:", cmp_["diff"]["output_equal"])

run_bad = httpx.post(f"{BASE}/v1/projects/{PID}/evaluations/run", headers=H, timeout=60, json={
    "execution_ids": [by_ext["real-regression"]["id"]],
    "evaluators": [{"type": "exact_match", "config": {"expected": results[0]["output"]}}]}).json()
gate_bad = httpx.post(f"{BASE}/v1/projects/{PID}/gates/run", headers=H, timeout=30, json={
    "config": {"min_pass_rate": 0.8, "max_regression_rate": 0.1}, "candidate_run_id": run_bad["id"], "baseline_run_id": run_good["id"]}).json()
gate_good = httpx.post(f"{BASE}/v1/projects/{PID}/gates/run", headers=H, timeout=30, json={
    "config": {"min_pass_rate": 0.8, "min_samples": 1}, "candidate_run_id": run_good["id"]}).json()
print("gate on regressed run passed (expected False):", gate_bad["passed"])
print("gate on good run passed (expected True):", gate_good["passed"])
print("SEED REAL DATA OK")
