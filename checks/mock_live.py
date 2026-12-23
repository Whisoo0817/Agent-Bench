"""Full live pipeline with the scripted server. gold must pass, damaged runs must fail."""

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import ROOT, live, mock, script

if __name__ == "__main__":
    kind, split, *extra = sys.argv[1:]
    out = ROOT / "runs/mock" / f"{split}-{kind}{''.join(extra)}"
    shutil.rmtree(out, ignore_errors=True)
    server, url = mock.Mock().start()
    result = live.main(["--url", url, "--model", kind, "--split", split, "--agents", "3", "--out", str(out), *extra])
    if kind != "gold":
        import json

        rows = [json.loads(x) for x in (out / "tasks.jsonl").read_text().splitlines()]
        real = [r for r in rows if script.damage(script.gold(r["id"]), kind)]
        print(kind, "applicable", len(real), "wrongly passed", [r["id"] for r in real if r["success"]])
