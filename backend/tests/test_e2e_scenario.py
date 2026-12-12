"""Full workflow: SDK record -> dataset from captured case -> deterministic eval ->
recorded replay -> introduce regression -> gate FAILS -> fix -> gate PASSES.
Also CLI gate exit codes via monkeypatched transport."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sdk"))
import httpx
from loop_sdk import FakeProvider, LoopClient
from conftest import make_execution


import threading
import uvicorn


def serve(client):
    config = uvicorn.Config(client.app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started and server.servers:
            port = server.servers[0].sockets[0].getsockname()[1]
            return f"http://127.0.0.1:{port}", server
        threading.Event().wait(0.05)
    raise RuntimeError("test server did not start")


def _sdk(client, boot):
    base_url, _srv = serve(client)
    return LoopClient(base_url, api_key=boot["api_key"], project_id=boot["project_id"],
                      mode="strict", background=False)


def test_full_scenario(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    # 1. Record a real (fake-provider) execution through the SDK
    sdk = _sdk(client, boot)
    provider = FakeProvider([{"content": "refund issued", "usage": {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24}}])
    with sdk.execution("support-flow", model="gpt-4o-mini", external_id="e2e-good") as ex:
        with ex.span("answer") as span:
            resp = provider.complete([{"role": "user", "content": "refund?"}])
            span.record_model_call("gpt-4o-mini", {"messages": 1}, {"content": resp["content"]}, usage=resp["usage"])
            span.record_tool_call("refund_lookup", {"order": "A1"}, result={"status": "refunded"})
        ex.output = resp["content"]
    sdk.close()
    exs = client.get(f"/v1/projects/{pid}/executions", headers=H).json()["executions"]
    good = [e for e in exs if e["external_id"] == "e2e-good"][0]
    assert good["status"] == "finished" and good["output"] == "refund issued"

    # 2. Dataset from the captured case (versioned)
    ds = client.post(f"/v1/projects/{pid}/datasets", headers=H, json={"name": "e2e-suite"}).json()
    dsid = ds.get("id") or [d for d in client.get(f"/v1/projects/{pid}/datasets", headers=H).json()["datasets"] if d["name"] == "e2e-suite"][0]["id"]
    ver = client.post(f"/v1/projects/{pid}/datasets/{dsid}/versions", headers=H, json={"cases": [
        {"case_key": "refund-case", "input": {"execution_external_id": "e2e-good"},
         "expected": {"output": "refund issued", "required_tool": "refund_lookup"}}]}).json()
    assert ver["version_no"] >= 1

    # 3. Deterministic evaluation passes
    evs = [{"type": "exact_match", "config": {}}, {"type": "required_tool", "config": {}}]
    run1 = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "dataset_version_id": ver["id"], "execution_ids": [good["id"]], "evaluators": evs}).json()
    assert run1["metrics"]["deterministic_pass_rate"] == 1.0

    # 4. Recorded replay: pure reconstruction, no side effects
    rep = client.post(f"/v1/projects/{pid}/replays", headers=H, json={"execution_id": good["id"], "mode": "recorded"}).json()
    assert rep["result"]["side_effects"] == "none" and rep["result"]["counts"]["tool_calls"] == 1
    # live without approval is refused
    assert client.post(f"/v1/projects/{pid}/replays", headers=H,
                       json={"execution_id": good["id"], "mode": "live", "config": {}}).status_code == 403
    live = client.post(f"/v1/projects/{pid}/replays", headers=H, json={
        "execution_id": good["id"], "mode": "live", "approved": True, "config": {"tool_allowlist": ["other_tool"]}}).json()
    assert live["result"]["external_calls_made"] == 0 and "refund_lookup" in live["result"]["blocked_tools"]

    # 5. Introduce a regression: different output, missing required tool
    bad_out = make_execution(client, boot, "e2e-bad", "I cannot help")
    bad = [e for e in client.get(f"/v1/projects/{pid}/executions", headers=H).json()["executions"] if e["external_id"] == "e2e-bad"][0]
    cmp_ = client.post(f"/v1/projects/{pid}/compare", headers=H, json={
        "baseline_execution_id": good["id"], "candidate_execution_id": bad["id"]}).json()
    assert cmp_["diff"]["diverged"] is True and "refund_lookup" in cmp_["diff"]["missing_tools"]
    run2 = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "dataset_version_id": ver["id"], "execution_ids": [bad["id"]], "evaluators": evs}).json()
    gate_cfg = {"min_pass_rate": 0.8, "max_regression_rate": 0.1, "min_samples": 1, "required_evaluators": ["exact_match", "required_tool"]}
    g_fail = client.post(f"/v1/projects/{pid}/gates/run", headers=H, json={
        "config": gate_cfg, "candidate_run_id": run2["id"], "baseline_run_id": run1["id"]}).json()
    assert g_fail["passed"] is False

    # 6. Fix: gate passes again on the good run (vs itself as baseline sanity)
    g_pass = client.post(f"/v1/projects/{pid}/gates/run", headers=H, json={
        "config": {"min_pass_rate": 0.8, "min_samples": 1}, "candidate_run_id": run1["id"]}).json()
    assert g_pass["passed"] is True

    # gate with missing candidate run fails closed
    g_missing = client.post(f"/v1/projects/{pid}/gates/run", headers=H, json={
        "config": gate_cfg, "candidate_run_id": "nope"}).json()
    assert g_missing["passed"] is False


def test_cli_gate_exit_codes(client, boot, monkeypatch, tmp_path):
    import app.cli as cli
    base_url, _srv = serve(client)
    common = ["--base-url", base_url, "--api-key", boot["api_key"], "--project", boot["project_id"]]
    # doctor works and exits 0
    assert cli.main(common + ["doctor"]) == 0
    assert cli.main(common + ["--json", "projects", "list"]) == 0
    # gate with missing run -> exit 1 (failed check, not crash)
    cfg = tmp_path / "gate.yaml"
    cfg.write_text("gate:\n  min_pass_rate: 0.9\n")
    code = cli.main(common + ["gate", "run", "--config", str(cfg), "--candidate-run", "missing-run"])
    assert code == 1
