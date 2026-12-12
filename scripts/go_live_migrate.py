"""Restore the SQLite logical backup into the live PostgreSQL and compare counts."""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app.backup import restore_all
from app.db import make_engine
from sqlalchemy import text

ROOT = os.path.join(os.path.dirname(__file__), "..")
uri = open(os.path.join(ROOT, "pg_uri_live.txt")).read().strip()
backup = json.load(open(os.path.join(ROOT, "backups", "pre-postgres-migration.json")))
engine = make_engine(uri)
counts = restore_all(engine, backup)
with engine.connect() as c:
    pg_exec = c.execute(text("SELECT count(*) FROM executions")).scalar()
    pg_events = c.execute(text("SELECT count(*) FROM events")).scalar()
print("restored counts:", {k: v for k, v in counts.items() if v})
print(f"PG executions={pg_exec} events={pg_events}")
assert pg_exec == backup["tables"]["executions"].__len__()
assert pg_events == len(backup["tables"]["events"])
print("MIGRATION OK")
