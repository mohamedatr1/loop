"""Backup/restore drill on LIVE data: dump PostgreSQL -> restore to fresh
SQLite -> compare row counts table-by-table."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app.backup import backup_to_file, restore_all
from app.db import make_engine
from sqlalchemy import text

ROOT = os.path.join(os.path.dirname(__file__), "..")
uri = open(os.path.join(ROOT, "pg_uri_live.txt")).read().strip()
src = make_engine(uri)
dest_path = os.path.join(tempfile.mkdtemp(prefix="loop-drill-"), "restored.db")
fpath = os.path.join(ROOT, "backups", "live-drill.json")
os.makedirs(os.path.dirname(fpath), exist_ok=True)
info = backup_to_file(src, fpath)
dst = make_engine(f"sqlite:///{dest_path}")
import json
counts = restore_all(dst, json.load(open(fpath)))

def count(engine, table):
    with engine.connect() as c:
        return c.execute(text(f"SELECT count(*) FROM {table}")).scalar()

ok = True
for table in ("executions", "events", "users", "projects", "api_credentials", "evaluation_runs"):
    a, b = count(src, table), count(dst, table)
    match = a == b
    ok = ok and match
    print(f"{table}: live={a} restored={b} {'OK' if match else 'MISMATCH'}")
print("BACKUP DRILL OK" if ok else "BACKUP DRILL FAILED")
sys.exit(0 if ok else 1)
