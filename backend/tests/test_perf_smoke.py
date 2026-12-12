"""Perf smoke: measured, printed, generous bound (no invented claims)."""
import time
from conftest import make_execution


def test_ingestion_throughput_smoke(client, boot):
    t0 = time.time()
    n = 25
    for i in range(n):
        make_execution(client, boot, f"perf-{i}", "payload")
    dt = time.time() - t0
    per = dt / n * 1000
    print(f"\n[perf] {n} executions ingested in {dt:.2f}s ({per:.1f} ms/exec, SQLite, local TestClient)")
    assert per < 2000  # smoke bound only; real numbers in REPORT.md
