"""Run the real agent on the chosen tasks and grade the end state."""

import argparse
import json
import multiprocessing
import os
import random
import sys
import time
from pathlib import Path

from iot.sessions import GUIDE as SESSION_GUIDE

from . import CATALOG, ENGINE, GUIDES, IOT, ROOT, client, speech, suite, tasks

LIMITS = {
    "code": 32768,
    "seconds": 60,
    "result": 10000,
    "calls": 1000,
    "arguments": 65536,
    "error": 1000,
    "memory_mb": 64,
    "observations": 1000,
}


def arrivals(count, rate, seed):
    """Seconds at which each task may start. Rate 0 means as soon as an agent is free."""
    if not rate:
        return [0.0] * count
    rng, now, out = random.Random(seed), 0.0, []
    for _ in range(count):
        out.append(now)
        now += rng.expovariate(rate)
    # Exact mean gap, so a short run cannot beat its own arrival rate by luck.
    return [t * count / rate / now for t in out]


def delta(previous, messages):
    """Store only what changed since the last call of the same task."""
    keep = 0
    for a, b in zip(previous, messages, strict=False):
        if a != b:
            break
        keep += 1
    return {"keep": keep, "add": messages[keep:]}


def solve(world, unit, args, origin, emit):
    """Work on the tasks of one conversation and yield a result for each."""
    state = {"previous": [], "count": 0, "ended": None, "agent": None}
    for task in unit:
        try:
            yield one(world, task, unit, args, origin, emit, state)
        except Exception as exc:
            yield {**about(task), "success": False, "error": repr(exc)[:1000], "stop": "harness"}


def about(task):
    keys = ("id", "scenario", "split", "type", "level", "num_apps", "session", "position")
    return {k: task[k] for k in keys if k in task}


def one(world, task, unit, args, origin, emit, log):
    from joi_agent.agent import Conversation

    name = Path(args.out).name
    follow = {"follow": True} if task is not unit[0] else {}
    info = world.request("open", task=task["id"], name=name, **follow)
    os.environ["JOI_SITE"] = str(world.site(info, Path(args.out) / "sites" / task["id"]))

    wait = origin + task["due"] - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    started = time.monotonic()
    before, spoken = log["count"], {}
    if args.speech:
        spoken["stt"] = speech.listen(args.speech, info["instruction"], origin)
    log["ended"] = time.monotonic() if args.speech else log["ended"] or started

    def chat(messages, allow_tools, limit=args.max_tokens):
        body = {
            "model": args.model,
            "messages": messages,
            "max_tokens": limit,
            "temperature": 0,
            "seed": 0,
            "chat_template_kwargs": {"enable_thinking": args.thinking},
        }
        if allow_tools:
            body.update(tools=[client.TOOL], tool_choice="auto")
        sent = time.monotonic()
        row = {
            "task": task["id"],
            "unit": task["session"] if len(unit) > 1 else task["id"],
            "index": log["count"],
            "sent": round(sent - origin, 6),
            "gap": round(sent - log["ended"], 6),
            "tools": bool(allow_tools),
            "messages": delta(log["previous"], messages),
        }
        log["previous"] = json.loads(json.dumps(messages))
        log["count"] += 1
        try:
            message, usage, timing = client.chat(args.url, body, args.timeout, task["id"])
        except client.CallError as exc:
            emit("calls", {**row, "error": str(exc)})
            raise
        log["ended"] = time.monotonic()
        emit("calls", {**row, "reply": message, "usage": usage, **timing})
        return message, usage

    who = info["supervisor"]
    intro = info.get("intro") or f"I am {who['first_name']} {who['last_name']}."
    question = (
        f"{intro} My email is {who['email']} and my "
        f"phone number is {who['phone_number']}.\n\nTask: {info['instruction']}"
    )
    if follow:
        question = f"Task: {info['instruction']}"
    agent = log["agent"] = log["agent"] or Conversation(
        "appworld",
        chat=lambda *a, **k: log["chat"](*a, **k),
        budget=args.steps,
        time_zone="UTC",
        limits={**LIMITS, "result": args.result_chars, "errors": args.error_streak, "turn_in_user": args.turn_marker == "user"},
        system_prompt=GUIDES[suite(task["split"])].read_text(),
        instructions=SESSION_GUIDE if "session" in task else "",
        recovery=lambda *_: ("(output limit reached)", "length"),
    )
    log["chat"] = chat
    row = {
        **about(task),
        "late": round(max(0.0, -wait), 3) if args.rate else 0,
    }
    try:
        result = agent.ask(question)
        row.update(answer=result["answer"], stop=result.get("recovery", "done"))
        row["js"] = len(result["trace"])
        row["js_errors"] = sum("error" in t for t in result["trace"])
    except client.CallError as exc:
        row.update(error=str(exc), stop="error")
    except RuntimeError as exc:  # an unusable model reply is a wrong answer, not a fault
        row.update(stop="invalid", detail=str(exc))
    if args.speech and "error" not in row:
        spoken["tts"] = speech.speak(args.speech, origin)
    row.update(spoken)
    row.update(
        calls=log["count"] - before,
        started=round(started - origin, 6),
        seconds=round(time.monotonic() - started, 6),
    )
    # Tasks with a server error are graded too, but the run is then not valid.
    row.update(world.request("evaluate"))
    return row


def agent_process(args, queue, lock, origin, user=0):
    sys.path.insert(0, str(ENGINE))
    os.environ["JOI_LANG"] = "en"
    from .world import World

    folder = Path(args.out)

    def emit(kind, row):
        with lock, (folder / f"{kind}.jsonl").open("a") as f:
            f.write(json.dumps({**row, "user": user}, ensure_ascii=False) + "\n")

    world = World(args.suite)
    try:
        while (unit := queue.get()) is not None:
            for row in solve(world, unit, args, origin, emit):
                emit("tasks", row)
    finally:
        world.stop()


def score(rows):
    def share(part):
        return {"pass": sum(r["success"] for r in part), "total": len(part)}

    return {
        "all": share(rows),
        **{f"level {n}": share(p) for n in (1, 2, 3) if (p := [r for r in rows if r["level"] == n])},
        **{k: share(p) for k in tasks.TYPES if (p := [r for r in rows if r.get("type") == k])},
        "errors": sum("error" in r for r in rows),
    }


def parser():
    p = argparse.ArgumentParser(prog="python -m bench.live", description=__doc__)
    tasks.add_options(p)
    p.add_argument("--url", default="http://127.0.0.1:8000/v1", help="the key of the server, if any, goes into the variable OPENAI_API_KEY")
    p.add_argument("--model", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--isolated", action="store_true", help="with --split session: a new conversation for every request")
    p.add_argument("--agents", type=int, default=1, help="users at the same time. Each sends the next task as soon as the last one is done")
    p.add_argument("--rate", type=float, default=0, help="Poisson task arrivals per second")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--steps", type=int, default=50, help="JS calls per task")
    p.add_argument("--error-streak", type=int, default=10, help="JS errors in a row that end a task")
    p.add_argument("--turn-marker", choices=("system", "user"), default="user",
                   help="where the turn number stands: in the user message, or in the system prompt, which voids the prefix cache at every new turn")
    p.add_argument("--max-tokens", type=int, default=8192)
    p.add_argument("--result-chars", type=int, default=10000, help="longest JS result")
    p.add_argument("--thinking", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument("--timeout", type=float, default=600)
    p.add_argument("--server", default="", help="server settings, compared across runs")
    p.set_defaults(speech=None)  # bench.qps --speech starts the speech work and fills this in
    return p


def main(argv=None):
    return run(parser().parse_args(argv))


def run(args):
    chosen = tasks.select(args)
    units = tasks.units(chosen, args.isolated)
    args.suite = suite(chosen[0]["split"])
    if not ((IOT / "catalog" if args.suite == "iot" else CATALOG) / "api.json").exists():
        raise SystemExit("Run python -m bench.catalog first")
    served = client.check(args.url, args.model)
    folder = Path(args.out).resolve()
    if folder.exists():
        raise SystemExit(f"{folder} exists already. Choose another --out")
    folder.mkdir(parents=True)
    args.out = str(folder)
    random.Random(args.seed).shuffle(units)
    config = {
        **vars(args),
        "selection": tasks.selection(args),
        "count": len(chosen),
        "conversations": len(units),
        "models": served,
    }
    # CLOCK_MONOTONIC is shared by processes on Linux. Leave time to start the worlds.
    origin = time.monotonic() + (5 if args.rate else 0)
    config["origin"] = origin
    (folder / "config.json").write_text(json.dumps(config, indent=1))
    ctx = multiprocessing.get_context("spawn")
    queue, lock = ctx.Queue(), ctx.Lock()
    for unit, due in zip(units, arrivals(len(units), args.rate, args.seed), strict=True):
        queue.put([{**task, "due": due} for task in unit])
    count = min(args.agents, len(units))
    for _ in range(count):
        queue.put(None)
    workers = [ctx.Process(target=agent_process, args=(args, queue, lock, origin, n)) for n in range(count)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    path = folder / "tasks.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    missing = {t["id"] for t in chosen} - {r["id"] for r in rows}
    if missing:
        raise SystemExit(f"Agent processes died, no result for {sorted(missing)}")
    result = {"selection": config["selection"], **score(rows)}
    (folder / "score.json").write_text(json.dumps(result, indent=1))
    print(json.dumps(result))
    return result


if __name__ == "__main__":
    main()
