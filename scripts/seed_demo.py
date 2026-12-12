"""Seed live demo data into the running Loop backend (SDK -> API -> eval -> replay -> gate)."""
import os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
import httpx
from loop_sdk import LoopClient, FakeProvider

BASE = "http://127.0.0.1:8000"
creds = open(os.path.join(os.path.dirname(__file__), "..", ".dev-creds.txt")).read() if os.path.exists(os.path.join(os.path.dirname(__file__), "..", ".dev-creds.txt")) else ""
KEY = os.environ.get("LOOP_API_KEY") or re.search(r"API Key: (\S+)", creds).group(1)
PID = os.environ.get("LOOP_PROJECT_ID") or re.search(r"Project ID: (\S+)", creds).group(1)
H = {"Authorization": f"Bearer {KEY}"}

client = LoopClient(BASE, api_key=KEY, project_id=PID, mode="strict")


def record(external_id, reply, tool=None, fail=False):
    prov = FakeProvider([{"content": reply, "usage": {"prompt_tokens": 32, "completion_tokens": 7, "total_tokens": 39}}])
    try:
        with client.execution("support-flow", model="gpt-4o-mini", environment="dev", external_id=external_id) as ex:
            with ex.span("answer") as span:
                r = prov.complete([])
                span.record_model_call("gpt-4o-mini", {"prompt": "customer question"}, {"content": r["content"]}, usage=r["usage"])
                if tool:
                    span.record_tool_call(tool, {"order_id": "A-1042"}, result={"status": "shipped"})
                if fail:
                    raise RuntimeError("downstream timeout (seeded)")
            ex.output = r["content"]
    except RuntimeError:
        pass  # seeded error execution: SDK records it and re-raises; we swallow here]


record("demo-refund-ok", "Your refund was issued today.", tool="refund_lookup")
record("demo-shipping-ok", "Order A-1042 shipped yesterday.", tool="order_lookup")
record("demo-regression", "I cannot help with that.")
record("demo-error", "unused", fail=True)
client.close()

exs = httpx.get(f"{BASE}/v1/projects/{PID}/executions?limit=20", headers=H).json()["executions"]
by_ext = {e["external_id"]: e for e in exs}
print("executions:", {k: v["status"] for k, v in by_ext.items()})

ds = httpx.post(f"{BASE}/v1/projects/{PID}/datasets", headers=H, json={"name": "demo-regression-suite"}).json()
did = ds["id"]
ver = httpx.post(f"{BASE}/v1/projects/{PID}/datasets/{did}/versions", headers=H, json={"cases": [
    {"case_key": "refund", "input": {"execution_external_id": "demo-refund-ok"},
     "expected": {"output": "Your refund was issued today.", "required_tool": "refund_lookup"}},
    {"case_key": "shipping", "input": {"execution_external_id": "demo-shipping-ok"},
     "expected": {"output": "Order A-1042 shipped yesterday.", "required_tool": "order_lookup"}},
]}).json()
print("dataset version:", ver["version_no"])
ids = [by_ext["demo-refund-ok"]["id"], by_ext["demo-shipping-ok"]["id"]]
run = httpx.post(f"{BASE}/v1/projects/{PID}/evaluations/run", headers=H, json={
    "dataset_version_id": ver["id"], "execution_ids": ids,
    "evaluators": [{"type": "exact_match", "config": {}}, {"type": "required_tool", "config": {}}]}).json()
print("eval metrics:", run["metrics"])
rep = httpx.post(f"{BASE}/v1/projects/{PID}/replays", headers=H, json={"execution_id": ids[0], "mode": "recorded"}).json()
print("recorded replay events:", rep["result"]["event_count"], "| side_effects:", rep["result"]["side_effects"])
gate = httpx.post(f"{BASE}/v1/projects/{PID}/gates/run", headers=H, json={
    "config": {"min_pass_rate": 0.8, "min_samples": 2, "required_evaluators": ["exact_match", "required_tool"]},
    "candidate_run_id": run["id"]}).json()
print("gate passed:", gate["passed"])
print("SEED OK")
