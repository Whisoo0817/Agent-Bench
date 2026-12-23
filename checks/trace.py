"""Print one recorded run: python checks/trace.py RUN TASK. Use on train/dev only."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import replay, tasks

if __name__ == "__main__":
    folder, task = sys.argv[1:3]
    if tasks.load()[task]["split"].startswith("test"):
        sys.exit("AppWorld forbids reading single test runs")
    width = int(sys.argv[3]) if len(sys.argv) > 3 else 500
    calls = [c for unit in replay.load(folder).values() for c in unit if c["task"] == task]
    print([m["content"] for m in calls[0]["prompt"] if m["role"] == "user"][-1])
    for c in calls:
        for m in c["messages"]["add"]:
            if m["role"] == "tool":
                print("   =>", m["content"][:width])
        r = c["reply"]
        print(f"[{c['index']}] ({c['usage']['prompt_tokens']} in)", (r.get("reasoning_content") or "")[:width], r["content"])
        for t in r.get("tool_calls", []):
            print("   js:", json.loads(t["function"]["arguments"]).get("code", "")[: 2 * width])
