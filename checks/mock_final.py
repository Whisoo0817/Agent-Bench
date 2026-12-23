"""Recording, open-loop arrivals, baseline, replay and final score in one pass."""

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import ROOT, compare, live, mock, replay

if __name__ == "__main__":
    out = ROOT / "runs/mock/final"
    shutil.rmtree(out, ignore_errors=True)
    _, url = mock.Mock(0.02, 0.00002, 8).start()
    to = ["--url", url, "--model", "gold", "--server", "mock fp16"]
    live.main([*to, "--out", str(out / "live"), "--split", "dev", "--level", "2", "--agents", "4", "--rate", "3"])
    rows = [json.loads(x) for x in (out / "live/tasks.jsonl").read_text().splitlines()]
    print("tasks", len(rows), "latest start after its arrival", max(r["late"] for r in rows), "s")
    replay.main([str(out / "live"), *to, "--out", str(out / "solo"), "--solo"])
    replay.main([str(out / "live"), *to, "--out", str(out / "sweep"), "--baseline", str(out / "solo/baseline.json"), "--rates", "2", "4"])
    same = compare.main(["--base", str(out / "live"), "--new", str(out / "live"), "--replay", str(out / "sweep")])
    assert same["final"]["valid"] and same["final"]["rate"] == 4, same["final"]
    config = out / "sweep/config.json"
    config.write_text(json.dumps({**json.loads(config.read_text()), "server": "mock fp8"}))
    other = compare.main(["--base", str(out / "live"), "--new", str(out / "live"), "--replay", str(out / "sweep")])
    assert not other["final"]["valid"]
    config.write_text(json.dumps({**json.loads(config.read_text()), "server": "mock fp16", "recorded_on": "mock fp8"}))
    other = compare.main(["--base", str(out / "live"), "--new", str(out / "live"), "--replay", str(out / "sweep")])
    assert "recording" in other["final"]["reason"]
    print("FINAL OK")
