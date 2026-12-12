"""Release-version consistency gate.

One service version (backend/app/version.py) must match: backend pyproject,
Python SDK package + __version__, TypeScript SDK package.json, frontend
package.json, and the FastAPI/health version wired from the same constant.
Exits non-zero on drift. Run in CI and before tagging.
"""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    return open(os.path.join(ROOT, rel), encoding="utf-8").read()


def main() -> int:
    expected = None
    m = re.search(r'__version__\s*=\s*"([^"]+)"', read("backend/app/version.py"))
    if not m:
        print("FAIL cannot read backend/app/version.py")
        return 1
    expected = m.group(1)
    checks = []

    def check(name, found):
        ok = found == expected
        checks.append(ok)
        print(f"{'PASS' if ok else 'FAIL'} {name}: {found} (expected {expected})")

    check("backend pyproject", re.search(r'^version\s*=\s*"([^"]+)"', read("backend/pyproject.toml"), re.M).group(1))
    check("python sdk pyproject", re.search(r'^version\s*=\s*"([^"]+)"', read("sdk/pyproject.toml"), re.M).group(1))
    check("python sdk __version__", re.search(r'__version__\s*=\s*"([^"]+)"', read("sdk/loop_sdk/__init__.py")).group(1))
    check("typescript sdk package.json", json.loads(read("sdk-ts/package.json"))["version"])
    check("frontend package.json", json.loads(read("frontend/package.json"))["version"])
    main_src = read("backend/app/main.py")
    wiring_ok = "version=__version__" in main_src and '"version": __version__' in main_src
    checks.append(wiring_ok)
    print(f"{'PASS' if wiring_ok else 'FAIL'} fastapi/health version wiring: {'wired to version.py' if wiring_ok else 'NOT wired'}")
    print("VERSION CONSISTENCY:", "OK" if all(checks) else "FAILED")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
