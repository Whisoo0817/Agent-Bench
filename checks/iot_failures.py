"""Split failures of IoT runs: only an answer nobody asked for, or really wrong work."""

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import tasks

rows = tasks.load()
table, real = defaultdict(list), []
for folder in sys.argv[1:]:
    total = strict = work = 0
    for line in (Path(folder) / "tasks.jsonl").read_text().splitlines():
        r = json.loads(line)
        problems = r.get("problems") or ([] if r["success"] else [r.get("error", "no result")])
        rest = [p for p in problems if not (rows[r["id"]]["kind"] == "action" and p.startswith("answer "))]
        total, strict, work = total + 1, strict + r["success"], work + (not rest)
        table[r["id"]].append("O" if r["success"] else "a" if not rest else "X")
        if rest:
            real.append((Path(folder).name, r["id"], r.get("stop"), r.get("calls"), [p[:260] for p in rest[:3]]))
    print(f"{Path(folder).name}: strict {strict}/{total}, end state only {work}/{total}")
print("O pass, a only an unneeded answer, X wrong work")
for t in rows:
    if t in table:
        print(f"  L{rows[t]['level']} {rows[t]['kind']:8} {t:20} {''.join(table[t])}")
for x in real:
    print(*x)
