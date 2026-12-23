"""Did an optimisation keep the accuracy? Compares two sets of live runs task by task."""

import argparse
import json
import random
from fractions import Fraction
from math import lcm
from pathlib import Path


def read(folders):
    """{task: (scenario, level, mean success over repeats)}"""
    seen = {}
    for folder in folders:
        path = Path(folder) / "tasks.jsonl"
        if not path.exists():
            raise SystemExit(f"{path} not found. Give single runs, for bench.qps e.g. {folder}/u4-r*")
        for line in path.read_text().splitlines():
            r = json.loads(line)
            if "error" in r:
                raise SystemExit(f"{folder} had server errors ({r['id']}: {r['error'][:200]}). Such a run says nothing about accuracy")
            seen.setdefault(r["id"], []).append(r)
    counts = {len(v) for v in seen.values()}
    if counts != {len(folders)}:
        raise ValueError("Repeats of one side must cover the same tasks")
    return {t: (v[0]["scenario"], v[0]["level"], sum(r["success"] for r in v) / len(v)) for t, v in seen.items()}


def flip_test(differences):
    """Two-sided exact test: how often would random signs give a sum at least this large?
    With one run on each side this is McNemar's test. With repeats a task that changed in
    one run of four counts a quarter, not as much as a task that changed completely."""
    unit = lcm(*(Fraction(d).limit_denominator(1000).denominator for d in differences), 1)
    sizes = [abs(round(d * unit)) for d in differences]
    ways = {0: 1}
    for size in filter(None, sizes):
        step = {}
        for total, n in ways.items():
            for t in (total - size, total + size):
                step[t] = step.get(t, 0) + n
        ways = step
    seen = abs(sum(round(d * unit) for d in differences))
    return sum(n for t, n in ways.items() if abs(t) >= seen) / sum(ways.values())


def interval(base, new, keep, rounds=5000, seed=0):
    """95% interval of new - keep x base. Resamples whole scenarios, because the three
    variants of a scenario tend to pass or fail together."""
    groups = {}
    for task, (scenario, _, value) in base.items():
        groups.setdefault(scenario, []).append((value, new[task][2]))
    parts = [(sum(b for b, _ in g), sum(n for _, n in g), len(g)) for g in groups.values()]
    rng, out = random.Random(seed), []
    for _ in range(rounds):
        pick = rng.choices(parts, k=len(parts))
        size = sum(p[2] for p in pick)
        out.append((sum(p[1] for p in pick) - keep * sum(p[0] for p in pick)) / size)
    out.sort()
    return out[int(0.025 * rounds)], out[int(0.975 * rounds)]


def compare(base_runs, new_runs, keep=0.95):
    base, new = read(base_runs), read(new_runs)
    if base.keys() != new.keys():
        raise ValueError(f"Different task sets: {len(base)} and {len(new)} tasks")
    n = len(base)
    a, b = (sum(v[2] for v in side.values()) / n for side in (base, new))
    lost = sorted(t for t in base if new[t][2] < base[t][2])
    gained = sorted(t for t in base if new[t][2] > base[t][2])
    low, high = interval(base, new, 1.0)
    margin_low, margin_high = interval(base, new, keep)
    if margin_low >= 0:
        verdict = "kept"
    elif margin_high < 0:
        verdict = "dropped"
    else:
        verdict = "undecided"  # more tasks or repeats are needed
    return {
        "tasks": n,
        "base": round(a, 4),
        "new": round(b, 4),
        "difference": round(b - a, 4),
        "difference_95": [round(low, 4), round(high, 4)],
        "point_rule": b >= keep * a,
        "verdict": verdict,
        "keep": keep,
        "lost": lost,
        "gained": gained,
        "p_value": round(flip_test([new[t][2] - base[t][2] for t in base]), 5),
        "by_level": {
            k: [round(sum(s[t][2] for t in ids) / len(ids), 4) for s in (base, new)]
            for k in (1, 2, 3)
            if (ids := [t for t in base if base[t][1] == k])
        },
    }


AGENT = ("split", "thinking", "steps", "max_tokens", "result_chars", "error_streak", "turn_marker", "isolated")


def same_agent(folders):
    """Stop when the runs differ in more than the server."""
    seen = {}
    for folder in folders:
        path = Path(folder) / "config.json"
        if not path.exists():
            raise SystemExit(f"{path} not found. Give single runs, for bench.qps e.g. {folder}/u4-r*")
        config = json.loads(path.read_text())
        for key in AGENT:
            seen.setdefault(key, set()).add(json.dumps(config.get(key)))
    if mixed := {k: sorted(v) for k, v in seen.items() if len(v) > 1}:
        raise SystemExit(f"These options of the agent differ between the runs: {mixed}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bench.compare", description=__doc__)
    p.add_argument("--base", nargs="+", required=True, help="one or more repeated live runs")
    p.add_argument("--new", nargs="+", required=True)
    p.add_argument("--keep", type=float, default=0.95, help="share of base accuracy to keep")
    p.add_argument("--replay", help="replay folder of the new configuration, for the final score")
    args = p.parse_args(argv)
    same_agent([*args.base, *args.new])
    result = compare(args.base, args.new, args.keep)
    if args.replay:
        result["final"] = final(result, args)
    print(json.dumps(result, indent=1))
    return result


def final(result, args):
    folder = Path(args.replay)
    config = json.loads((folder / "config.json").read_text())
    live = [json.loads((Path(r) / "config.json").read_text())["server"] for r in args.new]
    scores = [json.loads((Path(r) / "score.json").read_text()) for r in args.new]
    if {config["server"], *live} != {config["server"]} or not config["server"]:
        return {"valid": False, "reason": "Accuracy and speed need the same non-empty --server"}
    if config["recorded_on"] != config["server"]:
        # An optimisation can make the agent take more turns. Its own recording shows that.
        return {"valid": False, "reason": "Replay a recording made with the same --server"}
    if any(s["errors"] for s in scores):
        return {"valid": False, "reason": "The live run had errors"}
    if not result["point_rule"]:
        return {"valid": False, "reason": "Accuracy is below the limit"}
    good = [r for r in json.loads((folder / "table.json").read_text()) if r["valid"] and r["rate"]]
    if not good:
        return {"valid": False, "reason": "No arrival rate met the latency limits"}
    best = max(good, key=lambda r: r["tasks_per_s"])
    return {"valid": True, **{k: best[k] for k in ("rate", "tasks_per_s", "calls_per_s")}}


if __name__ == "__main__":
    main()
