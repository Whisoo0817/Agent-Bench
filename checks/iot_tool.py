"""What a model can and cannot do through the JS tool in the IoT suite."""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import ENGINE, ROOT
from bench.live import LIMITS
from bench.world import World

os.environ["JOI_LANG"] = "en"
sys.path.insert(0, str(ENGINE))
world = World("iot")
info = world.request("open", task="guest_codes_1", name="tool")
os.environ["JOI_SITE"] = str(world.site(info, ROOT / "runs/sites/iot-tool"))
from joi_agent.agent import evaluate


def js(code):
    return evaluate("appworld", code, limits={**LIMITS, "result": 10**5}, time_zone="UTC")


def refused(code, words):
    return words in js(code).get("error", "")


paths = js("ls()")["value"]
text = json.dumps([js(f"read({json.dumps(p)})").get("value") for p in paths])
checks = {
    "clock is the task's": js("new Date().toISOString()")["value"][:19] == info["now"],
    "every function has a document": sum(p.startswith("api/") for p in paths) == len(json.loads((ROOT / "build/iot/catalog/api.json").read_text())),
    "files hold no task data": not any(w in text for w in ("Guest Stays", "gold", "expected", "guest_codes")),
    "no path escape": all("error" in js(f"read({json.dumps(p)})") for p in ("../gold.json", "../../iot/gold.json", "/etc/passwd", "ontology/../../gold.json")),
    "grader is not reachable": all("error" in js(c) for c in ("api.supervisor__evaluate({})", "api.supervisor__calls({})", "api.supervisor__open({})")),
    "unknown parameter": refused("api.home__list_rooms({level: 1})", "Unknown parameters"),
    "missing parameter": refused("api.devices__show_device({})", "Missing parameter device_id"),
    "wrong type": refused("api.devices__show_device({device_id: 'x'})", "must be of type integer"),
    "unknown ID": refused("api.devices__turn_on({device_id: 1})", "No device with ID 1"),
    "wrong device type": refused("const l = api.devices__list_devices({device_type: 'light'})[0]; api.climate__set_mode({device_id: l.device_id, mode: 'cool'})", "is a light"),
    "bad date": refused("const d = api.devices__list_devices({device_type: 'tv'})[0]; api.energy__list_daily_usage({device_id: d.device_id, start_date: 'yesterday'})", "must look like"),
    "page limit": refused("api.home__list_rooms({page_limit: 50})", "from 1 to 20"),
    "refused calls change nothing": not [p for p in world.request("evaluate")["problems"] if p.startswith("devices")],
}
print(json.dumps(checks, indent=1), len(paths), "files")
print(js("read('api/devices__list_devices.md')")["value"])
world.stop()
sys.exit(not all(checks.values()))
