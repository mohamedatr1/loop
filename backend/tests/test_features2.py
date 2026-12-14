"""Storage offload, LLM judge, dataset import, human review, backup/restore, body limits, project deletion."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import httpx
import pytest
from fastapi.testclient import TestClient
from conftest import make_execution


def _isolated_client(tmp_path, monkeypatch, **env):
    from app.config import get_settings
    from app.db import make_engine
    from app.main import create_app
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    engine = make_engine(f"sqlite:///{tmp_path}/iso.db")
    app = create_app(engine)
    return TestClient(app)


@pytest.fixture()
def iso(tmp_path, monkeypatch):
    c = _isolated_client(tmp_path, monkeypatch)
    r = c.post("/v1/auth/bootstrap", json={"org_name": "Iso", "project_name": "iso-proj", "environment": "dev"})
    assert r.status_code == 201, r.text
    d = r.json()
    return {"client": c, "headers": {"Authorization": f"Bearer {d['api_key']}"}, "project_id": d["project"]["id"]}


def test_project_delete_cascades(iso):
    c, H, pid = iso["client"], iso["headers"], iso["project_id"]
    make_execution(c, {"headers": H, "project_id": pid}, "del-exec", "bye")
    # member key cannot delete
    mk = c.post(f"/v1/projects/{pid}/api-keys", headers=H, json={"name": "m", "role": "member"}).json()
    assert c.delete(f"/v1/projects/{pid}", headers={"Authorization": f"Bearer {mk['api_key']}"}).status_code == 403
    r = c.delete(f"/v1/projects/{pid}", headers=H)
    assert r.status_code == 200 and r.json()["deleted"] is True
    assert r.json()["counts"]["executions"] == 1
    # key no longer authenticates
    assert c.get(f"/v1/projects/{pid}/executions", headers=H).status_code == 401


def test_storage_offload_roundtrip(tmp_path, monkeypatch):
    storage_dir = str(tmp_path / "payloads")
    c = _isolated_client(tmp_path, monkeypatch, LOOP_OFFLOAD_THRESHOLD_BYTES="60", LOOP_STORAGE_DIR=storage_dir)
    r = c.post("/v1/auth/bootstrap", json={"org_name": "S", "project_name": "store-proj", "environment": "dev"})
    d = r.json()
    H, pid = {"Authorization": f"Bearer {d['api_key']}"}, d["project"]["id"]
    big = "x" * 500
    make_execution(c, {"headers": H, "project_id": pid}, "big-exec", big)
    # files were offloaded
    files = [p for p in tmp_path.rglob("*.json") if "payloads" in str(p)]
    assert files, "expected offloaded payload files"
    ex = c.get(f"/v1/projects/{pid}/executions", headers=H).json()["executions"][0]
    assert ex["output"] == big  # transparently resolved
    evs = c.get(f"/v1/projects/{pid}/executions/{ex['id']}/events", headers=H).json()["events"]
    assert "__loop_ref__" not in json.dumps(evs)


def _judge_transport(payload_obj, status=200):
    def handler(request: httpx.Request):
        return httpx.Response(status, json=payload_obj)
    return httpx.MockTransport(handler)


def _chat(content_obj):
    return {"choices": [{"message": {"content": json.dumps(content_obj)}}]}


def test_judge_evaluator_provenance_and_uncertainty(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    out = make_execution(client, boot, "judge-exec", "the refund was issued")
    eid = out["execution_id"]
    app = client.app
    cfg = {"base_url": "http://judge.local/v1", "model": "judge-model", "confidence_threshold": 0.7}
    # confident pass
    app.state.judge_transport = _judge_transport(_chat({"score": 0.95, "passed": True, "confidence": 0.95, "rationale": "correct"}))
    run = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "execution_ids": [eid], "evaluators": [{"type": "llm_judge", "config": cfg}]}).json()
    res = run["results"][0]
    assert res["passed"] is True and res["details"]["judge_model"] == "judge-model"
    assert res["details"]["judge_prompt_version"] and res["details"]["judge_config_hash"]
    # low confidence -> indeterminate, NEVER a pass
    app.state.judge_transport = _judge_transport(_chat({"score": 0.9, "passed": True, "confidence": 0.3, "rationale": "unsure"}))
    run2 = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "execution_ids": [eid], "evaluators": [{"type": "llm_judge", "config": cfg}]}).json()
    res2 = run2["results"][0]
    assert res2["passed"] is None and res2["details"]["requires_human_review"] is True
    # judge HTTP error -> judge_error, indeterminate (distinct from agent failure)
    app.state.judge_transport = _judge_transport({"error": "down"}, status=500)
    run3 = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "execution_ids": [eid], "evaluators": [{"type": "llm_judge", "config": cfg}]}).json()
    res3 = run3["results"][0]
    assert res3["passed"] is None and "judge_error" in res3["details"]
    app.state.judge_transport = None


def test_judge_success_cannot_compensate_deterministic_failure(client, boot):
    """A judge pass in the same run must not improve deterministic_pass_rate
    or rescue a gate when a deterministic evaluator failed."""
    pid, H = boot["project_id"], boot["headers"]
    out = make_execution(client, boot, "judge-vs-det-exec", "hello world")
    eid = out["execution_id"]
    app = client.app
    cfg = {"base_url": "http://judge.local/v1", "model": "judge-model", "confidence_threshold": 0.7}
    app.state.judge_transport = _judge_transport(_chat({"score": 0.95, "passed": True, "confidence": 0.95, "rationale": "looks fine"}))
    try:
        run = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
            "execution_ids": [eid],
            "evaluators": [
                {"type": "exact_match", "config": {"expected": "something entirely different"}},
                {"type": "llm_judge", "config": cfg},
            ]}).json()
    finally:
        app.state.judge_transport = None
    by_type = {r["evaluator_type"]: r["passed"] for r in run["results"]}
    assert by_type["exact_match"] is False and by_type["llm_judge"] is True
    m = run["metrics"]
    assert m["deterministic_pass_rate"] == 0.0, m  # judge pass did NOT compensate
    assert m["judge_pass_rate"] == 1.0, m
    assert m["passed_count"] == 0 and m["determined_count"] == 1
    gate = client.post(f"/v1/projects/{pid}/gates/run", headers=H, json={
        "config": {"min_pass_rate": 0.5}, "candidate_run_id": run["id"]}).json()
    assert gate["passed"] is False, gate


def test_human_review_flow(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    out = make_execution(client, boot, "review-exec", "hello world")
    run = client.post(f"/v1/projects/{pid}/evaluations/run", headers=H, json={
        "execution_ids": [out["execution_id"]],
        "evaluators": [{"type": "exact_match", "config": {"expected": "hello world"}}]}).json()
    detail = client.get(f"/v1/projects/{pid}/evaluations/{run['id']}", headers=H).json()
    rid = detail["results"][0]["id"]
    rev = client.post(f"/v1/projects/{pid}/evaluations/{run['id']}/results/{rid}/review",
                      headers=H, json={"verdict": "pass", "note": "checked manually"})
    assert rev.status_code == 200, rev.text
    assert rev.json()["details"]["human_review"]["verdict"] == "pass"
    assert rev.json()["original_passed"] is True  # original verdict preserved


def test_dataset_import_roundtrip(client, boot):
    pid, H = boot["project_id"], boot["headers"]
    ds = client.post(f"/v1/projects/{pid}/datasets", headers=H, json={"name": "import-src"}).json()
    did = ds["id"]
    client.post(f"/v1/projects/{pid}/datasets/{did}/versions", headers=H, json={
        "cases": [{"case_key": "k1", "input": {"a": 1}, "expected": {"output": "v"}}]})
    exp = client.post(f"/v1/projects/{pid}/datasets/{did}/export", headers=H).json()
    imp = client.post(f"/v1/projects/{pid}/datasets/{did}/import", headers=H, json={"cases": exp["cases"]})
    assert imp.status_code == 201 and imp.json()["version_no"] == 2


def test_body_limit_chunked(client, boot):
    big = b"x" * (5 * 1024 * 1024)  # > 4MB cap
    r = client.post(f"/v1/projects/{boot['project_id']}/executions/ingest",
                    headers={**boot["headers"], "Content-Type": "application/json"}, content=big)
    assert r.status_code == 413


def test_backup_restore_roundtrip(client, boot, tmp_path):
    from app.backup import backup_to_file, restore_all
    from app.db import make_engine
    from app.main import create_app
    import json as _json
    engine = client.app.state.engine
    fpath = str(tmp_path / "backup.json")
    info = backup_to_file(engine, fpath)
    assert info["tables"]["executions"] >= 1
    # restore into a FRESH database and verify via the real API
    engine2 = make_engine(f"sqlite:///{tmp_path}/restored.db")
    counts = restore_all(engine2, _json.load(open(fpath)))
    assert counts["executions"] >= 1
    app2 = create_app(engine2)
    c2 = TestClient(app2)
    exs = c2.get(f"/v1/projects/{boot['project_id']}/executions", headers=boot["headers"])
    assert exs.status_code == 200 and exs.json()["total"] >= 1
