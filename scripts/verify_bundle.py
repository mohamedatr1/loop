import os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
text = open(os.path.join(ROOT, "all_project_loop.md"), encoding="utf-8").read()

must_have = [
    "backend/app/main.py", "backend/app/models.py", "sdk/loop_sdk/client.py",
    "sdk/sdk-ts/src/client.ts" if os.path.exists(os.path.join(ROOT, "sdk-ts/src/client.ts")) else "sdk-ts/src/client.ts",
    "sdk-ts/src/client.ts", "frontend/app/page.tsx", "RESULTS.md", "REPORT.md",
    "REAL_PROVIDER_E2E.md", "CHANGELOG.md", "scripts/generate_all_project.py",
    "scripts/e2e_browser.py", "docker-compose.yml", ".env.example",
]
for m in must_have:
    print(("OK  " if f"`{m}`" in text else "MISS") + " " + m)

# Secret leak check (booleans only — values never printed)
secrets_found = 0
for fname in (".env.provider", ".dev-creds.txt", ".env"):
    p = os.path.join(ROOT, fname)
    if not os.path.exists(p):
        continue
    for line in open(p):
        if "=" in line and ("KEY" in line or "SECRET" in line):
            val = line.split("=", 1)[1].strip() if "=" in line else line.strip()
            for token in re.split(r"[\s:]+", val):
                if len(token) > 12 and token in text:
                    secrets_found += 1
print("secrets leaked:", secrets_found)

toc_cache = [l for l in text.splitlines() if l.startswith("- `") and
             ("node_modules/" in l or "__pycache__" in l or ".next/" in l or "pgdata-live/" in l)]
print("cache/temp entries in TOC:", len(toc_cache))
print("total size KiB:", len(text.encode()) // 1024)
