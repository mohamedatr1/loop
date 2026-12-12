"""Run the full pytest suite against a real PostgreSQL 16 (pgserver, no Docker)."""
import os, subprocess, sys, tempfile
import pgserver

srv = pgserver.get_server(tempfile.mkdtemp(prefix="loop-pgtests-"))
uri = srv.get_uri().replace("postgresql://", "postgresql+psycopg://", 1)
print("POSTGRES:", uri, flush=True)
env = dict(os.environ)
env["LOOP_TEST_DATABASE_URL"] = uri
env.pop("DATABASE_URL", None)
r = subprocess.run([sys.executable, "-m", "pytest", "backend/tests", "sdk/tests", "-q"], env=env)
print("pytest exit:", r.returncode)
sys.exit(r.returncode)
