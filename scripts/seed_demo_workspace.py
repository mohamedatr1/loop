"""Seed a dedicated, resettable DEMO workspace with realistic synthetic data.

All demo records are generated through the real SDK + backend API (no
hardcoded UI metrics) and are clearly labeled DEMO / synthetic. The demo
project is isolated from the main project. A read-only VIEWER key is minted
for visitors (viewer keys cannot ingest/evaluate/promote — enforced server-side).

Usage:
  python scripts/seed_demo_workspace.py           # create if missing
  python scripts/seed_demo_workspace.py --reset   # delete old demo project, reseed fresh
"""
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
import httpx
from loop_sdk import LoopClient

B = "http://127.0.0.1:8000"
ROOT = os.path.join(os.path.dirname(__file__), "..")
CREDS = os.path.join(ROOT, "demo-creds.txt")
reset = "--reset" in sys.argv


def load_creds():
    if not os.path.exists(CREDS):
        return None
    out = {}
    for line in open(CREDS):
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


if reset and os.path.exists(CREDS):
    old = load_creds()
    if old and old.get("owner_key"):
        r = httpx.request("DELETE", f"{B}/v1/projects/{old['project_id']}",
                          headers={"Authorization": f"Bearer {old['owner_key']}"}, timeout=15)
        print("reset: old demo project deleted:", r.status_code)
    os.remove(CREDS)

if os.path.exists(CREDS) and not reset:
    c = load_creds()
    print("demo workspace already seeded:", c.get("project_id"))
    print("viewer connect link:", c.get("viewer_connect_link"))
    sys.exit(0)

email = f"demo-{int(time.time())}@loop.local"
reg = httpx.post(B + "/v1/auth/register", timeout=15, json={
    "email": email, "password": "demo-password-123", "org_name": "Loop Demo",
    "project_name": "demo-workspace", "environment": "dev"})
assert reg.status_code == 201, reg.text
d = reg.json()
KEY, PID = d["api_key"], d["project"]["id"]
H = {"Authorization": f"Bearer {KEY}"}
print("demo project:", PID)

client = LoopClient(B, api_key=KEY, project_id=PID, mode="strict", background=False)


def support_ok():
    with client.execution("support-agent", model="gpt-4o-mini", environment="dev", external_id="demo-support-ok") as ex:
        with ex.span("answer") as s:
            s.record_model_call("gpt-4o-mini", {"prompt": "Where is order A-1042?"},
                                {"content": "Order A-1042 has been shipped via DHL."},
                                usage={"prompt_tokens": 42, "completion_tokens": 18, "total_tokens": 60})
            s.record_tool_call("get_order_status", {"order_id": "A-1042"},
                               result={"order_id": "A-1042", "status": "shipped", "carrier": "DHL"})
        ex.output = "Order A-1042 has been shipped via DHL."


def support_retry():
    with client.execution("support-agent", model="gpt-4o-mini", environment="dev", external_id="demo-support-retry") as ex:
        with ex.span("answer") as s:
            s.record_model_call("gpt-4o-mini", {"prompt": "Where is order A-1042?"},
                                {"content": "Let me check."}, usage={"prompt_tokens": 40, "completion_tokens": 6, "total_tokens": 46})
            s.record_tool_call("get_order_status", {"order_id": "A-1042"}, error="timeout after 2000ms")
            s.record_note("retrying with backoff")
            s.record_tool_call("get_order_status", {"order_id": "A-1042"},
                               result={"order_id": "A-1042", "status": "shipped", "carrier": "DHL"})
        ex.output = "Order A-1042 has shipped (after one retry)."


def refund_regression():
    with client.execution("support-agent", model="gpt-4o-mini", environment="dev", external_id="demo-refund-regression") as ex:
        with ex.span("answer") as s:
            s.record_model_call("gpt-4o-mini", {"prompt": "Refund order A-1042"},
                                {"content": "I cannot process that request."},
                                usage={"prompt_tokens": 35, "completion_tokens": 9, "total_tokens": 44})
        ex.output = "I cannot process that request."


def research_ok():
    with client.execution("research-agent", model="claude-3-5-sonnet", environment="staging", external_id="demo-research-ok") as ex:
        with ex.span("plan") as s:
            s.record_model_call("claude-3-5-sonnet", {"prompt": "Summarize fusion regulation"},
                                {"content": "Planning search."}, usage={"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150})
        with ex.span("synthesize") as s:
            s.record_tool_call("web_search", {"q": "fusion regulation 2026"}, result={"hits": 7})
            s.record_model_call("claude-3-5-sonnet", {"prompt": "synthesize"},
                                {"content": "Fusion startups must file annual safety reports."},
                                usage={"prompt_tokens": 300, "completion_tokens": 42, "total_tokens": 342})
        ex.output = "Fusion startups must file annual safety reports."


def coding_timeout():
    try:
        with client.execution("coding-agent", model="gpt-4o", environment="dev", external_id="demo-coding-timeout") as ex:
            with ex.span("build") as s:
                s.record_tool_call("build_server", {"target": "tests"}, error="timeout after 30000ms")
                raise RuntimeError("tool timeout: build_server exceeded 30s budget")
    except RuntimeError:
        pass  # recorded as error execution by the SDK


def support_eu():
    with client.execution("support-agent", model="gpt-4o", environment="eu-prod", external_id="demo-support-eu") as ex:
        with ex.span("answer") as s:
            s.record_tool_call("get_order_status", {"order_id": "A-1042"},
                               result={"order_id": "A-1042", "status": "shipped"})
            s.record_model_call("gpt-4o", {"prompt": "Ou est ma commande A-1042 ?"},
                                {"content": "Commande A-1042 expediee."},
                                usage={"prompt_tokens": 51, "completion_tokens": 12, "total_tokens": 63})
        ex.output = "Commande A-1042 expediee."


for fn in (support_ok, support_retry, refund_regression, research_ok, coding_timeout, support_eu):
    fn()
client.close()
print("recorded 6 demo executions (delivered events:", client.delivered_events, ")")

exs = httpx.get(f"{B}/v1/projects/{PID}/executions?limit=20", headers=H, timeout=10).json()["executions"]
by_ext = {e["external_id"]: e for e in exs}

ds = httpx.post(f"{B}/v1/projects/{PID}/datasets", headers=H, json={"name": "demo-support-suite"}).json()
did = ds["id"]
outs = {e["external_id"]: e.get("output") for e in exs}
ver = httpx.post(f"{B}/v1/projects/{PID}/datasets/{did}/versions", headers=H, json={
    "provenance": {"source": "seed_demo_workspace (synthetic)"},
    "cases": [
        {"case_key": "order-status", "input": {"execution_external_id": "demo-support-ok"},
         "expected": {"output": outs["demo-support-ok"], "required_tool": "get_order_status"}, "tags": ["demo"]},
        {"case_key": "research-summary", "input": {"execution_external_id": "demo-research-ok"},
         "expected": {"output": outs["demo-research-ok"], "required_tool": "web_search"}, "tags": ["demo"]},
    ]}).json()
print("dataset version:", ver.get("version_no"))

good_ids = [by_ext["demo-support-ok"]["id"], by_ext["demo-research-ok"]["id"]]
run_good = httpx.post(f"{B}/v1/projects/{PID}/evaluations/run", headers=H, timeout=30, json={
    "dataset_version_id": ver["id"], "execution_ids": good_ids,
    "evaluators": [{"type": "exact_match", "config": {}}, {"type": "required_tool", "config": {}}]}).json()
print("good eval pass rate:", run_good["metrics"]["deterministic_pass_rate"])

run_bad = httpx.post(f"{B}/v1/projects/{PID}/evaluations/run", headers=H, timeout=30, json={
    "execution_ids": [by_ext["demo-refund-regression"]["id"]],
    "evaluators": [{"type": "exact_match", "config": {"expected": outs["demo-support-ok"]}},
                   {"type": "required_tool", "config": {"tool": "get_order_status"}}]}).json()
print("regression eval pass rate:", run_bad["metrics"]["deterministic_pass_rate"])

rep = httpx.post(f"{B}/v1/projects/{PID}/replays", headers=H, timeout=30,
                 json={"execution_id": good_ids[0], "mode": "recorded"}).json()
print("recorded replay events:", rep["result"]["event_count"], "side_effects:", rep["result"]["side_effects"])
live = httpx.post(f"{B}/v1/projects/{PID}/replays", headers=H, timeout=30, json={
    "execution_id": by_ext["demo-support-retry"]["id"], "mode": "live", "approved": True,
    "config": {"tool_allowlist": []}}).json()
print("live sim blocked tools:", live["result"]["blocked_tools"], "external calls:", live["result"]["external_calls_made"])

cmp_ = httpx.post(f"{B}/v1/projects/{PID}/compare", headers=H, timeout=30, json={
    "baseline_execution_id": good_ids[0], "candidate_execution_id": by_ext["demo-refund-regression"]["id"]}).json()
print("compare diverged (expected True):", cmp_["diff"]["diverged"])

gate_good = httpx.post(f"{B}/v1/projects/{PID}/gates/run", headers=H, timeout=30, json={
    "config": {"min_pass_rate": 0.8, "min_samples": 1}, "candidate_run_id": run_good["id"]}).json()
gate_bad = httpx.post(f"{B}/v1/projects/{PID}/gates/run", headers=H, timeout=30, json={
    "config": {"min_pass_rate": 0.8, "max_regression_rate": 0.1}, "candidate_run_id": run_bad["id"],
    "baseline_run_id": run_good["id"]}).json()
print("gate good (expected True):", gate_good["passed"], "| gate regressed (expected False):", gate_bad["passed"])

sch = httpx.post(f"{B}/v1/projects/{PID}/schedules", headers=H, timeout=30, json={
    "name": "demo-nightly", "dataset_version_id": ver["id"], "execution_ids": good_ids,
    "evaluators": [{"type": "exact_match", "config": {}}], "enabled": True})
print("schedule created:", sch.status_code)
due = httpx.post(f"{B}/v1/projects/{PID}/schedules/run-due", headers=H, timeout=60, json={})
print("schedule run-due ran:", due.json().get("ran"))

viewer = httpx.post(f"{B}/v1/projects/{PID}/api-keys", headers=H, timeout=10,
                    json={"name": "demo-viewer", "role": "viewer"}).json()
link = f"http://localhost:3000/?loop_key={viewer['api_key']}&loop_project={PID}"
with open(CREDS, "w") as f:
    f.write("DEMO workspace (synthetic data — safe to share, read-only viewer link below)\n")
    f.write(f"project_id: {PID}\nowner_key: {KEY}\nviewer_key: {viewer['api_key']}\nviewer_connect_link: {link}\n")
print("viewer connect link:", link)
print("SEED DEMO OK")
