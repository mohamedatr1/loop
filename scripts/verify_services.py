import httpx

B = "http://127.0.0.1:8000"
W = "http://127.0.0.1:3000"
print("backend /health:", httpx.get(B + "/health", timeout=5).json())
print("backend /ready:", httpx.get(B + "/ready", timeout=5).json())
b = httpx.post(B + "/v1/auth/bootstrap", json={"org_name": "Loop Demo", "project_name": "support-agent", "environment": "dev"})
print("bootstrap:", b.status_code)
if b.status_code == 201:
    d = b.json()
    print("PROJECT_ID=" + d["project"]["id"])
    print("API_KEY=" + d["api_key"])
    h = {"Authorization": "Bearer " + d["api_key"]}
    exs = httpx.get(B + f"/v1/projects/{d['project']['id']}/executions", headers=h, timeout=5).json()
    print("executions total:", exs.get("total"))
else:
    print("bootstrap response:", b.text[:200], "(likely already bootstrapped on this DB)")
for path in ["/", "/executions", "/datasets", "/evaluations", "/replays", "/gates", "/settings", "/health"]:
    r = httpx.get(W + path, timeout=10)
    ok = r.status_code == 200 and "LOOP" in r.text
    print(f"frontend {path}: {r.status_code} LOOP={'yes' if ok else 'NO'}")
