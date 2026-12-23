"""Mean and 95% confidence interval over repeated bench.qps runs.

Runs with the same server text, load, model, tasks and agent options belong together, also when they
are in several folders. Runs with errors are left out."""

import argparse
import json
import sys
from math import sqrt
from pathlib import Path
from statistics import mean, stdev

SETTING = ("server", "speech", "background", "background_memory", "users", "setup")
# 97.5% points of Student's t for 1, 2, 3 ... degrees of freedom
T = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093)


def spread(values):
    if len(values) < 2:
        return {"mean": values[0]}
    half = (T[len(values) - 2] if len(values) - 2 < len(T) else 1.96) * stdev(values) / sqrt(len(values))
    return {"mean": round(mean(values), 4), "half_95": round(half, 4)}


def summarise(rows):
    groups = {}
    for r in rows:
        if r["errors"]:
            print(f"Left out, {r['errors']} errors: {r['server']}, {r['users']} users, {r.get('run', '')}", file=sys.stderr)
            continue
        r = {**r, "accuracy": r["passed"] / r["requests"]}
        groups.setdefault(tuple(r.get(k, 0) for k in SETTING), []).append(r)
    out = []
    for setting, runs in groups.items():
        if len({r["requests"] for r in runs}) > 1:
            raise SystemExit(f"Runs with different requests in one group: {setting}")
        keys = [k for k, v in runs[0].items() if k not in (*SETTING, "requests", "run") and isinstance(v, int | float)]
        out.append({
            **dict(zip(SETTING, setting, strict=True)),
            "runs": len(runs),
            "requests": runs[0]["requests"],
            **{k: spread([r[k] for r in runs]) for k in keys if all(r.get(k) is not None for r in runs)},
            "time_share": {k: round(mean(r["time_share"][k] for r in runs), 3) for k in runs[0].get("time_share", {})},
        })
    return out


def text(row, key, digits):
    v = row.get(key)
    if v is None:
        return "-"
    return f"{v['mean']:.{digits}f}" + (f" ± {v['half_95']:.{digits}f}" if "half_95" in v else "")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bench.summary", description=__doc__)
    p.add_argument("folders", nargs="+", help="output folders of bench.qps")
    p.add_argument("--out", help="also write the numbers as JSON")
    args = p.parse_args(argv)
    files = [Path(f) / "qps.json" for f in args.folders]
    if missing := [str(f) for f in files if not f.exists()]:
        raise SystemExit(f"Not found: {missing}. Give the --out folders of bench.qps, not the runs inside")
    table = summarise([r for f in files for r in json.loads(f.read_text())])
    if args.out:
        Path(args.out).write_text(json.dumps(table, indent=1))
    print("| server | speech | background | users | runs | requests/s | output tokens/s | request p50 (s) | TTFT p95 (s) | TPOT p50 (ms) | cached | accuracy |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in table:
        cells = [text(r, k, d) for k, d in (("requests_per_s", 3), ("output_tokens_per_s", 0), ("request_s_p50", 1), ("ttft_p95", 2), ("tpot_ms_p50", 1), ("cached_share", 2), ("accuracy", 3))]
        print("|", " | ".join(str(x) for x in (r["server"], r["speech"], f"{r['background']:g}%", r["users"], r["runs"], *cells)), "|")
    return table


if __name__ == "__main__":
    main()
