"""Generate all_project_loop.md — the entire Loop project (docs + codebase)
in ONE markdown file.

Excludes (never included): .git, caches (__pycache__, .pytest_cache, .next),
node_modules, dist/build, pgdata-live, backups, loop-data, temp/db files,
binary files (images, databases), lockfiles (regeneratable), the output
file itself, and ALL secret files (.env, .env.provider, .dev-creds.txt,
pg_uri_live.txt).

Usage:  python scripts/generate_all_project.py [--output all_project_loop.md]
"""
import argparse, os, re, sys
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EXCLUDE_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "node_modules", ".next", "dist", "build", "pgdata-live", "backups",
    "loop-data", ".venv", "venv", ".turbo", "coverage", ".nyc_output",
}
EXCLUDE_FILES = {
    ".env", ".env.provider", ".dev-creds.txt", "pg_uri_live.txt",
    "all_project_loop.md", "loop.db", "smoke.db", "mig.db",
}
EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".db-wal", ".db-shm", "-wal", "-shm", ".log")
BINARY_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".db",
                   ".sqlite", ".sqlite3", ".zip", ".gz", ".woff", ".woff2", ".ttf", ".eot")
LOCKFILES = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock", "Cargo.lock"}
LANG = {
    ".py": "python", ".ts": "typescript", ".tsx": "tsx", ".js": "javascript",
    ".mjs": "javascript", ".json": "json", ".md": "markdown", ".yml": "yaml",
    ".yaml": "yaml", ".toml": "toml", ".txt": "text", ".sh": "bash",
    ".ps1": "powershell", ".css": "css", ".html": "html", ".svg": "xml",
    ".ini": "ini", ".example": "", "": "",
}


def is_excluded(rel: str) -> bool:
    parts = rel.replace(os.sep, "/").split("/")
    if any(p in EXCLUDE_DIRS for p in parts):
        return True
    name = parts[-1]
    if name in EXCLUDE_FILES or name in LOCKFILES:
        return True
    if name.endswith(EXCLUDE_SUFFIXES) or name.endswith(BINARY_SUFFIXES):
        return True
    return False


def fence_for(content: str) -> str:
    runs = [len(m.group(0)) for m in re.finditer(r"`{3,}", content)]
    return "`" * (max(runs) + 1 if runs else 3)


def collect(root: str, out_name: str):
    files, skipped = [], []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS)
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)
            if fn == out_name:
                continue
            if is_excluded(rel):
                skipped.append(rel.replace(os.sep, "/"))
                continue
            files.append((rel.replace(os.sep, "/"), full))
    files.sort(key=lambda t: t[0])
    return files, sorted(set(skipped))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", default="all_project_loop.md")
    ap.add_argument("--root", default=ROOT)
    args = ap.parse_args()
    root = os.path.abspath(args.root)
    out_path = os.path.join(root, args.output)

    files, skipped = collect(root, args.output)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        "# Loop — Complete Project (docs + codebase)",
        "",
        f"Generated: {now} by `scripts/generate_all_project.py`.",
        "",
        "Excludes caches/temp/binaries/lockfiles and ALL secret files "
        "(`.env`, `.env.provider`, `.dev-creds.txt`, `pg_uri_live.txt`) — "
        "configure real secrets from `.env.example` / `.env.production.example`.",
        "",
        f"**{len(files)} files included.** Regenerate anytime:",
        "",
        "```bash",
        "python scripts/generate_all_project.py",
        "```",
        "",
        "## Contents",
        "",
    ]
    for rel, _ in files:
        lines.append(f"- `{rel}`")
    lines += ["", "---", ""]

    total_bytes = 0
    for rel, full in files:
        try:
            content = open(full, encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            skipped.append(rel + " (unreadable/binary)")
            continue
        total_bytes += len(content.encode())
        ext = os.path.splitext(rel)[1].lower()
        lang = LANG.get(ext, "")
        if rel.endswith(".example"):
            lang = ""
        fence = fence_for(content)
        lines.append(f"## `{rel}`")
        lines.append("")
        lines.append(fence + lang)
        lines.append(content.rstrip("\n"))
        lines.append(fence)
        lines.append("")

    lines += ["---", "", "## Excluded (not in this bundle)", ""]
    lines.append(f"{len(skipped)} paths excluded (caches, temp, binaries, lockfiles, secrets).")
    lines.append("")

    text = "\n".join(lines)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    size_kb = os.path.getsize(out_path) // 1024
    print(f"wrote {out_path}  ({len(files)} files, {size_kb} KiB, {len(skipped)} excluded)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
