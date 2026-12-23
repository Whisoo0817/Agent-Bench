"""Keep a GPU busy for a share of the time, like another program next to the LLM server.

Runs inside a container with PyTorch, bench.qps starts it. Every period it gives the GPU work
that takes share x period on the free GPU. Next to a busy server the same work takes longer."""

import argparse
import json
import time

import torch

p = argparse.ArgumentParser()
p.add_argument("--share", type=float, required=True, help="0 to 1")
p.add_argument("--memory", type=int, default=0, help="MiB to hold")
p.add_argument("--period", type=float, default=0.1)
args = p.parse_args()

held = torch.ones(args.memory << 20, dtype=torch.uint8, device="cuda") if args.memory else None
a = torch.rand(2048, 2048, device="cuda")


def work(n):
    start = time.monotonic()
    for _ in range(n):
        torch.mm(a, a)
    torch.cuda.synchronize()
    return time.monotonic() - start


work(200)
one = min(work(200) for _ in range(5)) / 200
count = max(1, round(args.share * args.period / one))
print(json.dumps({"ready": True, "share": args.share, "one_ms": one * 1000, "per_period": count}), flush=True)
due, bursts, busy, shown = time.monotonic(), 0, 0.0, time.monotonic()
while True:
    busy += work(count)
    bursts += 1
    now = time.monotonic()
    if now - shown >= 5:
        # done: share of the planned work. busy: share of the time in which work was waiting or running.
        print(json.dumps({"done": round(bursts * args.period / (now - shown), 3), "busy": round(busy / (now - shown), 3)}), flush=True)
        bursts, busy, shown = 0, 0.0, now
    due = max(due + args.period, now)
    time.sleep(due - now)
