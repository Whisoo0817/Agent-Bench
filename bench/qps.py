"""Throughput with N users. Each user sends a request, waits until it is done and sends the next.

One run per number of users, on the same requests. Accuracy is graded in the same run.
The load is set by --users, by the batch size of the server and by --background, another
program that uses the GPU. --speech adds the GPU work of
speech recognition before and speech output after each request.
Rates and shares of time count only while all users are busy, latencies all that began in that time,
accuracy every request."""

import copy
import itertools
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import client, compare, live, speech, summary, tasks
from .docker import IMAGE, docker
from .replay import quantile
from .report import rows

NAME = "agent-bench-load"


class Background:
    """bench/gpu_load.py in a container. Start it while the server is idle, it measures itself first."""

    def __init__(self, share, memory, gpu):
        self.share, self.memory, self.gpu = share, memory, gpu

    def __enter__(self):
        if not self.share and not self.memory:
            return self
        script = Path(__file__).with_name("gpu_load.py")
        got = docker(
            f"run -d --name {NAME} --gpus '\"device={self.gpu}\"' --network none -v {script}:/load.py:ro "
            f"--entrypoint python3 {IMAGE} /load.py --share {self.share / 100} --memory {self.memory}"
        )
        if got.returncode:
            raise SystemExit(f"The background load did not start: {got.stderr[-500:]}")
        for _ in range(60):
            if '"ready"' in docker(f"logs {NAME}").stdout:
                return self
            time.sleep(1)
        self.__exit__()
        raise SystemExit("The background load did not get ready")

    def report(self):
        """The share of the planned background work that was done, every 5 seconds."""
        lines = docker(f"logs {NAME}").stdout.splitlines() if self.share else []
        return [json.loads(x) for x in lines if '"done"' in x]

    def __exit__(self, *_):
        if self.share or self.memory:
            docker(f"rm -f {NAME}")


class Watch:
    """GPU use, memory and power, twice a second."""

    def __init__(self, gpu):
        self.gpu, self.seen = gpu, []

    def __enter__(self):
        if self.gpu:
            self.process = subprocess.Popen(
                ["nvidia-smi", "-i", self.gpu, "--query-gpu=utilization.gpu,memory.used,power.draw", "--format=csv,noheader,nounits", "-lms", "500"],
                stdout=subprocess.PIPE, text=True,
            )
            threading.Thread(target=self.read, daemon=True).start()
        return self

    def read(self):
        for line in self.process.stdout:
            self.seen.append((time.monotonic(), *map(float, line.split(","))))

    def __exit__(self, *_):
        if self.gpu:
            self.process.terminate()


def measure(tasks, calls, gpu=(), origin=0.0):
    """Numbers of one run. A request or call at the edge of the window counts for the part inside."""
    broken = [t for t in tasks if "started" not in t]
    if broken:
        raise SystemExit(f"{len(broken)} requests failed in the benchmark itself, first {broken[0]['id']}: {broken[0]['error']}")
    start = min(t["started"] for t in tasks)
    ends = {}
    for t in tasks:
        ends[t["user"]] = max(ends.get(t["user"], 0), t["started"] + t["seconds"])
    stop = min(ends.values())  # from here on a user has nothing left to do
    span = stop - start
    good = [c for c in calls if "error" not in c]

    def inside(begin, seconds):
        return max(0.0, min(begin + seconds, stop) - max(begin, start)) / seconds if seconds else 0.0

    part = [inside(c["sent"], c["seconds"]) for c in good]
    use = [c["usage"] for c in good]
    cached = [(u.get("prompt_tokens_details") or {}).get("cached_tokens") for u in use]
    prompt = sum(u["prompt_tokens"] for u in use)
    seen = [g[1:] for g in gpu if start <= g[0] - origin <= stop]
    mean = lambda values: round(sum(values) / len(values), 1) if values else None
    within = lambda begin, seconds: seconds * inside(begin, seconds)
    whole = sum(within(t["started"], t["seconds"]) for t in tasks)
    spent = {
        "stt": sum(within(t["stt"]["sent"], t["stt"]["seconds"]) for t in tasks if "stt" in t),
        "queue_prefill": sum(within(c["sent"], c["ttft"]) for c in good),
        "decode": sum(within(c["sent"] + c["ttft"], c["seconds"] - c["ttft"]) for c in good),
        "tts": sum(within(t["tts"]["sent"], t["tts"]["seconds"]) for t in tasks if "tts" in t),
    }
    spent["tools"] = whole - sum(spent.values())
    asked, sent = [t for t in tasks if t["started"] < stop], [c for c in good if c["sent"] < stop]
    voice = {f"{k}_s_p{q}": round(quantile([t[k]["seconds"] for t in asked if k in t], q / 100), 3)
             for k in ("stt", "tts") if any(k in t for t in asked) for q in (50, 95)}
    return {
        "users": len(ends),
        "requests": len(tasks),
        "passed": sum(t["success"] for t in tasks),
        "errors": len(calls) - len(good) + sum("error" in t for t in tasks),
        "window_s": round(span, 1),
        "requests_per_s": round(sum(inside(t["started"], t["seconds"]) for t in tasks) / span, 4),
        "passed_per_s": round(sum(inside(t["started"], t["seconds"]) for t in tasks if t["success"]) / span, 4),
        "calls_per_s": round(sum(part) / span, 3),
        "output_tokens_per_s": round(sum(p * u["completion_tokens"] for p, u in zip(part, use, strict=True)) / span, 1),
        "calls_in_flight": round(sum(p * c["seconds"] for p, c in zip(part, good, strict=True)) / span, 2),
        "output_tokens_per_request": round(sum(u["completion_tokens"] for u in use) / len(tasks)),
        "cached_share": None if set(cached) == {None} else round(sum(filter(None, cached)) / prompt, 3),
        **{f"request_s_p{q}": round(quantile([t["seconds"] for t in asked], q / 100), 2) for q in (50, 95)},
        **{f"ttft_p{q}": round(quantile([c["ttft"] for c in sent], q / 100), 3) for q in (50, 95)},
        **{f"tpot_ms_p{q}": round(1000 * quantile([c["tpot"] for c in sent if c["usage"]["completion_tokens"] > 1], q / 100), 2) for q in (50, 95)},
        **voice,
        "time_share": {k: round(v / whole, 3) for k, v in spent.items()},
        "gpu_percent": mean([s[0] for s in seen]),
        "gpu_memory_mib": max((s[1] for s in seen), default=None),
        "gpu_watt": mean([s[2] for s in seen]),
    }


def setup(args):
    """Everything besides the server text and the load that must be equal in runs that are averaged."""
    return json.dumps({"model": args.model, "tasks": tasks.selection(args), **{k: getattr(args, k) for k in compare.AGENT if k != "split"}}, sort_keys=True)


def parser():
    p = live.parser()
    p.prog, p.description = "python -m bench.qps", __doc__
    p.add_argument("--users", type=int, nargs="+", default=[1, 2, 4])
    p.add_argument("--repeat", type=int, default=1, help="runs of every number of users. summary.json has means and 95%% intervals")
    p.add_argument("--before", metavar="COMMAND", help="shell command before every run, to restart the server or empty its cache. The run starts when the server answers, after at most 15 minutes")
    p.add_argument("--background", type=float, default=0, help="percent of the time another program keeps the GPU busy")
    p.add_argument("--background-memory", type=int, default=0, help="MiB of GPU memory it holds")
    p.add_argument("--speech", type=float, nargs="?", const=1.0, default=0, metavar="SIZE",
                   help="add speech recognition and speech output, each a model of SIZE billion BF16 weights (1.0)")
    p.add_argument("--gpu", default="", help="index or UUID, to watch it and for --background and --speech")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    if (args.background or args.background_memory or args.speech) and not args.gpu:
        raise SystemExit("--background and --speech need --gpu")
    if not args.server:
        raise SystemExit("Name the setup of your server with --server, e.g. --server 'vllm, batch 4'")
    if args.repeat * len(args.users) > 1 and not args.before:
        print("Note: later runs may find the prompts of earlier ones in the prefix cache. --before can restart the server or empty it", file=sys.stderr)
    if args.rate or args.agents != 1:
        raise SystemExit("Use --users. For arrivals at a fixed rate use bench.live or bench.replay")
    count = len(tasks.units(tasks.select(args), args.isolated))
    if count < max(args.users):
        raise SystemExit(f"{max(args.users)} users need at least as many conversations, but only {count} are chosen")
    if not args.before:
        client.check(args.url, args.model)
    folder = Path(args.out)
    if folder.exists():
        raise SystemExit(f"{folder} exists already. Choose another --out")
    folder.mkdir(parents=True)
    table = []
    # All numbers of users once, then all again, so a slow drift of the machine hits them alike.
    for repeat, users in itertools.product(range(1, args.repeat + 1), args.users):
        if args.before:
            subprocess.run(args.before, shell=True, check=True)
            client.check(args.url, args.model, wait=900)
        name = f"u{users}-r{repeat}"
        one = copy.copy(args)
        one.agents, one.out = users, str(folder / name)
        with (
            speech.Models(args.speech, args.gpu) as voices,
            Background(args.background, args.background_memory, args.gpu) as load,
            Watch(args.gpu) as watch,
        ):
            one.speech = voices.addresses
            live.run(one)
            done = load.report()
        origin = json.loads((folder / name / "config.json").read_text())["origin"]
        row = {"run": name, "server": args.server, "background": args.background, "background_memory": args.background_memory,
               "speech": args.speech, "setup": setup(args), **measure(rows(one.out, "tasks"), rows(one.out, "calls"), watch.seen, origin)}
        if row["users"] != users:
            raise SystemExit(f"Only {row['users']} of {users} users got a request. Choose more requests")
        if done:
            row["background_done"] = round(sum(d["done"] for d in done) / len(done), 3)
        table.append(row)
        (folder / "qps.json").write_text(json.dumps(table, indent=1))
        print(json.dumps(row), flush=True)
    summary.main([str(folder), "--out", str(folder / "summary.json")])
    return table


if __name__ == "__main__":
    main()
