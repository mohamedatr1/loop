import os, re

ROOT = os.path.join(os.path.dirname(__file__), "..")
p = os.path.join(ROOT, ".env")
content = open(p).read()
line = "LOOP_CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000"
if re.search(r"^LOOP_CORS_ORIGINS=.*$", content, re.M):
    content = re.sub(r"^LOOP_CORS_ORIGINS=.*$", line, content, flags=re.M)
else:
    content += line + "\n"
open(p, "w").write(content)
print("CORS origins updated in local .env")
