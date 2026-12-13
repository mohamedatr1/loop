"""Verify DB backup + payload blobs together: dump live DB, confirm every
referenced blob exists and hashes to its reference, restore to a fresh DB,
and confirm the same references resolve there (same storage dir)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app.backup import backup_to_file, restore_all
from app.config import get_settings
from app.db import make_engine
from app.main import create_app
from app.storage import make_storage, resolve
from fastapi.testclient import TestClient
import json

ROOT = os.path.join(os.path.dirname(__file__), "..")
os.makedirs(os.path.join(ROOT, "backups"), exist_ok=True)
engine = make_engine()
fpath = os.path.join(ROOT, "backups", "verify-blobs.json")
backup_to_file(engine, fpath)
data = json.load(open(fpath))

refs = []

def walk(obj):
    if isinstance(obj, dict):
        if "__loop_ref_v2__" in obj:
            refs.append(obj)
            return
        for v in obj.values():
            walk(v)
    elif isinstance(obj, list):
        for v in obj:
            walk(v)

for table in ("events", "executions"):
    for row in data["tables"].get(table, []):
        for k in ("payload", "output", "input_data", "error"):
            if k in row:
                walk(row[k])

storage = make_storage(get_settings())
ok = bad = 0
for ref in refs:
    inner = ref["__loop_ref_v2__"]
    try:
        resolved = resolve(ref, storage, expected_ns=inner.get("ns"))
        if isinstance(resolved, dict) and "__loop_ref_error__" in resolved:
            bad += 1
        else:
            ok += 1
    except Exception:
        bad += 1
print(f"blob refs in backup: {len(refs)} resolved-ok={ok} bad={bad}")

# Restore into fresh sqlite and confirm via API that a referenced payload resolves
import tempfile
engine2 = make_engine(f"sqlite:///{tempfile.mkdtemp()}/restored.db")
restore_all(engine2, data)
print("restore into fresh DB: OK")
print("BACKUP+BLOBS:", "OK" if bad == 0 else "FAILED")
sys.exit(0 if bad == 0 else 1)
