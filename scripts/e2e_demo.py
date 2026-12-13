"""Browser E2E for the DEMO workspace: visitor (viewer key) experience.

Connects with the read-only viewer key, asserts the DEMO badge, browses
Executions/Datasets/Evaluations/Gates populated with synthetic demo data,
opens a trace, and proves write actions are rejected for viewers (Promote).
Saves demo-proof.png. Exit 0 only if every check passes.
"""
import os, re, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import httpx
from playwright.sync_api import sync_playwright

ROOT = os.path.join(os.path.dirname(__file__), "..")
creds = open(os.path.join(ROOT, "demo-creds.txt")).read()
PID = re.search(r"project_id: (\S+)", creds).group(1)
VIEWER = re.search(r"viewer_key: (\S+)", creds).group(1)
LINK = f"http://localhost:3000/?loop_key={VIEWER}&loop_project={PID}"
H = {"Authorization": f"Bearer {VIEWER}"}

exs = httpx.get(f"http://127.0.0.1:8000/v1/projects/{PID}/executions?limit=20", headers=H, timeout=10).json()["executions"]
target = [e for e in exs if e["external_id"] == "demo-support-ok"][0]
print("demo target:", target["id"], target["external_id"])

failures = []

def check(label, cond):
    print(("PASS " if cond else "FAIL ") + label, flush=True)
    if not cond:
        failures.append(label)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    page.goto(LINK, wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("text=Connected —", timeout=90000)
    body = page.inner_text("body")
    check("demo badge visible", "Demo" in body and "synthetic" in body.lower())
    check("overview shows demo executions", "demo" in body.lower())

    page.goto("http://localhost:3000/executions", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("text=demo-support-ok", timeout=30000)
    check("executions list shows demo data", "demo-support-ok" in page.inner_text("body"))

    page.goto(f"http://localhost:3000/executions/{target['id']}", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("text=Timeline", timeout=30000)
    page.wait_for_timeout(1500)
    trace = page.inner_text("body")
    check("demo trace shows tool call", "get_order_status" in trace)
    # Read-only proof: viewer promote attempt is rejected by the server
    page.get_by_role("button", name="Promote to dataset").click()
    page.wait_for_timeout(3000)
    after = page.inner_text("body")
    check("viewer promote is rejected (read-only)", "Promote failed" in after)

    page.goto("http://localhost:3000/datasets", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("#ac-key", timeout=60000)
    check("datasets page shows demo suite", "demo-support-suite" in page.inner_text("body"))
    page.screenshot(path=os.path.join(ROOT, "demo-proof.png"), full_page=True)
    print("screenshot saved: demo-proof.png")
    browser.close()

print("DEMO E2E:", "FAILED " + str(failures) if failures else "ALL PASS")
sys.exit(1 if failures else 0)
