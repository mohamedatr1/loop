import os, re

ROOT = os.path.join(os.path.dirname(__file__), "..")
uri = open(os.path.join(ROOT, "pg_uri_live.txt")).read().strip()
env_path = os.path.join(ROOT, ".env")
content = open(env_path).read()
if re.search(r"^DATABASE_URL=.*$", content, re.M):
    content = re.sub(r"^DATABASE_URL=.*$", f"DATABASE_URL={uri}", content, flags=re.M)
else:
    content += f"DATABASE_URL={uri}\n"
open(env_path, "w").write(content)
print(".env DATABASE_URL updated to live PostgreSQL (secret preserved, not printed)")
