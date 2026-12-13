"""Schedules, quotas, org projects, multi-project login, OIDC, evaluation webhooks."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import httpx
import pytest
from fastapi.testclient import TestClient
from conftest import make_execution


def test_promote_and_metrics(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    out = make_execution(client, boot, "promote-me", "promoted output", events_extra=[
        {"client_event_id": "promote-me-t", "sequence_no": 3, "type": "tool.request", "span_id": "root", "name": "lookup",
         "payload": {"tool_name": "lookup", "arguments": {"q": "x"}}}])
    r = client.post(f"/v1/projects/{pid}/executions/{out['execution_id']}/promote", headers=H, json={})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["dataset_name"] == "promoted-cases" and d["case_key"] == "promote-me"
    ver = client.get(f"/v1/projects/{pid}/datasets/{d['dataset_id']}/versions/{d['dataset_version_id']}", headers=H).json()
    case = ver["cases"][0]
    assert case["expected"]["output"] == "promoted output" and case["expected"]["required_tool"] == "lookup"
    # second promote of same case conflicts
    assert client.post(f"/v1/projects/{pid}/executions/{out['execution_id']}/promote", headers=H, json={}).status_code == 409
    # promoted case evaluates green through the normal path
    run = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "dataset_version_id": d["dataset_version_id"], "execution_ids": [out["execution_id"]],
        "evaluators": [{"type": "exact_match", "config": {}}, {"type": "required_tool", "config": {}}]}).json()
    assert run["metrics"]["deterministic_pass_rate"] == 1.0
    # metrics endpoint: authenticated (API key or LOOP_METRICS_TOKEN)
    assert client.get("/metrics").status_code == 401
    m = client.get("/metrics", headers=H)
    assert m.status_code == 200 and "loop_executions_total" in m.text and "loop_events_total" in m.text


def test_org_projects_and_quota(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    me = client.get(f"/v1/projects/{pid}", headers=H).json()
    org = client.get(f"/v1/organizations/{me['org_id']}/projects", headers=H)
    assert org.status_code == 200
    assert any(p["id"] == pid for p in org.json()["projects"])
    assert client.get("/v1/organizations/not-an-org/projects", headers=H).status_code == 403
    # quota: set to current_count + 1, one more execution allowed, next rejected
    total = client.get(f"/v1/projects/{pid}/executions?limit=1", headers=H).json()["total"]
    r = client.put(f"/v1/projects/{pid}/quota", headers=H, json={"monthly_quota": total + 1})
    assert r.status_code == 200, r.text
    try:
        ok = make_execution(client, boot, "quota-ok-1", "within quota")
        assert ok["accepted"] >= 1
        r2 = client.post(f"/v1/projects/{pid}/executions/ingest", headers=H, json={
            "execution": {"external_id": "quota-over"}, "events": [
                {"client_event_id": "quota-over-1", "sequence_no": 1, "type": "note", "payload": {}}]})
        assert r2.status_code == 429 and r2.json()["error"]["code"] == "quota_exceeded"
    finally:
        client.put(f"/v1/projects/{pid}/quota", headers=H, json={"monthly_quota": None})


def test_schedules_and_run_due(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    out = make_execution(client, boot, "sched-exec", "scheduled hello")
    sch = client.post(f"/v1/projects/{pid}/schedules", headers=H, json={
        "name": "nightly-check", "execution_ids": [out["execution_id"]],
        "evaluators": [{"type": "exact_match", "config": {"expected": "scheduled hello"}}]})
    assert sch.status_code == 201, sch.text
    lst = client.get(f"/v1/projects/{pid}/schedules", headers=H).json()["schedules"]
    assert any(s["name"] == "nightly-check" for s in lst)
    due = client.post(f"/v1/projects/{pid}/schedules/run-due", headers=H, json={})
    assert due.status_code == 200, due.text
    res = [r for r in due.json()["results"] if r["schedule"] == "nightly-check"][0]
    assert res["ok"] is True and res["metrics"]["deterministic_pass_rate"] == 1.0
    sid = [s for s in lst if s["name"] == "nightly-check"][0]["id"]
    assert client.delete(f"/v1/projects/{pid}/schedules/{sid}", headers=H).status_code == 200


def test_evaluation_completed_webhook(client, boot, monkeypatch):
    monkeypatch.setenv("LOOP_ALLOW_PRIVATE_DESTINATIONS", "true")  # fake hook host in tests
    pid, H = boot["project_id"], boot["headers"]
    captured = {}
    def handler(request: httpx.Request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True})
    client.app.state.webhook_transport = httpx.MockTransport(handler)
    try:
        client.put(f"/v1/projects/{pid}/webhook", headers=H, json={
            "url": "https://hooks.example.test/eval", "secret": "s3cr3t", "events": ["evaluation.completed"]})
        out = make_execution(client, boot, "evwh-exec", "ping")
        run = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
            "execution_ids": [out["execution_id"]],
            "evaluators": [{"type": "exact_match", "config": {"expected": "ping"}}]}).json()
        assert run["webhook"]["delivered"] is True
        assert captured["body"]["event"] == "evaluation.completed"
    finally:
        client.app.state.webhook_transport = None
        client.put(f"/v1/projects/{pid}/webhook", headers=H, json={"url": "https://hooks.example.test/loop", "secret": "whsec_test_1", "events": ["gate.completed"]})


@pytest.fixture()
def iso_oidc(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.db import make_engine
    from app.main import create_app
    monkeypatch.setenv("LOOP_OIDC_ISSUER", "https://idp.example.test")
    monkeypatch.setenv("LOOP_OIDC_CLIENT_ID", "loop-client")
    monkeypatch.setenv("LOOP_OIDC_CLIENT_SECRET", "oidc-secret")
    monkeypatch.setenv("LOOP_OIDC_REDIRECT_URI", "http://localhost:3000/auth/callback")
    get_settings.cache_clear()
    engine = make_engine(f"sqlite:///{tmp_path}/oidc.db")
    app = create_app(engine)

    def handler(request: httpx.Request):
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "tok-123"})
        if request.url.path.endswith("/userinfo"):
            assert request.headers.get("authorization") == "Bearer tok-123"
            return httpx.Response(200, json={"sub": "user-42", "email": "sso@example.com"})
        return httpx.Response(404, json={})

    app.state.oidc_transport = httpx.MockTransport(handler)
    yield TestClient(app)
    get_settings.cache_clear()


def test_oidc_flow(iso_oidc):
    c = iso_oidc
    au = c.get("/v1/auth/oidc/authorize-url")
    assert au.status_code == 200, au.text
    d = au.json()
    assert "idp.example.test/authorize" in d["authorize_url"] and d["state"]
    # bad state rejected
    bad = c.post("/v1/auth/oidc/callback", json={"code": "abc", "state": "wrong-state"})
    assert bad.status_code == 400
    ok = c.post("/v1/auth/oidc/callback", json={"code": "abc", "state": d["state"]})
    assert ok.status_code == 200, ok.text
    kd = ok.json()
    assert kd["api_key"].startswith("lp_") and kd["user"]["email"] == "sso@example.com"
    # second login reuses the same user (no duplicate)
    au2 = c.get("/v1/auth/oidc/authorize-url").json()
    ok2 = c.post("/v1/auth/oidc/callback", json={"code": "abc", "state": au2["state"]})
    assert ok2.json()["user"]["id"] == kd["user"]["id"]


def test_login_returns_multiple_project_keys(iso_oidc):
    # inside the OIDC app DB: create user with password + two memberships directly
    c = iso_oidc
    from app import models
    from app.security import hash_password, mint_key
    from sqlalchemy.orm import sessionmaker
    db = sessionmaker(bind=c.app.state.engine)()
    org = models.Organization(name="Multi"); db.add(org); db.flush()
    user = models.User(org_id=org.id, email="multi@example.com", password_hash=hash_password("password-123")); db.add(user); db.flush()
    keys = {}
    for pname in ("proj-a", "proj-b"):
        p = models.Project(org_id=org.id, name=pname); db.add(p); db.flush()
        db.add(models.ProjectMember(project_id=p.id, user_id=user.id, role="owner"))
        db.add(models.Environment(project_id=p.id, name="dev"))
        raw, h, prefix = mint_key()
        db.add(models.ApiCredential(project_id=p.id, user_id=user.id, name="seed", key_hash=h, prefix=prefix, role="owner"))
        keys[p.id] = raw
    db.commit(); db.close()
    login = c.post("/v1/auth/login", json={"email": "multi@example.com", "password": "password-123"})
    assert login.status_code == 200, login.text
    d = login.json()
    assert len(d["projects"]) == 2
    for p in d["projects"]:
        r = c.get(f"/v1/projects/{p['project_id']}/executions", headers={"Authorization": f"Bearer {p['api_key']}"})
        assert r.status_code == 200
