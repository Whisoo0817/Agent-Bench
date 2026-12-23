"""Every test task must load and grade, and doing nothing must fail. Prints totals only."""

import sys
import time
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(task):
    import appworld
    from appworld import AppWorld

    appworld.update_root(str(ROOT / "vendor"))
    try:
        with AppWorld(task_id=task, experiment_name="idle-test") as world:
            world.execute("apis.supervisor.complete_task()")
            return bool(world.evaluate().success)
    except Exception as exc:
        return repr(exc)[:200]


if __name__ == "__main__":
    split, part = sys.argv[1], sys.argv[2:]
    ids = (ROOT / f"vendor/data/datasets/{split}.txt").read_text().split()
    started = time.monotonic()
    with Pool(5) as pool:
        out = pool.map(run, ids)
    print(split, "graded", sum(isinstance(x, bool) for x in out), "/", len(ids), "passed idle", out.count(True),
          "errors", [x for x in out if isinstance(x, str)][:3], round(time.monotonic() - started, 1), "s")
