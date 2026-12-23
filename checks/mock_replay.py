"""Check measured QPS against a server whose capacity is known exactly."""

import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import ROOT, mock, replay

TTFT, TPOT, SLOTS = 0.05, 0.00004, 2

if __name__ == "__main__":
    recording = ROOT / "runs/mock/dev-gold"
    calls = replay.load(recording)
    work = sum(TTFT + TPOT * max(0, c["usage"]["completion_tokens"] - 1) for s in calls.values() for c in s)
    capacity = SLOTS * len(calls) / work
    print("sessions", len(calls), "calls", sum(map(len, calls.values())), "capacity", round(capacity, 2), "tasks/s")
    out = ROOT / "runs/mock/replay"
    shutil.rmtree(out, ignore_errors=True)

    def run(name, *options):
        # Each load has its own server, so the runs can go side by side.
        _, url = mock.Mock(TTFT, TPOT, SLOTS).start()
        return replay.main([str(recording), "--url", url, "--model", "gold", "--server", "mock",
                            "--out", str(out / name), *options])

    run("solo", "--solo")
    limit = ["--baseline", str(out / "solo/baseline.json"), "--sessions", "114", "--rates"]
    with ThreadPoolExecutor(3) as pool:
        table = [t[0] for t in pool.map(
            lambda x: run(f"load-{x}", *limit, str(round(capacity * x, 3))), (0.3, 0.6, 3))]
    low, middle, high = table
    checks = {
        "no errors": all(t["errors"] == 0 for t in table),
        "light load is valid": low["valid"],
        "overload is invalid": not high["valid"],
        "overload throughput equals capacity": abs(high["tasks_per_s"] / capacity - 1) < 0.12,
        "light load throughput follows arrivals": low["tasks_per_s"] < 0.45 * capacity,
    }
    print(json.dumps(checks, indent=1))
    sys.exit(not all(checks.values()))
