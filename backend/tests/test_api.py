from conftest import make_execution


def test_health_and_ready(client):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").json()["status"] == "ready"


def test_unauthenticated_rejected(client):
    assert client.get("/v1/projects").status_code == 401


def test_ingest_and_dedupe_and_order(client, boot):
    out = make_execution(client, boot, "exec-a", "hello world")
    assert out["accepted"] == 3 and out["acknowledged_persistence"] is True
    eid = out["execution_id"]
    # duplicate redelivery of same client_event_ids
    r = client.post(f"/v1/projects/{boot['project_id']}/executions/ingest", headers=boot["headers"], json={
        "execution": {"external_id": "exec-a"}, "events": [
            {"client_event_id": "exec-a-1", "sequence_no": 1, "type": "execution.start", "span_id": "root", "payload": {}}]})
    assert r.json()["deduplicated"] == 1 and r.json()["accepted"] == 0
    ev = client.get(f"/v1/projects/{boot['project_id']}/executions/{eid}/events", headers=boot["headers"]).json()
    seqs = [e["sequence_no"] for e in ev["events"]]
    assert seqs == sorted(seqs) == [1, 2, 3]
    detail = client.get(f"/v1/projects/{boot['project_id']}/executions/{eid}", headers=boot["headers"]).json()
    assert detail["output"] == "hello world" and detail["total_tokens"] == 15
    assert detail["total_cost_usd"] is not None  # gpt-4o-mini pricing applied, flagged estimated
    assert detail["cost_estimated"] is True


def test_malformed_events_quarantined(client, boot):
    r = client.post(f"/v1/projects/{boot['project_id']}/executions/ingest", headers=boot["headers"], json={
        "execution": {"external_id": "exec-bad"}, "events": [
            {"client_event_id": "bad-1", "sequence_no": 1, "type": "bogus.type", "payload": {}},
            {"client_event_id": "bad-2", "sequence_no": 2, "type": "note", "schema_version": 99, "payload": {}},
            {"client_event_id": "bad-3", "sequence_no": 3, "type": "note", "payload": {"note": "fine"}}]})
    d = r.json()
    assert d["accepted"] == 1 and len(d["quarantined"]) == 2


def test_secret_redaction_before_persistence(client, boot):
    make_execution(client, boot, "exec-secret", "token=supersecretvalue123", events_extra=[
        {"client_event_id": "exec-secret-t", "sequence_no": 3, "type": "tool.request", "span_id": "root", "name": "lookup",
         "payload": {"tool_name": "lookup", "arguments": {"api_key": "sk-abcdefgh12345678", "q": "order 1"}}}])
    eid = client.get(f"/v1/projects/{boot['project_id']}/executions?agent_name=support-flow", headers=boot["headers"]).json()["executions"]
    target = [e for e in eid if e["external_id"] == "exec-secret"][0]
    evs = client.get(f"/v1/projects/{boot['project_id']}/executions/{target['id']}/events", headers=boot["headers"]).json()["events"]
    blob = str(evs)
    assert "sk-abcdefgh" not in blob and "[REDACTED]" in blob


def test_tenant_isolation_and_viewer_readonly(client, boot):
    # viewer key for same project: can read, cannot ingest
    r = client.post(f"/v1/projects/{boot['project_id']}/api-keys", headers=boot["headers"], json={"name": "viewer1", "role": "viewer"})
    assert r.status_code == 201, r.text
    vh = {"Authorization": f"Bearer {r.json()['api_key']}"}
    assert client.get(f"/v1/projects/{boot['project_id']}/executions", headers=vh).status_code == 200
    r2 = client.post(f"/v1/projects/{boot['project_id']}/executions/ingest", headers=vh,
                     json={"execution": {"external_id": "should-fail"}, "events": []})
    assert r2.status_code == 403
    # cross-project: same key against a foreign project id must 403
    assert client.get("/v1/projects/does-not-exist/executions", headers=vh).status_code == 403
    assert client.get(f"/v1/projects/{boot['project_id']}/executions", headers={"Authorization": "Bearer lp_invalid"}).status_code == 401


def test_revoked_key_rejected(client, boot):
    r = client.post(f"/v1/projects/{boot['project_id']}/api-keys", headers=boot["headers"], json={"name": "temp", "role": "member"})
    kid, raw = r.json()["id"], r.json()["api_key"]
    th = {"Authorization": f"Bearer {raw}"}
    assert client.get(f"/v1/projects/{boot['project_id']}/executions", headers=th).status_code == 200
    assert client.delete(f"/v1/projects/{boot['project_id']}/api-keys/{kid}", headers=boot["headers"]).status_code == 200
    assert client.get(f"/v1/projects/{boot['project_id']}/executions", headers=th).status_code == 401


def test_dataset_versioning_immutable(client, boot):
    r = client.post(f"/v1/projects/{boot['project_id']}/datasets", headers=boot["headers"], json={"name": "regression-suite"})
    did = r.json()["id"]
    v1 = client.post(f"/v1/projects/{boot['project_id']}/datasets/{did}/versions", headers=boot["headers"], json={
        "cases": [{"case_key": "c1", "input": {"execution_external_id": "exec-a"}, "expected": {"output": "hello world"}}]})
    assert v1.status_code == 201 and v1.json()["version_no"] == 1
    v2 = client.post(f"/v1/projects/{boot['project_id']}/datasets/{did}/versions", headers=boot["headers"], json={
        "cases": [{"case_key": "c1", "input": {"execution_external_id": "exec-a"}, "expected": {"output": "CHANGED"}}]})
    assert v2.json()["version_no"] == 2
    got = client.get(f"/v1/projects/{boot['project_id']}/datasets/{did}/versions/{v1.json()['id']}", headers=boot["headers"]).json()
    assert got["cases"][0]["expected"]["output"] == "hello world"  # v1 unchanged


def test_retention_dry_run(client, boot):
    r = client.post(f"/v1/projects/{boot['project_id']}/retention/run", headers=boot["headers"], json={"dry_run": True})
    assert r.status_code == 200 and r.json()["dry_run"] is True
