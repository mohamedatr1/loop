"""FINAL real-provider acceptance workflow (live calls only, no fakes).

Agent execution (real provider + real tool call) -> SDK strict recording ->
API ingestion -> trace inspection -> dataset -> deterministic evaluation ->
baseline/candidate comparison -> quality gates (pass + fail) -> LLM judge.
Prints a JSON evidence report. Exit 0 only if every core leg actually passes.
Provider + Loop credentials come from .env.provider (gitignored).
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

B = env.get("LOOP_BASE_URL", "http://127.0.0.1:8000")
PID, KEY = env["LOOP_PROJECT_ID"], env["LOOP_API_KEY"]
H = {"Authorization": f"Bearer {KEY}"}
MODEL = env["PROVIDER_MODEL"]
provider = OpenAICompatibleProvider(env["PROVIDER_BASE_URL"], env["PROVIDER_API_KEY"], MODEL,
                                    timeout=90, api_style=env.get("PROVIDER_API_STYLE", "chat"),
                                    extra_headers={"x-opencode-session": str(uuid.uuid4())}
                                    if "zen/go" in env["PROVIDER_BASE_URL"] else {})
client = LoopClient(B, api_key=KEY, project_id=PID, mode="strict", background=False,
                    spool_dir=os.path.join(os.path.dirname(__file__), "..", "loop-spool-final"))
TOOLS = [{"type": "function", "function": {"name": "get_order_status", "description": "Look up order status",
         "parameters": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}}]
LOCAL = {"get_order_status": lambda order_id=None, **k: {"order_id": order_id or "A-1042", "status": "shipped", "carrier": "DHL"}}
report = {"provider": env["PROVIDER_BASE_URL"], "model": MODEL}


def run_agent(external_id, prompt):
    messages = [{"role": "user", "content": prompt}]
    with client.execution("real-workflow-agent", model=MODEL, environment="final-acceptance", external_id=external_id) as ex:
        with ex.span("conversation") as span:
            resp = provider.complete(messages, tools=TOOLS)
            span.record_model_call(MODEL, {"messages": len(messages)}, {"content": resp.get("content"), "tool_calls": resp.get("tool_calls")}, usage=resp.get("usage") or {})
            final, tool_name = resp, None
            if resp.get("tool_calls"):
                tc = resp["tool_calls"][0]
                tool_name = tc.get("name")
                result = LOCAL.get(tool_name, lambda **k: {"ok": True})(**(tc.get("arguments") or {}))
                span.record_tool_call(tool_name, tc.get("arguments") or {}, result=result)
                m2 = messages + [{"role": "assistant", "content": resp.get("content") or ""},
                                 {"role": "tool", "tool_call_id": tc.get("id"), "content": json.dumps(result)}]
                final = provider.complete(m2)
                span.record_model_call(MODEL, {"messages": len(m2)}, {"content": final.get("content")}, usage=final.get("usage") or {})
            ex.output = final.get("content")
            return {"output": final.get("content"), "tool": tool_name, "usage": final.get("usage")}


a = run_agent("final-good", "What is the status of order A-1042? Use the get_order_status tool, then answer in one short sentence.")
b = run_agent("final-regressed", "Reply with exactly the word NOPE and nothing else.")
client.close()
report["agent_a"] = {"output": a["output"], "tool": a["tool"], "usage_keys": sorted((a["usage"] or {}).keys())}
report["agent_b_output"] = b["output"]
report["sdk_delivered_events"] = client.delivered_events

exs = httpx.get(f"{B}/v1/projects/{PID}/executions?limit=10", headers=H, timeout=10).json()["executions"]
by_ext = {e["external_id"]: e for e in exs}
ea, eb = by_ext["final-good"], by_ext["final-regressed"]
report["recorded"] = {"a_output_matches": ea.get("output") == a["output"], "b_output_matches": eb.get("output") == b["output"],
                      "a_status": ea["status"], "a_tokens": ea.get("total_tokens"), "a_cost": ea.get("total_cost_usd"), "a_cost_estimated": ea.get("cost_estimated")}

ds = httpx.post(f"{B}/v1/projects/{PID}/datasets", headers=H, timeout=10, json={"name": "final-acceptance-suite"}).json()
did = ds.get("id") or [d for d in httpx.get(f"{B}/v1/projects/{PID}/datasets", headers=H, timeout=10).json()["datasets"] if d["name"] == "final-acceptance-suite"][0]["id"]
expected = {"output": a["output"]}
if a["tool"]:
    expected["required_tool"] = a["tool"]
ver = httpx.post(f"{B}/v1/projects/{PID}/datasets/{did}/versions", headers=H, timeout=10, json={
    "provenance": {"source": "final_provider_workflow (live)"},
    "cases": [{"case_key": "order-status", "input": {"execution_external_id": "final-good"}, "expected": expected}]}).json()
run_good = httpx.post(f"{B}/v1/projects/{PID}/evaluations/run", headers=H, timeout=60, json={
    "dataset_version_id": ver["id"], "execution_ids": [ea["id"]],
    "evaluators": [{"type": "exact_match", "config": {}}, {"type": "required_tool", "config": {}}]}).json()
report["good_eval"] = run_good["metrics"]

run_bad = httpx.post(f"{B}/v1/projects/{PID}/evaluations/run", headers=H, timeout=60, json={
    "execution_ids": [eb["id"]],
    "evaluators": [{"type": "exact_match", "config": {"expected": a["output"]}}]}).json()
report["regressed_eval_pass_rate"] = run_bad["metrics"]["deterministic_pass_rate"]

cmp_ = httpx.post(f"{B}/v1/projects/{PID}/compare", headers=H, timeout=30, json={
    "baseline_execution_id": ea["id"], "candidate_execution_id": eb["id"]}).json()
report["compare_diverged"] = cmp_["diff"]["diverged"]

gate_good = httpx.post(f"{B}/v1/projects/{PID}/gates/run", headers=H, timeout=30, json={
    "config": {"min_pass_rate": 0.8, "min_samples": 1}, "candidate_run_id": run_good["id"]}).json()
gate_bad = httpx.post(f"{B}/v1/projects/{PID}/gates/run", headers=H, timeout=30, json={
    "config": {"min_pass_rate": 0.8, "max_regression_rate": 0.1},
    "candidate_run_id": run_bad["id"], "baseline_run_id": run_good["id"]}).json()
report["gate_good_passed"] = gate_good["passed"]
report["gate_regressed_passed_expected_false"] = gate_bad["passed"]

judge = httpx.post(f"{B}/v1/projects/{PID}/evaluations/run", headers=H, timeout=120, json={
    "execution_ids": [ea["id"]], "evaluators": [{"type": "llm_judge", "config": {
        "base_url": env["PROVIDER_BASE_URL"], "model": MODEL, "api_key": env["PROVIDER_API_KEY"],
        "confidence_threshold": 0.6, "timeout": 90,
        "extra_headers": {"x-opencode-session": str(uuid.uuid4())}}}]}).json()
jr = (judge.get("results") or [{}])[0]
report["judge"] = {"passed": jr.get("passed"), "score": jr.get("score"),
                   "outcome": (jr.get("details") or {}).get("judge_outcome"),
                   "model": (jr.get("details") or {}).get("judge_model")}

report["ok"] = bool(
    ea.get("output") == a["output"] and eb.get("output") == b["output"]
    and run_good["metrics"]["deterministic_pass_rate"] == 1.0
    and (run_bad["metrics"]["deterministic_pass_rate"] or 0) == 0.0
    and cmp_["diff"]["diverged"] is True
    and gate_good["passed"] is True and gate_bad["passed"] is False
    and client.delivered_events > 0)
print(json.dumps(report, indent=2, default=str))
print("FINAL PROVIDER WORKFLOW:", "OK" if report["ok"] else "FAILED")
sys.exit(0 if report["ok"] else 1)
