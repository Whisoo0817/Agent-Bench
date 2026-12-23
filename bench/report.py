"""Summarise live runs: accuracy, how tasks ended, and the load they put on the server."""

import argparse
import json
from collections import Counter
from pathlib import Path

from .replay import quantile


def rows(folder, name):
    return [json.loads(x) for x in (Path(folder) / f"{name}.jsonl").read_text().splitlines()]


def spread(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {
        "mean": round(sum(values) / len(values), 4),
        **{k: round(quantile(values, q), 4) for k, q in (("p50", 0.5), ("p95", 0.95), ("max", 1))},
    }


def why(row):
    """One label per failed task."""
    if "error" in row:
        return "server or harness error"
    if row["stop"] == "invalid":
        return "unusable model reply"
    if row["stop"] == "length":
        return "output limit"
    if not row.get("completed"):
        return "did not finish the task"
    return "finished with a wrong result"


def report(folder):
    tasks, calls = rows(folder, "tasks"), [c for c in rows(folder, "calls") if "usage" in c]
    use = [c["usage"] for c in calls]
    prompt = sum(u["prompt_tokens"] for u in use)
    cached = [(u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0 for u in use]
    thought = [(u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0 for u in use]
    out = sum(u["completion_tokens"] for u in use)
    last = {}
    for c in calls:
        last[c["task"]] = max(last.get(c["task"], 0), c["usage"]["prompt_tokens"])
    return {
        "tasks": len(tasks),
        "passed": sum(t["success"] for t in tasks),
        "failures": dict(Counter(why(t) for t in tasks if not t["success"])),
        "llm_calls_per_task": spread([t.get("calls") for t in tasks]),
        "js_errors_per_task": spread([t.get("js_errors") for t in tasks]),
        "task_seconds": spread([t.get("seconds") for t in tasks]),
        "longest_prompt_per_task": spread(list(last.values())),
        "prompt_tokens": spread([u["prompt_tokens"] for u in use]),
        "output_tokens": spread([u["completion_tokens"] for u in use]),
        "thinking_share": round(sum(thought) / out, 3),
        "cached_share": round(sum(cached) / prompt, 3),
        "ttft": spread([c["ttft"] for c in calls]),
        "tpot": spread([c["tpot"] for c in calls if c["usage"]["completion_tokens"] > 1]),
        "tool_gap": spread([c["gap"] for c in calls if c["index"]]),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(prog="python -m bench.report", description=__doc__)
    p.add_argument("runs", nargs="+")
    for run in p.parse_args().runs:
        print(run, json.dumps(report(run), indent=1))
