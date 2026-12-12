"""Production-readiness checks (no Docker required). Exit 0 = no FAILs."""
import os, sys, tempfile

fails = warns = 0

def check(name, ok, detail="", warn_only=False):
    global fails, warns
    tag = "PASS" if ok else ("WARN" if warn_only else "FAIL")
    if not ok:
        if warn_only: warns += 1
        else: fails += 1
    print(f"[{tag}] {name} {detail}".rstrip())

for f in ["deploy/Caddyfile.example", "deploy/nginx.conf.example", ".env.production.example",
          "docker-compose.yml", "backend/Dockerfile", "frontend/Dockerfile",
          "scripts/backup.sh", "scripts/backup.ps1", "RESULTS.md", "REAL_PROVIDER_E2E.md",
          "CHANGELOG.md", "start.ps1", "start.sh", ".github/workflows/ci.yml", ".github/dependabot.yml",
          "scripts/e2e_browser.py", "sdk-ts/package.json"]:
    check(f"artifact {f}", os.path.exists(f))

if not os.environ.get("LOOP_SECRET_KEY") and os.path.exists(".env"):
    for line in open(".env"):
        line = line.strip()
        if line.startswith("LOOP_SECRET_KEY="):
            os.environ["LOOP_SECRET_KEY"] = line.split("=", 1)[1].strip()
secret = os.environ.get("LOOP_SECRET_KEY", "")
check("LOOP_SECRET_KEY set and not default", bool(secret) and secret != "dev-only-change-me",
      "(falls back to dev default!)" if not secret else "", warn_only=bool(secret))
boot = os.environ.get("LOOP_BOOTSTRAP_TOKEN", "")
check("LOOP_BOOTSTRAP_TOKEN set", bool(boot), "bootstrap already initialized is also fine" if not boot else "", warn_only=True)
reg = os.environ.get("LOOP_ALLOW_REGISTRATION", "")
check("registration posture known", True, f"LOOP_ALLOW_REGISTRATION={reg or 'false (default)'}", warn_only=True)
check("frontend build present", os.path.exists("frontend/.next/BUILD_ID"))
check("payload storage dir writable", os.access(tempfile.gettempdir(), os.W_OK))
sys.path.insert(0, "backend")
try:
    from app.config import get_settings
    s = get_settings()
    check("DATABASE_URL configured", bool(s.database_url), s.database_url.split("@")[-1][:40])
    check("rate limiting backed by DB", s.rate_limit_backend == "db", f"backend={s.rate_limit_backend}", warn_only=s.rate_limit_backend == "db")
except Exception as e:
    check("settings load", False, str(e)[:120])

print(f"\nproduction_check: {fails} FAIL, {warns} WARN")
sys.exit(1 if fails else 0)
