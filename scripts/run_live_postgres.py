"""Long-lived local PostgreSQL keeper (pgserver, no Docker).

Uses a FIXED data directory (./pgdata-live) so data persists across restarts.
Writes the connection URI to ./pg_uri_live.txt, then waits forever.
Stop by killing this process; restart reuses the same data directory.
"""
import os, time
import pgserver

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "pgdata-live")
os.makedirs(DATA, exist_ok=True)
srv = pgserver.get_server(DATA)
uri = srv.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)
with open(os.path.join(ROOT, "pg_uri_live.txt"), "w") as f:
    f.write(uri)
print("LIVE PG URI:", uri, flush=True)
try:
    while True:
        time.sleep(3600)
except KeyboardInterrupt:
    pass
