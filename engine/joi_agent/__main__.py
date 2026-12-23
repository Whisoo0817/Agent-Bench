import argparse
import json

from spaces import PLUGINS

from .session import build

parser = argparse.ArgumentParser()
parser.add_argument("--space", choices=sorted(PLUGINS), default="building")
parser.add_argument("--trace", action="store_true")
parser.add_argument("questions", nargs="*")
args = parser.parse_args()
try:
    agent = build(args.space)
except ValueError as exc:
    parser.error(str(exc))


def show(question):
    result = agent.ask(question)
    if args.trace:
        for step in result["trace"]:
            print(
                "js>",
                step["code"],
                "\n",
                json.dumps(
                    {k: v for k, v in step.items() if k not in ("code", "calls")},
                    ensure_ascii=False,
                ),
            )
    print(result["answer"])


if args.questions:
    for text in args.questions:
        show(text)
else:
    while True:
        try:
            text = input(f"{args.space} > ").strip()
            if not text:
                break
            show(text)
        except (EOFError, KeyboardInterrupt):
            break
