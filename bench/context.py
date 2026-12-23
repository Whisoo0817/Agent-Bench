"""How does accuracy change when the context grows? Compares the same requests asked
inside sessions and alone (--isolated)."""

import argparse
import json
from pathlib import Path

from .compare import compare
from .report import rows

EDGES = (0, 10_000, 20_000, 40_000, 60_000, 80_000, 10**9)


def read(folder):
    """{task: result with the prompt sizes of its first and longest call}"""
    out = {r["id"]: {**r, "first": 0, "longest": 0, "prompt": 0, "cached": 0, "ttft": 0} for r in rows(folder, "tasks")}
    begun = set()
    for c in sorted(rows(folder, "calls"), key=lambda c: c["index"]):
        if "usage" not in c:
            continue
        r, size = out[c["task"]], c["usage"]["prompt_tokens"]
        if c["task"] not in begun:
            begun.add(c["task"])
            r.update(first=size, ttft=c["ttft"], first_cached=(c["usage"].get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        r["longest"] = max(r["longest"], size)
        r["prompt"] += size
        r["cached"] += (c["usage"].get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    return out


def share(values):
    values = list(values)
    return f"{sum(values)}/{len(values)} ({100 * sum(values) / len(values):.0f}%)" if values else "-"


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bench.context", description=__doc__)
    p.add_argument("--sessions", nargs="+", required=True)
    p.add_argument("--alone", nargs="+", required=True)
    args = p.parse_args(argv)
    long, short = ([read(f) for f in side] for side in (args.sessions, args.alone))
    for name, side in (("sessions", long), ("alone", short)):
        every = [r for run in side for r in run.values()]
        print(
            f"{name}: per run {[sum(r['success'] for r in run.values()) for run in side]} of {len(side[0])},",
            f"all {share(r['success'] for r in every)}, errors {sum('error' in r for r in every)},",
            f"calls {mean(r.get('calls', 0) for r in every):.1f}, seconds {mean(r.get('seconds', 0) for r in every):.1f},",
            f"longest prompt mean {mean(r['longest'] for r in every):.0f} max {max(r['longest'] for r in every)},",
            f"cached {100 * sum(r['cached'] for r in every) / sum(r['prompt'] for r in every):.0f}%",
        )
    print("\nposition  sessions      alone         prompt at start  TTFT of first call (cached)")
    for n in range(1, max(r["position"] for r in long[0].values()) + 1):
        a, b = ([r for run in side for r in run.values() if r["position"] == n] for side in (long, short))
        print(
            f"{n:8}  {share(r['success'] for r in a):13} {share(r['success'] for r in b):13} {mean(r['first'] for r in a):10.0f}"
            f"       {mean(r['ttft'] for r in a):.2f} s ({100 * mean(r.get('first_cached', 0) / max(r['first'], 1) for r in a):.0f}%)"
        )
    print("\nprompt at start    sessions      same requests alone")
    alone = {t: mean(run[t]["success"] for run in short) for t in short[0]}
    for low, high in zip(EDGES, EDGES[1:], strict=False):
        part = [(t, r) for run in long for t, r in run.items() if low <= r["first"] < high]
        if part:
            print(f"{low:6}-{high if high < 10**9 else '':6}  {share(r['success'] for _, r in part):13} {100 * mean(alone[t] for t, _ in part):.0f}%")
    result = compare(args.alone, args.sessions)
    print("\n" + json.dumps({k: result[k] for k in ("base", "new", "difference", "difference_95", "p_value", "verdict", "lost", "gained")}))


if __name__ == "__main__":
    main()
