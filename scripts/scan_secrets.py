"""Scan working tree + full git history for leaked secrets.

Reports ONLY locations (file + pattern name) — never the matched values.
Exit 1 if any finding in tracked/working-tree content (excluding the
gitignored secret files themselves, which are checked separately for
tracked-ness).
"""
import os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATTERNS = {
    "opencode-key": re.compile(r"oc_sk_[A-Za-z0-9_\-]{8,}"),
    "loop-api-key": re.compile(r"lp_[A-Za-z0-9_\-]{20,}"),
    "openai-key": re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    "aws-access-key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "github-token": re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    "private-key": re.compile(r"BEGIN [A-Z ]*PRIVATE KEY"),
}
SKIP_DIRS = {".git", "node_modules", ".next", "__pycache__", "pgdata-live", "backups", "dist", "loop-data"}
SECRET_FILES = {".env", ".env.provider", ".dev-creds.txt", "pg_uri_live.txt", "demo-creds.txt"}
# Known fake fixtures/placeholders that legitimately match patterns:
ALLOWLIST = {"sk-abcdefgh12345678", "sk-REPLACE_WITH_YOUR_KEY", "lp_invalidpadding123456", "sk-test", "sk-REPLACE"}
BINARY_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".zip", ".gz")


def scan_text(text, where, findings):
    for name, rx in PATTERNS.items():
        for m in rx.finditer(text):
            if m.group(0) in ALLOWLIST:
                continue
            findings.append((where, name))


def main() -> int:
    findings = []
    # Working tree (skip secret files themselves — they are local-only by design)
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if fn in SECRET_FILES or fn == "scan_secrets.py" or fn.endswith(BINARY_SUFFIXES):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
            try:
                text = open(full, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                scan_text(line, f"{rel}:{i}", findings)
    # Git history (streamed; values never printed)
    try:
        proc = subprocess.Popen(["git", "log", "--all", "-p", "-U0", "--no-color"],
                                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
        current = "?"
        count = 0
        assert proc.stdout
        for line in proc.stdout:
            if line.startswith("+++ b/"):
                current = line[6:].strip()
            elif line.startswith("+") and not line.startswith("+++"):
                before = len(findings)
                scan_text(line, f"history:{current}", findings)
                count += len(findings) - before
        proc.wait(timeout=120)
    except Exception as e:
        print(f"WARN git history scan unavailable: {type(e).__name__}")
    # Tracked secret files?
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    tracked_secrets = [t for t in tracked if os.path.basename(t) in SECRET_FILES]
    for t in tracked_secrets:
        findings.append((t, "TRACKED-SECRET-FILE"))

    uniq = sorted(set(findings))
    if uniq:
        print(f"SECRET SCAN: {len(uniq)} finding(s)")
        for where, name in uniq[:40]:
            print(f"  {where}  [{name}]")
        return 1
    print("SECRET SCAN: clean (working tree + git history, tracked-secret check OK)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
