"""Find (and optionally delete) orphaned offloaded payload blobs.

A blob is orphaned when no persisted event/execution references its sha256.
Retention and project deletion already clean up their own blobs; this is the
periodic sweep for anything left behind (crashes, manual DB edits).

Usage:
  python scripts/cleanup_orphans.py            # report only
  python scripts/cleanup_orphans.py --delete   # delete orphans
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app.config import get_settings
from app.db import make_engine
from app.storage import find_orphans, make_storage
from app.backup import dump_all


def referenced_keys(engine) -> set:
    data = dump_all(engine)
    refs = set()

    def walk(obj):
        if isinstance(obj, dict):
            v2 = obj.get("__loop_ref_v2__")
            if isinstance(v2, dict) and isinstance(v2.get("sha256"), str):
                refs.add(v2["sha256"])
                return
            legacy = obj.get("__loop_ref__")
            if isinstance(legacy, str):
                refs.add(legacy)
                return
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    for table in ("events", "executions"):
        for row in data["tables"].get(table, []):
            for key in ("payload", "output", "input_data", "error"):
                if key in row:
                    walk(row[key])
    return refs


def main() -> int:
    delete = "--delete" in sys.argv
    storage = make_storage(get_settings())
    engine = make_engine()
    orphans = find_orphans(storage, referenced_keys(engine))
    print(f"orphaned blobs: {len(orphans)}")
    for o in orphans:
        print("  orphan:", o)
    if delete and orphans:
        deleted = 0
        for rel in orphans:
            parts = rel.split(os.sep)
            if len(parts) == 3 and parts[0].startswith("project_"):
                ns = "project:" + parts[0][len("project_"):]
                key = parts[2][:-5]
                if storage.delete(key, ns=ns):
                    deleted += 1
        print(f"deleted {deleted} orphan blob(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
