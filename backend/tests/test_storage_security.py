"""Storage security regressions: traversal, forged refs, cross-tenant refs,
symlinks, retention blob cleanup, orphan detection."""
import hashlib, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def iso(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.db import make_engine
    from app.main import create_app
    storage_dir = str(tmp_path / "storage")
    monkeypatch.setenv("LOOP_OFFLOAD_THRESHOLD_BYTES", "40")
    monkeypatch.setenv("LOOP_STORAGE_DIR", storage_dir)
    get_settings.cache_clear()
    engine = make_engine(f"sqlite:///{tmp_path}/sec.db")
    app = create_app(engine)
    c = TestClient(app)
    r = c.post("/v1/auth/bootstrap", json={"org_name": "Sec", "project_name": "sec-proj", "environment": "dev"})
    assert r.status_code == 201, r.text
    d = r.json()
    yield {"client": c, "app": app, "headers": {"Authorization": f"Bearer {d['api_key']}"},
           "project_id": d["project"]["id"], "storage_dir": storage_dir, "tmp": tmp_path, "engine": engine}
    get_settings.cache_clear()


def _ingest(c, H, pid, external_id, payload, seq=1):
    return c.post(f"/v1/projects/{pid}/executions/ingest", headers=H, json={
        "execution": {"external_id": external_id, "agent_name": "sec-agent", "model": "m"},
        "events": [{"client_event_id": f"{external_id}-{seq}", "sequence_no": seq,
                    "type": "note", "span_id": "root", "payload": payload}]})


def test_reserved_ref_quarantined(iso):
    c, H, pid = iso["client"], iso["headers"], iso["project_id"]
    r = _ingest(c, H, pid, "forge-1", {"__loop_ref__": "../../outside-secret"})
    d = r.json()
    assert d["accepted"] == 0 and len(d["quarantined"]) == 1
    assert "reserved" in d["quarantined"][0]["reason"]


def test_traversal_cannot_read_outside_file(iso):
    c, H, pid, tmp = iso["client"], iso["headers"], iso["project_id"], iso["tmp"]
    # Plant a secret file OUTSIDE the storage root (two levels up from a shard dir)
    outside = tmp / "outside-secret.json"
    outside.write_text(json.dumps({"secret": "TOPSECRET123"}))
    # Attempt forgery via ingestion (must be quarantined) …
    r = _ingest(c, H, pid, "forge-2", {"__loop_ref__": str(outside)})
    assert r.json()["accepted"] == 0
    assert _ingest(c, H, pid, "base-exec", {"ok": True}).json()["accepted"] == 1
    # … and via direct DB insertion of a v1-style traversal ref (defense in depth)
    from app import models
    from sqlalchemy.orm import sessionmaker
    db = sessionmaker(bind=iso["engine"])()
    ex = db.query(models.Execution).filter_by(project_id=pid).first()
    rel = os.path.relpath(str(outside), iso["storage_dir"]).replace(os.sep, "/")
    db.add(models.Event(project_id=pid, execution_id=ex.id, client_event_id="planted-1",
                        sequence_no=99, type="note", span_id="root",
                        payload={"__loop_ref__": rel.replace(".json", "")}))
    eid = ex.id
    db.commit(); db.close()
    evs = c.get(f"/v1/projects/{pid}/executions/{eid}/events", headers=H).json()["events"]
    assert "TOPSECRET123" not in json.dumps(evs)


def test_cross_tenant_ref_not_resolved(iso):
    c, H, pid = iso["client"], iso["headers"], iso["project_id"]
    # Create a REAL blob under ANOTHER project's namespace, then plant its ref in our event
    storage = iso["app"].state.storage
    secret_blob = b'{"secret": "OTHER-TENANT-DATA"}'
    key = storage.put(secret_blob, ns="project:victim-project")
    assert key == hashlib.sha256(secret_blob).hexdigest()
    assert _ingest(c, H, pid, "base-exec-x", {"ok": True}).json()["accepted"] == 1
    from app import models
    from sqlalchemy.orm import sessionmaker
    db = sessionmaker(bind=iso["engine"])()
    ex = db.query(models.Execution).filter_by(project_id=pid).first()
    db.add(models.Event(project_id=pid, execution_id=ex.id, client_event_id="planted-x", sequence_no=98,
                        type="note", span_id="root",
                        payload={"__loop_ref_v2__": {"v": 2, "ns": "project:victim-project",
                                                     "sha256": key, "size": len(secret_blob)}}))
    eid = ex.id
    db.commit(); db.close()
    evs = c.get(f"/v1/projects/{pid}/executions/{eid}/events", headers=H).json()["events"]
    blob = json.dumps(evs)
    assert "OTHER-TENANT-DATA" not in blob
    assert "__loop_ref_error__" in blob


def test_symlink_escape_rejected(iso):
    c, H, pid = iso["client"], iso["headers"], iso["project_id"]
    storage = iso["app"].state.storage
    secret_path = iso["tmp"] / "link-target.json"
    secret_path.write_text('{"secret": "SYMLINK-SECRET"}')
    key = hashlib.sha256(secret_path.read_bytes()).hexdigest()
    ns_dir = os.path.join(iso["storage_dir"], f"project_{pid}", key[:2])
    os.makedirs(ns_dir, exist_ok=True)
    link = os.path.join(ns_dir, key + ".json")
    try:
        os.symlink(str(secret_path), link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available on this platform/user")
    assert _ingest(c, H, pid, "base-exec-s", {"ok": True}).json()["accepted"] == 1
    from app import models
    from sqlalchemy.orm import sessionmaker
    db = sessionmaker(bind=iso["engine"])()
    ex = db.query(models.Execution).filter_by(project_id=pid).first()
    db.add(models.Event(project_id=pid, execution_id=ex.id, client_event_id="planted-link", sequence_no=97,
                        type="note", span_id="root",
                        payload={"__loop_ref_v2__": {"v": 2, "ns": f"project:{pid}",
                                                     "sha256": key, "size": secret_path.stat().st_size}}))
    eid = ex.id
    db.commit(); db.close()
    evs = c.get(f"/v1/projects/{pid}/executions/{eid}/events", headers=H).json()["events"]
    assert "SYMLINK-SECRET" not in json.dumps(evs)


def test_retention_deletes_offloaded_blob(iso):
    c, H, pid = iso["client"], iso["headers"], iso["project_id"]
    big = "y" * 300
    r = c.post(f"/v1/projects/{pid}/executions/ingest", headers=H, json={
        "execution": {"external_id": "big-ret", "agent_name": "sec-agent"},
        "events": [{"client_event_id": "big-ret-1", "sequence_no": 1, "type": "note", "span_id": "root",
                    "payload": {"data": big}}]})
    assert r.status_code == 200, r.text
    files = [str(p) for p in iso["tmp"].rglob("*.json") if "storage" in str(p)]
    assert files, "expected an offloaded blob file"
    # retention_days=0 -> everything before now is expired
    from app import models
    from sqlalchemy.orm import sessionmaker
    db = sessionmaker(bind=iso["engine"])()
    proj = db.query(models.Project).filter_by(id=pid).first()
    proj.retention_days = 0
    db.commit(); db.close()
    res = c.post(f"/v1/projects/{pid}/retention/run", headers=H, json={"dry_run": False})
    assert res.status_code == 200 and res.json()["would_delete_or_deleted"] >= 1
    remaining = [str(p) for p in iso["tmp"].rglob("*.json") if "storage" in str(p)]
    assert remaining == [], f"orphaned blobs remain: {remaining}"


def test_restore_with_blobs_roundtrip(iso):
    """Backup DB + same storage dir -> restore into fresh DB -> payload resolves."""
    import json as _json
    from app.backup import backup_to_file, restore_all
    from app.db import make_engine
    from app.main import create_app
    c, H, pid = iso["client"], iso["headers"], iso["project_id"]
    big = "z" * 400
    r = c.post(f"/v1/projects/{pid}/executions/ingest", headers=H, json={
        "execution": {"external_id": "restore-big", "agent_name": "sec-agent"},
        "events": [{"client_event_id": "restore-big-1", "sequence_no": 1, "type": "note", "span_id": "root",
                    "payload": {"data": big}}]})
    assert r.status_code == 200, r.text
    eid = r.json()["execution_id"]
    fpath = str(iso["tmp"] / "bk.json")
    backup_to_file(iso["engine"], fpath)
    engine2 = make_engine(f"sqlite:///{iso['tmp']}/restored2.db")
    restore_all(engine2, _json.load(open(fpath)))
    c2 = TestClient(create_app(engine2))
    evs = c2.get(f"/v1/projects/{pid}/executions/{eid}/events", headers=H).json()["events"]
    assert evs[0]["payload"]["data"] == big


def test_orphan_scan_finds_unreferenced(iso):
    from app.storage import find_orphans
    storage = iso["app"].state.storage
    key = storage.put(b'{"orphan": true}', ns=f"project:{iso['project_id']}")
    orphans = find_orphans(storage, referenced=set())
    assert any(key in o for o in orphans)
    referenced = {key}
    orphans2 = find_orphans(storage, referenced=referenced)
    assert not any(key in o for o in orphans2)
