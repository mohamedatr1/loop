"""Accounts (register/login), webhooks (signed), security headers."""
import hashlib, hmac, json
import httpx
import pytest
from fastapi.testclient import TestClient
from conftest import make_execution


@pytest.fixture()
def iso(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.db import make_engine
    from app.main import create_app
    monkeypatch.setenv("LOOP_ALLOW_REGISTRATION", "true")
    get_settings.cache_clear()
    engine = make_engine(f"sqlite:///{tmp_path}/acc.db")
    app = create_app(engine)
    yield TestClient(app)
    get_settings.cache_clear()


def test_register_login_flow(iso):
    c = iso
    r = c.post("/v1/auth/register", json={
        "email": "dev@example.com", "password": "correct-horse-1",
        "org_name": "Acme", "project_name": "agent-proj"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["api_key"].startswith("lp_")
    pid = d["project"]["id"]
    # registration key works
    assert c.get(f"/v1/projects/{pid}/executions", headers={"Authorization": f"Bearer {d['api_key']}"}).status_code == 200
    # duplicate registration rejected
    assert c.post("/v1/auth/register", json={"email": "dev@example.com", "password": "correct-horse-1"}).status_code == 409
    # wrong password rejected
    assert c.post("/v1/auth/login", json={"email": "dev@example.com", "password": "wrong-password"}).status_code == 401
    # correct login mints a fresh working key
    ok = c.post("/v1/auth/login", json={"email": "dev@example.com", "password": "correct-horse-1"})
    assert ok.status_code == 200, ok.text
    kd = ok.json()
    assert kd["project_id"] == pid and kd["api_key"].startswith("lp_")
    assert c.get(f"/v1/projects/{pid}/executions", headers={"Authorization": f"Bearer {kd['api_key']}"}).status_code == 200
    # password stored hashed, never plaintext
    from app.db import SessionLocal
    import os, sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from app import models
    db = SessionLocal(bind=c.app.state.engine)
    u = db.query(models.User).filter_by(email="dev@example.com").first()
    assert u.password_hash and "correct-horse" not in u.password_hash and u.password_hash.startswith("pbkdf2_sha256$")


def test_registration_disabled_by_default(client, boot):
    # shared app has registration disabled (default)
    r = client.post("/v1/auth/register", json={"email": "x@y.z", "password": "long-enough-1"})
    assert r.status_code == 403


def test_security_headers(client):
    r = client.get("/health")
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
    assert "frame-ancestors 'none'" in r.headers.get("content-security-policy", "")


def test_webhook_signed_on_gate(client, boot, monkeypatch):
    monkeypatch.setenv("LOOP_ALLOW_PRIVATE_DESTINATIONS", "true")  # fake hook host in tests
    pid, H = boot["project_id"], boot["headers"]
    captured = {}

    def handler(request: httpx.Request):
        captured["body"] = request.content
        captured["sig"] = request.headers.get("x-loop-signature")
        return httpx.Response(200, json={"ok": True})

    client.app.state.webhook_transport = httpx.MockTransport(handler)
    r = client.put(f"/v1/projects/{pid}/webhook", headers=H, json={
        "url": "https://hooks.example.test/loop", "secret": "whsec_test_1", "events": ["gate.completed"]})
    assert r.status_code == 200, r.text
    out = make_execution(client, boot, "wh-exec", "hello world")
    run = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "execution_ids": [out["execution_id"]],
        "evaluators": [{"type": "exact_match", "config": {"expected": "hello world"}}]}).json()
    gate = client.post(f"/v1/projects/{pid}/gates/run", headers=H, json={
        "config": {"min_pass_rate": 0.8}, "candidate_run_id": run["id"]}).json()
    assert gate["passed"] is True and gate["webhook"]["delivered"] is True
    body = captured["body"]
    expect = "sha256=" + hmac.new(b"whsec_test_1", body, hashlib.sha256).hexdigest()
    assert captured["sig"] == expect
    payload = json.loads(body)
    assert payload["event"] == "gate.completed" and payload["passed"] is True and "Loop quality gate PASSED" in payload["text"]
    # test ping also signed + delivered
    ping = client.post(f"/v1/projects/{pid}/webhook/test", headers=H)
    assert ping.json()["delivered"] is True
    client.app.state.webhook_transport = None
