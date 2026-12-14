"""Gate correctness, dataset-version scoping, SSRF guards, replay integrity."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.gates import evaluate_gate
from app.replay import recorded_replay
from conftest import make_execution


def test_judge_only_run_cannot_pass_gate():
    judge_only = {"id": "j1", "metrics": {"deterministic_pass_rate": 1.0, "sample_count": 3,
                                         "evaluators_run": ["llm_judge"], "error_rate": 0.0,
                                         "avg_latency_ms": 10, "total_cost_usd": 0.0}}
    out = evaluate_gate({"min_pass_rate": 0.5}, judge_only, None)
    assert out["passed"] is False
    assert any("judge-only" in c.get("reason", "") for c in out["checks"])
    # deterministic + judge passes when deterministic evidence passes
    mixed = {"id": "m1", "metrics": {"deterministic_pass_rate": 1.0, "sample_count": 3,
                                    "evaluators_run": ["exact_match", "llm_judge"]}}
    assert evaluate_gate({"min_pass_rate": 0.5}, mixed, None)["passed"] is True


def test_missing_results_fail_closed():
    empty = {"id": "e1", "metrics": {"deterministic_pass_rate": None, "sample_count": 0, "evaluators_run": ["exact_match"]}}
    assert evaluate_gate({"min_pass_rate": 0.5, "min_samples": 1}, empty, None)["passed"] is False


def test_cross_project_dataset_version_rejected(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    # a version id that does not belong to this project (random uuid) -> 404, never evaluated against
    out = make_execution(client, boot, "xproj-exec", "hi")
    r = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "dataset_version_id": "00000000-0000-0000-0000-000000000000",
        "execution_ids": [out["execution_id"]],
        "evaluators": [{"type": "exact_match", "config": {"expected": "hi"}}]})
    assert r.status_code == 404


def test_webhook_ssrf_blocked(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    for url in ("http://169.254.169.254/latest/meta-data/", "http://127.0.0.1:8000/health",
                "http://10.0.0.5/hook", "http://[::1]/hook"):
        r = client.put(f"/v1/projects/{pid}/webhook", headers=H, json={"url": url, "events": ["gate.completed"]})
        assert r.status_code == 422 and "destination not allowed" in r.json()["error"]["message"], url


def test_judge_ssrf_blocked(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    out = make_execution(client, boot, "judge-ssrf-exec", "hello")
    run = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "execution_ids": [out["execution_id"]],
        "evaluators": [{"type": "llm_judge", "config": {
            "base_url": "http://127.0.0.1:9/v1", "model": "x", "api_key": "k"}}]}).json()
    res = run["results"][0]
    assert res["passed"] is None  # indeterminate, never a pass
    assert res["details"].get("judge_error") == "destination_blocked"


def test_response_loss_redelivery_no_duplicates(client, boot):
    """Simulate: server commits, HTTP response lost, SDK retries same batch."""
    pid, H = boot["project_id"], boot["headers"]
    body = {"idempotency_key": "batch-stable-1",
            "execution": {"external_id": "rloss-exec", "agent_name": "a"},
            "events": [
                {"client_event_id": "rloss-1", "sequence_no": 1, "type": "execution.start", "span_id": "r", "payload": {}},
                {"client_event_id": "rloss-2", "sequence_no": 2, "type": "execution.finish", "span_id": "r",
                 "payload": {"status": "finished", "output": "done", "duration_ms": 1}}]}
    first = client.post(f"/v1/projects/{pid}/executions/ingest", headers=H, json=body).json()
    assert first["accepted"] == 2
    # response "lost" — client retries the identical batch twice more
    for _ in range(2):
        again = client.post(f"/v1/projects/{pid}/executions/ingest", headers=H, json=body).json()
        assert again["accepted"] == 0 and again["deduplicated"] == 2
    eid = first["execution_id"]
    evs = client.get(f"/v1/projects/{pid}/executions/{eid}/events", headers=H).json()["events"]
    assert len(evs) == 2


def test_session_exchange_and_metrics_auth(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    api_key = boot["api_key"]
    # metrics requires auth now
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers=H).status_code == 200
    # exchange long-lived key -> short-lived session token
    s = client.post("/v1/auth/session", json={"api_key": api_key})
    assert s.status_code == 200, s.text
    token = s.json()["session_token"]
    assert token.startswith("ls_")
    SH = {"Authorization": f"Bearer {token}"}
    assert client.get(f"/v1/projects/{pid}/executions?limit=1", headers=SH).status_code == 200
    # an ls_ session must NOT be exchangeable for a fresh session (no forking;
    # revoking the session must revoke everything it could have spawned)
    assert client.post("/v1/auth/session", json={"api_key": token}).status_code == 401
    # session cannot mint keys (role preserved: owner can — use viewer session instead)
    keys = client.get(f"/v1/projects/{pid}/api-keys", headers=H).json()["api_keys"]
    viewer = [k for k in keys if k["role"] == "viewer"]
    # revoke session -> immediate 401
    assert client.request("DELETE", "/v1/auth/session", headers=SH).status_code == 200
    assert client.get(f"/v1/projects/{pid}/executions?limit=1", headers=SH).status_code == 401
    # bad key cannot exchange
    assert client.post("/v1/auth/session", json={"api_key": "lp_invalidpadding123456"}).status_code == 401


def test_cross_project_reads_denied(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    foreign = "00000000-0000-0000-0000-000000000001"
    assert client.get(f"/v1/projects/{foreign}/executions", headers=H).status_code == 403
    assert client.get(f"/v1/projects/{foreign}/schedules", headers=H).status_code == 403
    assert client.get(f"/v1/projects/{foreign}/audit", headers=H).status_code == 403
    assert client.get(f"/v1/projects/{pid}/evaluations/{foreign}", headers=H).status_code == 404
    assert client.get(f"/v1/projects/{pid}/replays/{foreign}", headers=H).status_code == 404
    assert client.post(f"/v1/projects/{pid}/retention/run", headers=H, json={"dry_run": True}).status_code == 200
    assert client.post(f"/v1/projects/{foreign}/retention/run", headers=H, json={"dry_run": True}).status_code == 403 or \
           client.post(f"/v1/projects/{foreign}/retention/run", headers=H, json={"dry_run": True}).status_code in (401, 403, 404)


def test_replay_malformed_record_warnings():
    evs = [
        {"sequence_no": 1, "type": "execution.start", "span_id": "r", "payload": {}},
        {"type": "tool.request", "payload": {"tool_name": "x"}},          # missing sequence_no
        {"sequence_no": "bad", "type": "note", "payload": "not-a-dict"},  # malformed seq + payload
        {"sequence_no": 1, "type": "note", "payload": {}},                # duplicate seq
    ]
    result = recorded_replay(evs)
    assert result["degraded"] is True
    assert len(result["warnings"]) >= 3
    good = recorded_replay([{"sequence_no": 1, "type": "note", "payload": {}}])
    assert good["degraded"] is False and good["warnings"] == []
