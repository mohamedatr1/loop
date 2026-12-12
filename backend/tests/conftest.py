import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sdk"))
_tmp = tempfile.mkdtemp(prefix="loop-test-")
# Respect an externally provided DATABASE_URL (e.g. real PostgreSQL run);
# otherwise fall back to a throwaway SQLite file.
if os.environ.get("LOOP_TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["LOOP_TEST_DATABASE_URL"]
elif not os.environ.get("DATABASE_URL"):
    os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["LOOP_BOOTSTRAP_TOKEN"] = ""
os.environ["LOOP_SECRET_KEY"] = "test-secret"
os.environ["LOOP_ALLOW_REGISTRATION"] = "false"  # isolate from any local .env

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    from app.main import create_app
    from app.db import make_engine
    engine = make_engine(os.environ["DATABASE_URL"])
    app = create_app(engine)
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def boot(client):
    import json as _json
    cache = os.path.join(_tmp, "boot.json")
    if os.path.exists(cache):
        d = _json.load(open(cache))
        return {"headers": {"Authorization": f"Bearer {d['api_key']}"}, "project_id": d["project"]["id"], "api_key": d["api_key"], "raw": d}
    r = client.post("/v1/auth/bootstrap", json={"org_name": "Acme", "project_name": "support-agent", "environment": "dev"})
    assert r.status_code == 201, r.text
    d = r.json()
    _json.dump(d, open(cache, "w"))
    return {"headers": {"Authorization": f"Bearer {d['api_key']}"}, "project_id": d["project"]["id"], "api_key": d["api_key"], "raw": d}


def make_execution(client, boot, external_id, output, events_extra=None, model="gpt-4o-mini", duration_ms=120.0):
    events = [
        {"client_event_id": f"{external_id}-1", "sequence_no": 1, "type": "execution.start", "span_id": "root", "name": "agent", "payload": {"agent_name": "support-flow", "model": model}},
        {"client_event_id": f"{external_id}-2", "sequence_no": 2, "type": "model.response", "span_id": "root", "name": "model", "payload": {"model": model, "response": {"content": output}, "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}},
    ]
    if events_extra:
        events.extend(events_extra)
    base = len(events) + 1
    events.append({"client_event_id": f"{external_id}-finish", "sequence_no": base, "type": "execution.finish", "span_id": "root", "name": "agent",
                   "payload": {"status": "finished", "duration_ms": duration_ms, "output": output}})
    r = client.post(f"/v1/projects/{boot['project_id']}/executions/ingest", headers=boot["headers"], json={
        "execution": {"external_id": external_id, "agent_name": "support-flow", "model": model, "environment_name": "dev"},
        "events": events})
    assert r.status_code == 200, r.text
    return r.json()
