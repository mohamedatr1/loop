"""Logical backup/restore (DB-agnostic).

Dumps every table to JSON via SQLAlchemy reflection and restores in FK-safe
order (parents first). Works on SQLite and PostgreSQL. For large deployments
prefer native pg_dump (see OPERATIONS.md); this utility guarantees a tested,
portable restore path.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from sqlalchemy import MetaData, Table, insert, select
from .db import Base
from . import models  # noqa: F401  (registers all tables)

ORDER = [
    "organizations", "users", "projects", "project_members", "environments", "agents",
    "api_credentials", "executions", "spans", "events", "quarantine", "datasets",
    "dataset_versions", "test_cases", "evaluation_runs", "evaluation_results",
    "evaluation_schedules", "replay_runs", "comparisons", "audit_logs",
    "password_reset_tokens", "oidc_states", "rate_hits",
]


def _jsonable(v):
    if isinstance(v, datetime):
        return {"__dt__": v.isoformat()}
    return v


def dump_all(engine) -> dict:
    meta = MetaData()
    meta.reflect(bind=engine)
    out = {"format": "loop-backup-v1", "created_at": datetime.now(timezone.utc).isoformat(), "tables": {}}
    with engine.connect() as conn:
        for name in ORDER:
            if name not in meta.tables:
                continue
            rows = conn.execute(select(meta.tables[name])).mappings().all()
            out["tables"][name] = [
                {k: _jsonable(v) for k, v in dict(r).items()} for r in rows
            ]
    return out


def restore_all(engine, data: dict) -> dict:
    if data.get("format") != "loop-backup-v1":
        raise ValueError("unsupported backup format")
    meta = MetaData()
    meta.reflect(bind=engine)
    counts = {}
    Base.metadata.create_all(bind=engine)
    # re-reflect after create_all for empty DBs
    meta = MetaData(); meta.reflect(bind=engine)
    with engine.begin() as conn:
        for name in ORDER:
            rows = data.get("tables", {}).get(name, [])
            if not rows or name not in meta.tables:
                counts[name] = 0
                continue
            cleaned = []
            for r in rows:
                row = {}
                for k, v in r.items():
                    if isinstance(v, dict) and "__dt__" in v:
                        row[k] = datetime.fromisoformat(v["__dt__"])
                    else:
                        row[k] = v
                cleaned.append(row)
            conn.execute(insert(meta.tables[name]), cleaned)
            counts[name] = len(cleaned)
    return counts


def backup_to_file(engine, path: str) -> dict:
    data = dump_all(engine)
    with open(path, "w") as f:
        json.dump(data, f)
    return {"path": path, "tables": {k: len(v) for k, v in data["tables"].items()}}
