"""Turn AppWorld's released API logs into JS steps. Used only to test the benchmark
itself on train/dev, never as input for a real model."""

import json
import re
from functools import cache

from iot.services import API

from . import ENGINE, IOT, ROOT, VENDOR

STEP_CALLS = 40
# A correct run plus one note nobody asked for.
EXTRA = """{
  const {email} = api.supervisor__show_profile({});
  const {password} = api.supervisor__show_account_passwords({}).find(p => p.account_name === "simple_note");
  const {access_token} = api.simple_note__login({username: email, password});
  api.simple_note__create_note({title: "Extra", content: "Not requested", access_token});
}"""


IOT_EXTRA = """api.notes__create_note({title: "Extra", content: "Not requested"});"""


@cache
def routes():
    out = []
    for path in (VENDOR / "data/api_docs/standard").glob("*.json"):
        for api, row in json.loads(path.read_text()).items():
            pattern = re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", row["path"])
            types = {p["name"]: p["type"] for p in row["parameters"]}
            out.append((row["method"].lower(), re.compile(pattern), f"{path.stem}__{api}", types))
    # Literal paths first, so /songs/top never matches /songs/{id}.
    return sorted(out, key=lambda r: r[1].groups)


def gold(task):
    """[(function, arguments)] in the order of the released solution."""
    if task in (found := iot_gold()):
        return [(name, args) for name, args in found[task]]
    path = VENDOR / "data/tasks" / task / "ground_truth/api_calls.json"
    calls = []
    for row in json.loads(path.read_text()):
        for method, pattern, name, types in routes():
            if method == row["method"] and (m := pattern.fullmatch(row["url"])):
                found = {k: int(v) if "integer" in types[k] else v for k, v in m.groupdict().items()}
                calls.append((name, {**row["data"], **found}))
                break
        else:
            raise ValueError(f"No function for {row['method']} {row['url']}")
    return calls


@cache
def iot_gold():
    """Calls of our JS solutions, written by checks/iot.py and checks/iot_sessions.py."""
    files = [IOT / n for n in ("gold.json", "gold_sessions.json")]
    return {k: v for f in files if f.exists() for k, v in json.loads(f.read_text()).items()}


def steps(calls):
    """JS snippets that a model could have written, several calls in each."""
    for i in range(0, len(calls), STEP_CALLS):
        part = calls[i : i + STEP_CALLS]
        # Some solutions probe on purpose, e.g. try each payment card until one works.
        lines = (
            n if n in (EXTRA, IOT_EXTRA) else f"try {{ api.{n}({json.dumps(a)}) }} catch (e) {{ failed++ }}"
            for n, a in part
        )
        yield "let failed = 0;\n" + "\n".join(lines) + "\n({calls: %d, failed})" % len(part)


def damage(calls, kind):
    """Plausible wrong runs. None means this kind does not apply to the task."""
    end = len(calls) - 1
    name, args = calls[end]
    assert name == "supervisor__complete_task"
    writes = [i for i, (n, _) in enumerate(calls[:end]) if changes(n)]
    if kind == "unfinished":
        return calls[:end]
    if kind == "wrong_answer":
        if args.get("answer") is None:
            return None
        return [*calls[:end], (name, {**args, "answer": "zzz"})]
    if kind == "missing_write":
        return [c for i, c in enumerate(calls) if i != writes[-1]] if writes else None
    if kind == "extra_write":
        iot = all(n in API for n, _ in calls)
        return [*calls[:end], (IOT_EXTRA if iot else EXTRA, {}), calls[end]]
    raise ValueError(kind)


def changes(name):
    if name in API:
        return API[name]["write"]
    method = next(r[0] for r in routes() if r[2] == name)
    return method != "get" and not name.endswith(("__login", "__complete_task"))


def play(world, task, name, codes, follow=False):
    import os
    import subprocess
    import sys

    info = world.request("open", task=task, name=name, **({"follow": True} if follow else {}))
    site = world.site(info, ROOT / "runs/sites" / name / task)
    errors = []
    for code in codes:
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "joi_agent.worker"],
            cwd=ENGINE,
            env={"PYTHONUTF8": "1", "JOI_SITE": str(site), "TZ": "UTC", "PATH": os.environ["PATH"]},
            input=json.dumps({"space": "appworld", "code": code, "limits": {"calls": 1000, "arguments": 65536}}),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        reply = json.loads(proc.stdout) if proc.returncode == 0 else {"error": proc.stderr[-500:]}
        if "error" in reply:
            errors.append(reply["error"])
    return {**world.request("evaluate"), "errors": errors[:3]}
