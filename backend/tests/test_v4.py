"""Password reset flow + execution search."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from fastapi.testclient import TestClient
from conftest import make_execution


@pytest.fixture()
def iso(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.db import make_engine
    from app.main import create_app
    monkeypatch.setenv("LOOP_ALLOW_REGISTRATION", "true")
    monkeypatch.setenv("LOOP_EXPOSE_RESET_TOKEN", "true")
    get_settings.cache_clear()
    engine = make_engine(f"sqlite:///{tmp_path}/reset.db")
    app = create_app(engine)
    yield TestClient(app)
    get_settings.cache_clear()


def test_password_reset_flow(iso):
    c = iso
    r = c.post("/v1/auth/register", json={"email": "reset@example.com", "password": "old-password-1",
                                          "org_name": "R", "project_name": "rp"})
    assert r.status_code == 201, r.text
    # unknown email: generic success, no token
    ghost = c.post("/v1/auth/forgot-password", json={"email": "ghost@example.com"})
    assert ghost.status_code == 200 and "reset_token" not in ghost.json()
    # known email (dev expose mode): token returned
    f = c.post("/v1/auth/forgot-password", json={"email": "reset@example.com"})
    assert f.status_code == 200 and f.json().get("reset_token"), f.text
    token = f.json()["reset_token"]
    # wrong token rejected
    assert c.post("/v1/auth/reset-password", json={"token": "wrong", "new_password": "new-password-2"}).status_code == 400
    # short password rejected
    assert c.post("/v1/auth/reset-password", json={"token": token, "new_password": "short"}).status_code == 422
    # correct reset works; token single-use
    assert c.post("/v1/auth/reset-password", json={"token": token, "new_password": "new-password-2"}).status_code == 200
    assert c.post("/v1/auth/reset-password", json={"token": token, "new_password": "another-pass-3"}).status_code == 400
    # old password dead, new password works
    assert c.post("/v1/auth/login", json={"email": "reset@example.com", "password": "old-password-1"}).status_code == 401
    assert c.post("/v1/auth/login", json={"email": "reset@example.com", "password": "new-password-2"}).status_code == 200


def test_register_rate_limited(iso):
    c = iso
    codes = []
    for _ in range(12):
        r = c.post("/v1/auth/register", json={"email": "flood@example.com", "password": "password-123",
                                              "org_name": "F", "project_name": "fp"})
        codes.append(r.status_code)
    assert 201 in codes and 429 in codes, codes


def test_execution_search(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    make_execution(client, boot, "searchable-xyz-1", "find me")
    hits = client.get(f"/v1/projects/{pid}/executions?q=searchable-xyz", headers=H).json()
    assert hits["total"] == 1 and hits["executions"][0]["external_id"] == "searchable-xyz-1"
    none = client.get(f"/v1/projects/{pid}/executions?q=no-such-thing-zzz", headers=H).json()
    assert none["total"] == 0
