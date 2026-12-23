"""Choose tasks. The chosen set is also the denominator of every score."""

import json
from functools import cache

from . import VENDOR, suite

APPWORLD = ("train", "dev", "test_normal", "test_challenge")
TYPES = ("question", "control", "automation", "notice", "wishes", "procedure", "memory")
SPLITS = ("iot", "session", *APPWORLD)
DATA = VENDOR / "data"


def kind(path):
    """question = needs an answer, action = changes something. Hidden for test tasks."""
    if path.exists():
        return "action" if json.loads(path.read_text()) in (None, "null") else "question"


@cache
def load():
    from iot import sessions
    from iot.scenarios import TYPE_OF
    from iot.world import SCENARIOS, task_ids

    rows = {}
    for task in task_ids():
        name = task.rsplit("_", 1)[0]
        s = SCENARIOS[name]
        rows[task] = {
            "id": task, "scenario": name, "split": "iot", "type": TYPE_OF[name], "level": s.level,
            "num_apps": len(s.services), "kind": s.kind, "apps": s.services,
        }
    for task in sessions.task_ids():
        s = SCENARIOS[sessions.scenario_of(task)]
        rows[task] = {
            "id": task, "scenario": s.__name__, "split": "session", "type": TYPE_OF[s.__name__], "session": task.split("_")[0],
            "position": int(task.split("_")[1]), "level": s.level,
            "num_apps": len(s.services), "kind": s.kind, "apps": s.services,
        }
    for split in APPWORLD if DATA.exists() else ():
        for task in (DATA / f"datasets/{split}.txt").read_text().split():
            truth = DATA / "tasks" / task / "ground_truth"
            meta = json.loads((truth / "metadata.json").read_text())
            apps = truth / "required_apps.json"  # AppWorld hides this for test tasks
            rows[task] = {
                "id": task,
                "scenario": task.rsplit("_", 1)[0],
                "split": split,
                "level": meta["difficulty"],
                "num_apps": meta["num_apps"],
                "kind": kind(truth / "answer.json"),
                "apps": sorted(json.loads(apps.read_text())) if apps.exists() else None,
            }
    return rows


def add_options(parser):
    parser.add_argument("--split", nargs="+", choices=SPLITS, default=["iot"])
    parser.add_argument("--level", nargs="+", type=int, choices=(1, 2, 3))
    parser.add_argument("--type", nargs="+", choices=TYPES, help="what the request asks for, not for AppWorld tasks")
    parser.add_argument("--app", nargs="+", help="tasks using any of these services (not for AppWorld test tasks)")
    parser.add_argument("--kind", nargs="+", choices=("question", "action"), help="not for AppWorld test tasks")
    parser.add_argument("--num-apps", nargs="+", type=int, help="number of apps needed")
    parser.add_argument("--session", nargs="+", help="with --split session: only these, e.g. s1 s2")
    parser.add_argument("--task", nargs="+", help="exact task IDs, overrides other filters")
    parser.add_argument("--short", action="store_true", help="one task of every kind, for quick runs (36 of the 100 iot tasks)")
    parser.add_argument("--limit", type=int, help="first N after filtering")


def select(args):
    found = pick(args)
    if len({suite(r["split"]) for r in found}) > 1:
        raise ValueError("Run iot and AppWorld tasks separately")
    return found


def pick(args):
    rows = load()
    if args.task:
        unknown = set(args.task) - rows.keys()
        if unknown:
            raise ValueError(f"Unknown task IDs {sorted(unknown)}")
        return [rows[t] for t in dict.fromkeys(args.task)]
    if (args.app or args.kind) and any(s.startswith("test") for s in args.split):
        raise ValueError("AppWorld does not publish the apps and answers of test tasks. Use --level or --num-apps.")
    found = [
        r
        for r in rows.values()
        if r["split"] in args.split
        and (not args.session or r.get("session") in args.session)
        and (not args.short or r["id"].endswith("_1"))
        and (not args.type or r.get("type") in args.type)
        and (not args.level or r["level"] in args.level)
        and (not args.num_apps or r["num_apps"] in args.num_apps)
        and (not args.kind or r["kind"] in args.kind)
        and (not args.app or set(args.app) & set(r["apps"]))
    ]
    if not found:
        raise ValueError("No task matches the filters")
    return found[: args.limit]


def units(rows, isolated=False):
    """Lists of tasks that share one conversation."""
    if isolated or "session" not in rows[0]:
        return [[r] for r in rows]
    groups = {}
    for r in rows:
        groups.setdefault(r["session"], []).append(r)
    for name, part in groups.items():
        if [r["position"] for r in part] != list(range(1, len(part) + 1)) or len(part) != sum(
            r.get("session") == name for r in load().values()
        ):
            raise ValueError("A session runs as a whole. Add --isolated to run single requests of it.")
    return list(groups.values())


def selection(args):
    if args.task:
        return {"task": args.task}
    keys = ("split", "session", "type", "level", "app", "kind", "num_apps", "short", "limit")
    return {k: getattr(args, k) for k in keys if getattr(args, k)}
