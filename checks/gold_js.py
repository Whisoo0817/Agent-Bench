"""Replay each released solution's API calls through the engine's JS tool.
A pass proves the JS path reaches the same end state as AppWorld's own Python path."""

import json

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import catalog, script, tasks
from bench.world import World

if __name__ == "__main__":
    catalog.build()
    rows = [r for r in tasks.load().values() if r["split"] in sys.argv[1:]]
    pool = Queue()
    worlds = [World() for _ in range(6)]
    for w in worlds:
        pool.put(w)

    def one(row):
        world = pool.get()
        try:
            return row["id"], script.play(world, row["id"], "gold-js", script.steps(script.gold(row["id"])))
        except Exception as exc:
            return row["id"], {"success": False, "error": repr(exc)[:300]}
        finally:
            pool.put(world)

    started = time.monotonic()
    with ThreadPoolExecutor(6) as ex:
        out = dict(ex.map(one, rows))
    for w in worlds:
        w.stop()
    bad = {k: v for k, v in out.items() if not v["success"]}
    print("JS gold pass", len(out) - len(bad), "/", len(out), round(time.monotonic() - started, 1), "s")
    print(json.dumps(dict(list(bad.items())[:5]), indent=1)[:3000])
