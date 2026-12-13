"""Real browser E2E: drives the actual Loop dashboard UI in Chromium.

Flow: open one-click connect link -> overview shows guide + live data ->
Executions list loads -> open the real provider run's trace -> click
"Promote to dataset" -> click "Recorded replay". Asserts on visible UI text.
Writes dashboard-proof.png. Exit 0 only if every assertion passes.
"""
import os, re, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import httpx
from playwright.sync_api import sync_playwright

ROOT = os.path.join(os.path.dirname(__file__), "..")
creds = open(os.path.join(ROOT, ".dev-creds.txt")).read()
PID = re.search(r"Project ID: (\S+)", creds).group(1)
KEY = re.search(r"API Key: (\S+)", creds).group(1)
LINK = f"http://localhost:3000/?loop_key={KEY}&loop_project={PID}"
H = {"Authorization": f"Bearer {KEY}"}

# Resolve the real provider run id via API (navigation target only; all
# assertions below are on rendered UI).
exs = httpx.get(f"http://127.0.0.1:8000/v1/projects/{PID}/executions?limit=50&agent_name=real-support-agent",
                headers=H, timeout=10).json()["executions"]
target = [e for e in exs if e["external_id"] == "real-order-status"][0]
print("target execution:", target["id"], target["external_id"])

failures = []

def check(label, cond):
    print(("PASS " if cond else "FAIL ") + label, flush=True)
    if not cond:
        failures.append(label)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    # Fresh-browser Connect-button test (manual credential entry flow)
    page.goto("http://localhost:3000/", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("#k", timeout=20000)
    page.fill("#k", KEY)
    page.fill("#p", PID)
    page.get_by_role("button", name="Connect", exact=True).click()
    page.wait_for_selector("text=Connected —", timeout=20000)
    check("Connect button gives confirmation feedback", "Connected —" in page.inner_text("body"))
    page.goto(LINK, wait_until="domcontentloaded", timeout=180000)
    page.wait_for_timeout(3000)
    body = page.inner_text("body")
    check("overview connected (guide visible)", "How Loop works" in body)
    check("overview recent executions loaded", "load" in body.lower() or "support" in body.lower())

    page.goto("http://localhost:3000/executions", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("text=real-order-status", timeout=20000)
    check("executions list shows live data", "real-order-status" in page.inner_text("body"))

    page.goto(f"http://localhost:3000/executions/{target['id']}", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("text=Timeline", timeout=20000)
    page.wait_for_timeout(1500)
    trace = page.inner_text("body")
    check("trace timeline shows tool.request", "tool.request" in trace)
    check("trace shows real shipped output", "shipped" in trace.lower())

    page.get_by_role("button", name="Promote to dataset").click()
    try:
        page.wait_for_selector("text=Promoted to dataset", timeout=12000)
        promoted_ok = "Promoted to dataset" in page.inner_text("body")
    except Exception:
        # Re-runs: case already promoted in a previous run -> 409 is correct behavior
        page.wait_for_timeout(1500)
        promoted_ok = "already exists" in page.inner_text("body")
        print("(promote already applied in an earlier run — accepted)")
    check("promote button works from UI", promoted_ok)

    page.get_by_role("button", name="Recorded replay").click()
    page.wait_for_selector("text=Events reconstructed", timeout=20000)
    check("recorded replay summary works from UI", "Deterministic reconstruction" in page.inner_text("body"))

    # Datasets page shows the promoted case's dataset
    page.goto("http://localhost:3000/datasets", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("#ac-key", timeout=20000)
    check("datasets page shows promoted dataset", "promoted-cases" in page.inner_text("body"))
    # Visual dataset editor: add a case without any API/JSON knowledge
    page.select_option("#ac-ds", label="promoted-cases")
    page.fill("#ac-key", "browser-added-case")
    page.fill("#ac-exp", "Order A-1042 has been shipped via DHL.")
    page.get_by_role("button", name="Add case").click()
    page.wait_for_selector("text=browser-added-case", timeout=20000)
    check("dataset editor adds a case from the UI", "added" in page.inner_text("body").lower())
    page.screenshot(path=os.path.join(ROOT, "dashboard-proof.png"), full_page=True)
    print("screenshot saved: dashboard-proof.png")

    # Evaluations + Gates pages render with real data
    page.goto("http://localhost:3000/evaluations", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("text=Scheduled evaluations", timeout=20000)
    check("evaluations page renders schedules", "Scheduled evaluations" in page.inner_text("body"))
    page.goto("http://localhost:3000/gates", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("text=Run gate", timeout=20000)
    check("gates page renders", "Run gate" in page.inner_text("body"))
    page.goto("http://localhost:3000/settings", wait_until="domcontentloaded", timeout=180000)
    page.wait_for_selector("text=Audit activity", timeout=20000)
    check("settings shows audit activity", "Audit activity" in page.inner_text("body"))

    # Accessibility smoke: every form control labelled, every button named.
    a11y = page.evaluate("""() => {
      const unlabeled = [...document.querySelectorAll('input,select,textarea')]
        .filter(el => !(el.id && document.querySelector(`label[for="${el.id}"]`)) && !el.getAttribute('aria-label'));
      const nameless = [...document.querySelectorAll('button')].filter(b => !b.innerText.trim());
      return { unlabeled: unlabeled.length, nameless: nameless.length, lang: document.documentElement.lang || "" };
    }""")
    check("all form controls labelled (a11y)", a11y["unlabeled"] == 0)
    check("all buttons have discernible text (a11y)", a11y["nameless"] == 0)
    check("html lang declared (a11y)", a11y["lang"] == "en")

    browser.close()

print("BROWSER E2E:", "FAILED " + str(failures) if failures else "ALL PASS")
sys.exit(1 if failures else 0)
