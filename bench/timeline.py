"""Draw what every user's request is doing over time, one panel per run.

    python -m bench.timeline runs/a/u4-r1 "4 users" runs/b/u8-r1 "8 users" --out docs/timeline.svg

Needs matplotlib. Without --log, waiting in the server's queue counts as prefill, because a client
cannot tell them apart. --log takes request logs of Ninfer, which has the waiting time of every call."""

import argparse
import json
from pathlib import Path

from .report import rows

INK, RULE = "#222222", "#bdbdbd"
# checked for colour blindness in this order
COLORS = {"STT": "#7a5195", "Prefill": "#e08a1e", "Decode": "#2f6fa7", "TTS": "#3a9a6b"}
QUEUE, TOOL = "Waiting for a slot", "Tool call"


def waits(paths):
    """{response id: seconds in the queue}"""
    out = {}
    for path in paths:
        for line in Path(path).read_text().splitlines():
            if '"request_done"' in line:
                e = json.loads(line)
                out[e["request"].get("response_id")] = e["engine_timing"]["queue_wait_seconds"]
    return out


def spans(folder, queue):
    """[(user, kind, begin, seconds)]"""
    out = []
    for t in rows(folder, "tasks"):
        out.append((t["user"], TOOL, t["started"], t["seconds"]))  # the rest is drawn over it
        out += [(t["user"], k.upper(), t[k]["sent"], t[k]["seconds"]) for k in ("stt", "tts") if k in t]
    for c in rows(folder, "calls"):
        if "error" in c:
            continue
        if queue and c.get("id") not in queue:
            raise SystemExit(f"{folder}: call {c.get('id')} is not in the server log")
        wait = min(queue.get(c.get("id"), 0), c["ttft"])
        out.append((c["user"], QUEUE, c["sent"], wait))
        out.append((c["user"], "Prefill", c["sent"] + wait, c["ttft"] - wait))
        out.append((c["user"], "Decode", c["sent"] + c["ttft"], c["seconds"] - c["ttft"]))
    return out


def draw(panels, begin, seconds, path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    plt.rcParams.update({
        "font.family": "serif", "font.serif": ["Nimbus Roman", "Times New Roman", "Liberation Serif", "DejaVu Serif"],
        "font.size": 9, "axes.linewidth": 0.6, "axes.edgecolor": INK, "text.color": INK, "axes.labelcolor": INK,
        "xtick.color": INK, "ytick.color": INK, "xtick.major.width": 0.6, "hatch.linewidth": 0.5, "svg.fonttype": "path",
        "svg.hashsalt": "timeline",
    })
    users = [1 + max(s[0] for s in p) for _, p in panels]
    height = 0.17 * sum(users) + 0.36 * len(panels) + 0.55
    fig, axes = plt.subplots(len(panels), 1, figsize=(7.0, height), sharex=True, squeeze=False, height_ratios=users)
    look = {
        TOOL: {"facecolor": "#e4e4e4"},
        QUEUE: {"facecolor": "#f6dedb", "edgecolor": "#b5524a", "hatch": "//////", "linewidth": 0},
        **{k: {"facecolor": v} for k, v in COLORS.items()},
    }
    for n, (ax, (title, part), count) in enumerate(zip(axes[:, 0], panels, users, strict=True)):
        for kind, style in look.items():
            for user in range(count):
                bars = [(b, s) for u, k, b, s in part if (u, k) == (user, kind) and s > 0 and b < begin + seconds and b + s > begin]
                ax.broken_barh(bars, (user - 0.36, 0.72), linewidth=style.get("linewidth", 0), **{k: v for k, v in style.items() if k != "linewidth"})
        for user, kind, b, s in part:  # where one request ends and the next begins
            if kind == TOOL and begin < b + s < begin + seconds:
                ax.plot([b + s] * 2, [user - 0.46, user + 0.46], color=INK, linewidth=0.9, solid_capstyle="butt")
        ax.set(xlim=(begin, begin + seconds), ylim=(count - 0.4, -0.6), yticks=range(count), yticklabels=[f"U{u + 1}" for u in range(count)])
        ax.tick_params(axis="y", length=0, labelsize=7.5)
        ax.tick_params(axis="x", length=2.5, labelsize=8, labelbottom=n == len(panels) - 1)
        ax.set_title(f"({chr(97 + n)}) {title}", loc="left", fontsize=9, pad=3)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    axes[-1, 0].set_xlabel("Time (s)", labelpad=2)
    order = ["STT", QUEUE, "Prefill", "Decode", TOOL, "TTS"]
    seen = {k for _, p in panels for _, k, _, s in p if s > 0}
    names = [k for k in order if k in seen]
    fig.legend(
        [Patch(**look[k]) for k in names], names, loc="upper center", ncols=len(names), frameon=False,
        fontsize=8.5, handlelength=1.5, handleheight=0.8, columnspacing=1.5, handletextpad=0.5, borderaxespad=0.1,
    )
    fig.tight_layout(pad=0.3, h_pad=0.6, rect=(0, 0, 1, 1 - 0.22 / height))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=300, facecolor="white", metadata={"Date": None} if str(path).endswith(".svg") else None)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m bench.timeline", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("panels", nargs="+", metavar="RUN TITLE", help="folder with calls.jsonl, then the title of its panel")
    p.add_argument("--log", nargs="*", default=[], help="request logs of the server")
    p.add_argument("--begin", type=float, help="first second to show (20, or 0 for short runs)")
    p.add_argument("--seconds", type=float, help="length of the picture (40, or the shortest run)")
    p.add_argument("--out", default="timeline.svg", help=".svg, .pdf or .png")
    args = p.parse_args(argv)
    if len(args.panels) % 2:
        p.error("give a title after every run")
    queue = waits(args.log)
    panels = [(title, spans(run, queue)) for run, title in zip(args.panels[::2], args.panels[1::2], strict=True)]
    end = min(max(b + s for *_, b, s in part) for _, part in panels)
    begin = args.begin if args.begin is not None else 20 if end > 60 else 0
    if begin >= end:
        p.error(f"the shortest run ends after {end:.0f} s")
    draw(panels, begin, args.seconds or min(40, end - begin), args.out)


if __name__ == "__main__":
    main()
