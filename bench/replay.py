"""Replay recorded agent runs against a server and measure QPS.

Each recorded task is one session: its calls run in order with the recorded prompts,
output lengths and tool pauses. Sessions arrive as a Poisson process. The server must
accept min_tokens and ignore_eos (vLLM does), so every configuration does equal work.
Output text differs from the recording, so a reply is prefilled again in the next call."""

import argparse
import json
import random
import threading
import time
from pathlib import Path

from . import client, tasks
from .live import arrivals


def load(folder, chosen=None):
    """{conversation: [call]} with full messages. A failed call is refused."""
    sessions = {}
    for line in (Path(folder) / "calls.jsonl").read_text().splitlines():
        row = json.loads(line)
        if chosen is None or row["task"] in chosen:
            sessions.setdefault(row.get("unit", row["task"]), []).append(row)
    for task, rows in sessions.items():
        rows.sort(key=lambda r: r["index"])
        if any("error" in r for r in rows):
            raise ValueError(f"{task} has a failed call. Record it again.")
        messages = []
        for row in rows:
            change = row["messages"]
            messages = messages[: change["keep"]] + change["add"]
            row["prompt"] = messages
    return sessions


def session(calls, copy, args, start, rows, lock):
    time.sleep(max(0.0, start - time.monotonic()))
    began = time.monotonic()
    for i, call in enumerate(calls):
        if i:
            time.sleep(call["gap"] * args.tool_scale)
        messages = call["prompt"]
        if copy:
            # A repeated session must not hit the prefix cache of its first copy.
            messages = [dict(m) for m in messages]
            user = next(m for m in messages if m["role"] == "user")
            user["content"] = f"(session {copy}) {user['content']}"
        size = call["usage"]["completion_tokens"]
        body = {
            "model": args.model,
            "messages": messages,
            "max_tokens": size,
            "min_tokens": size,
            "ignore_eos": True,
            "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": args.thinking},
        }
        if call["tools"]:
            # "none" keeps the tools in the prompt but never stops on a parsed call.
            body.update(tools=[client.TOOL], tool_choice="none")
        row = {"task": call["task"], "copy": copy, "index": call["index"], "want": size}
        sent = time.monotonic()
        try:
            _, usage, timing = client.chat(args.url, body, args.timeout)
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
            row.update(timing, got=usage.get("completion_tokens"), prompt=usage.get("prompt_tokens"), cached=cached)
            if row["got"] != size:
                row["error"] = f"asked for {size} tokens, got {row['got']}"
        except client.CallError as exc:
            row["error"] = str(exc)
        row.update(sent=sent, ended=time.monotonic())
        with lock:
            rows.append(row)
        if "error" in row:
            break
    with lock:
        args.done.append({"arrived": start, "began": began, "ended": time.monotonic(), "ok": "error" not in row, "tasks": len({c["task"] for c in calls})})


def play(sessions, args, rate):
    """rate None runs one session at a time, for the unloaded baseline."""
    names = sorted(sessions)
    random.Random(args.seed).shuffle(names)
    count = args.sessions or len(names)
    plan = [(names[i % len(names)], i // len(names)) for i in range(count)]
    rows, lock = [], threading.Lock()
    args.done = []
    if rate is None:
        for name, copy in plan:
            session(sessions[name], copy, args, time.monotonic(), rows, lock)
    else:
        origin = time.monotonic() + 0.2
        threads = [
            threading.Thread(target=session, args=(sessions[n], c, args, origin + due, rows, lock))
            for (n, c), due in zip(plan, arrivals(count, rate, args.seed), strict=True)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    return rows, args.done


def quantile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))] if values else None


def judge(rows, done, args, baseline=None):
    good = [r for r in rows if "error" not in r]
    late = 0
    for r in good:
        base = (baseline or {}).get(f"{r['task']}/{r['index']}")
        limits = [(r["ttft"], args.ttft), (r["tpot"], args.tpot)]
        if base:
            limits += [(r["ttft"], args.ratio * base["ttft"]), (r["tpot"], args.ratio * base["tpot"])]
        # A one-token reply has no TPOT.
        late += any(limit and value > limit for value, limit in limits)
    span = max(d["ended"] for d in done) - min(d["arrived"] for d in done)
    errors = len(rows) - len(good)
    met = (len(good) - late) / len(rows)
    return {
        "sessions": len(done),
        "calls": len(rows),
        "errors": errors,
        "within_limits": round(met, 4),
        "valid": errors == 0 and met >= args.share,
        "tasks_per_s": round(sum(d["tasks"] for d in done if d["ok"]) / span, 4),
        "calls_per_s": round(len(good) / span, 4),
        "seconds": round(span, 2),
        "session_p50": round(quantile([d["ended"] - d["arrived"] for d in done], 0.5), 3),
        "session_p95": round(quantile([d["ended"] - d["arrived"] for d in done], 0.95), 3),
        **{
            f"{k}_{n}": round(quantile([r[k] for r in good], q), 5) if good else None
            for k in ("ttft", "tpot")
            for n, q in (("p50", 0.5), ("p95", 0.95), ("max", 1))
        },
        "cached_share": round(sum(r["cached"] or 0 for r in good) / sum(r["prompt"] for r in good), 4)
        if good and any(r["cached"] is not None for r in good)
        else None,
    }


def parser():
    p = argparse.ArgumentParser(prog="python -m bench.replay", description=__doc__)
    p.add_argument("recording", help="folder written by bench.live")
    p.add_argument("--url", default="http://127.0.0.1:8002/v1")
    p.add_argument("--model", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--rates", type=float, nargs="+", help="task arrivals per second, one run each")
    p.add_argument("--solo", action="store_true", help="one task at a time: writes baseline.json")
    p.add_argument("--baseline", type=Path, help="baseline.json of a --solo run")
    p.add_argument("--ratio", type=float, default=10, help="limit = ratio x baseline")
    p.add_argument("--ttft", type=float, default=0, help="absolute limit in seconds, 0 = off")
    p.add_argument("--tpot", type=float, default=0, help="absolute limit in seconds, 0 = off")
    p.add_argument("--share", type=float, default=1.0, help="share of calls that must meet them")
    p.add_argument("--sessions", type=int, help="default: each recorded task once")
    p.add_argument("--tool-scale", type=float, default=1.0, help="stretch recorded tool pauses")
    p.add_argument("--task", nargs="+")
    p.add_argument("--level", nargs="+", type=int, choices=(1, 2, 3))
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--thinking", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--timeout", type=float, default=600)
    p.add_argument("--server", default="", help="server settings, compared across runs")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    if args.solo == bool(args.rates):
        raise SystemExit("Choose either --solo or --rates")
    if not args.solo and not (args.baseline or args.ttft or args.tpot):
        raise SystemExit("Set --baseline, --ttft or --tpot, otherwise every speed is valid")
    known = tasks.load()
    if (args.task or args.level) and any(u not in known for u in load(args.recording)):
        raise SystemExit("Recorded sessions can only be replayed as a whole")
    sessions = {
        t: c
        for t, c in load(args.recording, set(args.task) if args.task else None).items()
        if not args.level or known[t]["level"] in args.level
    }
    if not sessions:
        raise SystemExit("No recorded task matches")
    baseline = json.loads(args.baseline.read_text()) if args.baseline else None
    if baseline is not None:
        lost = [c["task"] for s in sessions.values() for c in s if f"{c['task']}/{c['index']}" not in baseline]
        if lost:
            raise SystemExit(f"The baseline misses calls of {sorted(set(lost))[:5]}")
    folder = Path(args.out)
    folder.mkdir(parents=True, exist_ok=False)
    config = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}
    source = json.loads((Path(args.recording) / "config.json").read_text())["server"]
    config.update(tasks=sorted(sessions), models=client.models(args.url), recorded_on=source)
    (folder / "config.json").write_text(json.dumps(config, indent=1))
    table = []
    for rate in args.rates or [None]:
        rows, done = play(sessions, args, rate)
        result = {"rate": rate, **judge(rows, done, args, baseline)}
        table.append(result)
        with (folder / "calls.jsonl").open("a") as f:
            f.writelines(json.dumps({"rate": rate, **r}) + "\n" for r in rows)
        print(json.dumps(result), flush=True)
    if args.solo:
        if table[0]["errors"]:
            raise SystemExit("The baseline run had errors")
        first = {f"{r['task']}/{r['index']}": {"ttft": r["ttft"], "tpot": r["tpot"]} for r in rows if not r["copy"]}
        (folder / "baseline.json").write_text(json.dumps(first))
    (folder / "table.json").write_text(json.dumps(table, indent=1))
    return table


if __name__ == "__main__":
    main()
