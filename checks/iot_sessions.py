"""Are the sessions right? Needs no model.

1. The JS solution of every request passes from its own starting state.
2. All solutions of a session pass one after another in the same building.
3. When every second request is skipped, exactly those fail and the others still pass.
4. Nothing done, or one write missing, always fails.
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import IOT, script
from bench.world import World
from iot import sessions
from iot import world as iot
from iot.scenarios import HELPER, SCENARIOS
from iot.services import API


def code(task):
    _, values = sessions.prepare(task)
    name = sessions.scenario_of(task)
    return f"const P = {json.dumps(values[name])};\n{HELPER}{SCENARIOS[name].js.strip()}"


def main():
    ids = sessions.task_ids()

    def run(session):
        world, out = World("iot"), {}
        mine = [t for t in ids if t.startswith(session + "_")]
        try:
            for t in mine:
                r = script.play(world, t, f"session-alone/{t}", [code(t)])
                out["alone", t] = {**r, **world.request("calls")}
            for mode in ("chain", "skip"):
                for i, t in enumerate(mine):
                    codes = [code(t)] if mode == "chain" or i % 2 else []
                    out[mode, t] = script.play(world, t, f"session-{mode}/{t}", codes, follow=i > 0)
        finally:
            world.stop()
        return out

    with ThreadPoolExecutor(6) as ex:
        found = {k: v for part in ex.map(run, sessions.plans()) for k, v in part.items()}
    bad = []
    for (mode, t), r in found.items():
        want = mode != "skip" or int(t.split("_")[1]) % 2 == 0
        if r["success"] != want or r["errors"]:
            bad.append((mode, t, sessions.scenario_of(t), r["problems"], r["errors"]))
    gold = {t: [(n, a) for n, a, _ in found["alone", t]["calls"]] for t in ids}
    (IOT / "gold_sessions.json").write_text(json.dumps(gold))
    host, wrong = iot.Host(), 0
    for t in ids:
        writes = [i for i, (n, _) in enumerate(gold[t]) if API[n]["write"]]
        for drop in (None, *writes):
            host.open(t)
            for i, (n, a) in enumerate(gold[t]):
                if i != drop and (drop is not None or n == "supervisor__complete_task"):
                    host.call(*n.split("__"), a if drop is not None else {})
            wrong += 1
            if host.evaluate()["success"]:
                bad.append(("passed although", "nothing was done" if drop is None else f"{gold[t][drop]} is missing", t))
    print("requests", len(ids), "| runs that must pass", 2 * len(ids) + len(ids) // 2, "| runs that must fail", wrong + len(ids) // 2)
    print("surprises", len(bad), *bad[:8], sep="\n")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
