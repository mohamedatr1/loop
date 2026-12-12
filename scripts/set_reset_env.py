import os, re

ROOT = os.path.join(os.path.dirname(__file__), "..")
p = os.path.join(ROOT, ".env")
content = open(p).read()
line = "LOOP_EXPOSE_RESET_TOKEN=true"
if re.search(r"^LOOP_EXPOSE_RESET_TOKEN=.*$", content, re.M):
    content = re.sub(r"^LOOP_EXPOSE_RESET_TOKEN=.*$", line, content, flags=re.M)
else:
    content += line + "\n"
open(p, "w").write(content)
print("LOOP_EXPOSE_RESET_TOKEN=true set in local .env (dev/self-hosted mode)")
