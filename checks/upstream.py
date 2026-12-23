"""Upstream sanity: every released solution must pass, and doing nothing must fail."""

import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(job):
    import appworld
    from appworld import AppWorld

    appworld.update_root(str(ROOT / "vendor"))
    task, solve = job
    try:
        with AppWorld(
            task_id=task,
            experiment_name=f"upstream-{'solve' if solve else 'idle'}",
            ground_truth_mode="full",
            raise_on_failure=False,
        ) as world:
            if solve:
                code = world.task.ground_truth.compiled_solution_code
                world.execute(code + "\nsolution(apis, requester)")
            else:
                world.execute("apis.supervisor.complete_task()")
            result = world.evaluate()
            return task, solve, bool(result.success), result.pass_count, result.num_tests
    except Exception as exc:
        return task, solve, None, repr(exc)[:200], 0


if __name__ == "__main__":
    split = sys.argv[1]
    tasks = (ROOT / f"vendor/data/datasets/{split}.txt").read_text().split()
    started = time.monotonic()
    with Pool(6) as pool:
        rows = list(pool.imap_unordered(run, [(t, s) for t in tasks for s in (True, False)]))
    solved = [r for r in rows if r[1]]
    idle = [r for r in rows if not r[1]]
    print(split, "solutions pass", sum(r[2] is True for r in solved), "/", len(solved))
    print(split, "idle passes (should be 0)", sum(r[2] is True for r in idle), "/", len(idle))
    print("not as expected", [r for r in rows if r[2] is not r[1]][:10])
    print("seconds", round(time.monotonic() - started, 1))
    out = ROOT / "runs" / f"upstream-{split}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rows))
