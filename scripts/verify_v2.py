import httpx

B = "http://127.0.0.1:8000"
W = "http://127.0.0.1:3000"
h = httpx.get(B + "/health", timeout=5)
print("health:", h.status_code, h.json(), "| nosniff:", h.headers.get("x-content-type-options"), "| frame:", h.headers.get("x-frame-options"))
print("ready:", httpx.get(B + "/ready", timeout=5).json())

reg = httpx.post(B + "/v1/auth/register", timeout=10, json={
    "email": "dashboard@loop.dev", "password": "dashboard-pass-1",
    "org_name": "Dashboard Demo", "project_name": "live-check"})
print("register:", reg.status_code)
if reg.status_code == 201:
    d = reg.json()
    pid = d["project"]["id"]
    bad = httpx.post(B + "/v1/auth/login", timeout=10, json={"email": "dashboard@loop.dev", "password": "nope-nope-nope"})
    print("login wrong pw:", bad.status_code)
    ok = httpx.post(B + "/v1/auth/login", timeout=10, json={"email": "dashboard@loop.dev", "password": "dashboard-pass-1"})
    print("login ok:", ok.status_code, "role:", ok.json().get("role"))
    H = {"Authorization": f"Bearer {ok.json()['api_key']}"}
    exs = httpx.get(f"{B}/v1/projects/{pid}/executions", headers=H, timeout=10)
    print("login key executions:", exs.status_code, "total:", exs.json().get("total"))
    wh = httpx.put(f"{B}/v1/projects/{pid}/webhook", headers=H, timeout=10,
                   json={"url": "http://127.0.0.1:8000/health", "secret": "whsec_live_1", "events": ["gate.completed"]})
    print("webhook configure:", wh.status_code, wh.json())
    tst = httpx.post(f"{B}/v1/projects/{pid}/webhook/test", headers=H, timeout=15)
    print("webhook test (target returns 405 by design):", tst.json())
else:
    print("register response:", reg.text[:200])

for path in ["/", "/executions", "/datasets", "/evaluations", "/replays", "/gates", "/settings", "/health"]:
    r = httpx.get(W + path, timeout=10)
    print(f"frontend {path}: {r.status_code} sidebar={'sidebar' in r.text} signin={'Sign in' in r.text if path=='/' else '-'}")
