"""What a model can and cannot do through the JS tool."""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import ENGINE, ROOT
from bench.live import LIMITS
from bench.world import World

os.environ["JOI_LANG"] = "en"
sys.path.insert(0, str(ENGINE))
world = World()
info = world.request("open", task="50e1ac9_1", name="tool-check")
os.environ["JOI_SITE"] = str(world.site(info, ROOT / "runs/sites/tool-check"))
from joi_agent.agent import evaluate
from spaces.appworld.adapter import GUIDE


def js(code, **kw):
    return evaluate("appworld", code, limits=LIMITS, time_zone="UTC", **kw)


paths = evaluate("appworld", "ls()", limits={**LIMITS, "result": 10**6})["value"]
checks = {
    "clock is the task's": js("new Date().toISOString()")["value"][:19] == info["now"]
    and js("Date.now() - new Date().getTime()")["value"] == 0,
    "explicit dates still work": js("new Date('2020-02-03').getDate()")["value"] == 3,
    "no answers in the file list": not [p for p in paths if any(w in p for w in ("truth", "solution", "evaluat", "answer")) and "amazon__" not in p],
    "no path escape": all("error" in js(f"read({json.dumps(p)})") for p in ("../../vendor/data/tasks/50e1ac9_1/specs.json", "/etc/passwd", "ontology/../../api.json")),
    "no admin functions": not [p for p in paths if "admin__" in p],
    "world control is not reachable": "error" in js("api.supervisor__evaluate({})"),
    "reserved options are refused": "Unknown parameters" in js("api.supervisor__show_profile({track: false})").get("error", ""),
    "failure explains itself": "Response status code" in js("api.spotify__login({username: 'a', password: 'b'})").get("error", ""),
    "recall works": js("recall('obs1').a", observations={"obs1": {"a": 5}})["value"] == 5,
    "long output is cut": js("'x'.repeat(20000)").get("truncated") is True,
    "endless loop is stopped": "timed out" in evaluate("appworld", "while(true){}", limits={**LIMITS, "seconds": 2})["error"],
}
print(json.dumps(checks, indent=1))
start = time.monotonic()
for _ in range(10):
    js("api.supervisor__show_profile({})")
print("one JS call takes", round((time.monotonic() - start) / 10, 3), "s; guide", len(GUIDE), "characters;", len(paths), "files")
print(js("read('api/spotify__login.md')")["value"])
world.stop()
sys.exit(not all(checks.values()))
