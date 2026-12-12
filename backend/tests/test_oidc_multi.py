"""OIDC multi-instance tests: DB-backed one-time state, PKCE, nonce, fail-closed."""
import base64, hashlib, json, os, sys, urllib.parse
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import httpx
import pytest
from fastapi.testclient import TestClient


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


@pytest.fixture()
def two_instances(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.db import make_engine
    from app.main import create_app
    monkeypatch.setenv("LOOP_OIDC_ISSUER", "https://idp.example.test")
    monkeypatch.setenv("LOOP_OIDC_CLIENT_ID", "loop-client")
    monkeypatch.setenv("LOOP_OIDC_CLIENT_SECRET", "oidc-secret")
    monkeypatch.setenv("LOOP_OIDC_REDIRECT_URI", "http://localhost:3000/auth/callback")
    get_settings.cache_clear()
    engine = make_engine(f"sqlite:///{tmp_path}/oidc-multi.db")
    app_a = create_app(engine)
    app_b = create_app(engine)
    captured = {}

    def handler(request: httpx.Request):
        if request.url.path.endswith("/token"):
            captured["token_form"] = dict(urllib.parse.parse_qsl(request.content.decode()))
            nonce = captured.get("nonce", "")
            id_token = ".".join([
                _b64url(json.dumps({"alg": "none"}).encode()),
                _b64url(json.dumps({"iss": "https://idp.example.test", "sub": "u-9", "nonce": nonce}).encode()),
                "sig",
            ])
            return httpx.Response(200, json={"access_token": "tok-9", "id_token": id_token})
        if request.url.path.endswith("/userinfo"):
            return httpx.Response(200, json={"sub": "u-9", "email": "multi@example.com"})
        return httpx.Response(404, json={})

    transport = httpx.MockTransport(handler)
    app_a.state.oidc_transport = transport
    app_b.state.oidc_transport = transport
    yield {"a": TestClient(app_a), "b": TestClient(app_b), "captured": captured, "engine": engine}
    get_settings.cache_clear()


def _authorize(client, captured):
    r = client.get("/v1/auth/oidc/authorize-url")
    assert r.status_code == 200, r.text
    d = r.json()
    captured["nonce"] = d["nonce"]
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(d["authorize_url"]).query)
    captured["challenge"] = qs["code_challenge"][0]
    assert qs["code_challenge_method"][0] == "S256"
    return d


def test_cross_instance_callback_and_pkce(two_instances):
    a, b, cap = two_instances["a"], two_instances["b"], two_instances["captured"]
    d = _authorize(a, cap)  # login initiated on instance A
    ok = b.post("/v1/auth/oidc/callback", json={"code": "c1", "state": d["state"]})  # completed on B
    assert ok.status_code == 200, ok.text
    assert ok.json()["user"]["email"] == "multi@example.com"
    # PKCE: verifier sent at token endpoint hashes to the challenge from authorize
    verifier = cap["token_form"]["code_verifier"]
    expect = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert expect == cap["challenge"]


def test_state_single_use_and_expiry(two_instances):
    a, b, cap = two_instances["a"], two_instances["b"], two_instances["captured"]
    d = _authorize(a, cap)
    assert b.post("/v1/auth/oidc/callback", json={"code": "c1", "state": d["state"]}).status_code == 200
    # replay the same state -> rejected
    assert b.post("/v1/auth/oidc/callback", json={"code": "c1", "state": d["state"]}).status_code == 400
    # expired state -> rejected
    d2 = _authorize(a, cap)
    from app import models
    from app.security import hash_key
    from sqlalchemy.orm import sessionmaker
    from datetime import datetime, timedelta, timezone
    db = sessionmaker(bind=two_instances["engine"])()
    row = db.query(models.OidcState).filter_by(state_hash=hash_key(d2["state"])).first()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit(); db.close()
    assert b.post("/v1/auth/oidc/callback", json={"code": "c1", "state": d2["state"]}).status_code == 400


def test_db_down_fails_closed(two_instances):
    a, b, cap = two_instances["a"], two_instances["b"], two_instances["captured"]
    d = _authorize(a, cap)
    from sqlalchemy import text
    with two_instances["engine"].connect() as conn:
        conn.execute(text("DROP TABLE oidc_states"))
        conn.commit()
    r = b.post("/v1/auth/oidc/callback", json={"code": "c1", "state": d["state"]})
    assert r.status_code == 503  # fail-closed, never falls back to memory
