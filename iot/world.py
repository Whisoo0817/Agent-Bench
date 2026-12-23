"""One IoT task: open it, call functions, grade the end state."""

import copy
from collections import Counter
from datetime import UTC
from functools import cache

from . import services
from .data import BUILDING, OWNER, Building
from .scenarios import NOW, SCENARIOS, Unclear
from . import facility_tasks, hard, home_tasks, sessions  # noqa: F401 - these register scenarios


def task_ids():
    return [f"{name}_{i + 1}" for name in SCENARIOS for i in range(SCENARIOS[name].variants)]


def prepare(task):
    """Building before the task, values in the request, and what is correct."""
    db, values, truth = generate(task)
    return db.copy(), values, truth


@cache
def generate(task):
    name, number = task.rsplit("_", 1)
    kind, v = SCENARIOS[name], int(number) - 1
    for attempt in range(200):
        db = Building(f"{task}/{attempt}", NOW[v])
        values = kind.setup(db, v)
        db.finished = None
        try:
            truth = kind.expected(db, values)
        except Unclear:
            continue
        return db, values, {"answer": None, "changes": [], **truth}
    raise RuntimeError(f"No clear building for {task}")


@cache
def instruction(task):
    _, values, _ = prepare(task)
    kind = SCENARIOS[task.rsplit("_", 1)[0]]
    return facility_tasks.with_facts(kind, values, kind.text.format(**values))


def solution(task):
    """JS that solves the task with the public functions."""
    import json

    from .scenarios import HELPER

    _, values, _ = prepare(task)
    kind = SCENARIOS[task.rsplit("_", 1)[0]]
    return f"const P = {json.dumps(values)};\n{HELPER}{kind.js.strip()}"


def plain(answer):
    """Case, spaces around, $ and thousands separators do not matter. Numbers compare as numbers."""
    if answer is None:
        return None
    text = str(answer).strip().rstrip(".").lower()
    try:
        return round(float(text.strip("$ ").replace(",", "")), 6)
    except ValueError:
        return text


def grade(start, end, truth):
    """Reasons to fail. An empty list is a pass."""
    problems = []
    if not end.finished or end.finished["status"] != "success":
        problems.append("task was not completed")
    given = end.finished["answer"] if end.finished else None
    if plain(given) != plain(truth["answer"]):
        problems.append(f"answer {given!r} is not {truth['answer']!r}")
    want, created = copy.deepcopy(start.tables), {}
    for op, table, *rest in truth["changes"]:
        if op == "update":
            want[table][rest[0]].update(rest[1])
        elif op == "delete":
            del want[table][rest[0]]
        else:
            created.setdefault(table, []).append(rest[0])
    for table, rows in end.tables.items():
        for key in start.tables[table].keys() | want[table].keys():
            if rows.get(key) != want[table].get(key):
                problems.append(f"{table} {key} is {rows.get(key)}, expected {want[table].get(key)}")
        new = [r for k, r in rows.items() if k not in start.tables[table]]
        expected = created.get(table, [])
        fields = list(expected[0]) if expected else []
        if Counter(repr([r[f] for f in fields]) for r in new) != Counter(repr([e[f] for f in fields]) for e in expected):
            problems.append(f"created {table} {new}, expected {expected}")
    return problems


class Host:
    """Same interface as the AppWorld host in bench/world.py."""

    session = None

    def open(self, task, name="", reveal=False, follow=False):
        """follow: the next request of the running session, in the building as it is now."""
        self.log = []
        if task in sessions.task_ids():
            if follow:
                self.session.enter(task)
            else:
                self.session = sessions.SessionState(task)
            self.db, self.start, self.truth, text = (getattr(self.session, k) for k in ("db", "start", "truth", "text"))
        else:
            self.session = None
            self.db, _, self.truth = prepare(task)
            self.start, text = self.db.copy(), instruction(task)
        now = self.db.now
        return {
            "instruction": text,
            "supervisor": OWNER,
            "intro": f"I am {OWNER['first_name']} {OWNER['last_name']}, the manager of {BUILDING}.",
            "now": now.isoformat(),
            "now_ms": int(now.replace(tzinfo=UTC).timestamp() * 1000),
        }

    def call(self, app, api, args):
        name = f"{app}__{api}"
        try:
            data = services.call(self.db, name, args)
        except services.Refused as exc:
            self.log.append((name, args, False))
            return {"ok": False, "error": str(exc)}
        self.log.append((name, args, True))
        return {"ok": True, "data": copy.deepcopy(data)}

    def evaluate(self):
        problems = grade(self.start, self.db, self.truth)
        completed = bool(self.db.finished)
        if problems and self.session:
            self.session.repair()
        return {
            "success": not problems,
            "problems": [p[:400] for p in problems[:5]],
            "completed": completed,
            "api_calls": len(self.log),
        }

    def calls(self):
        """What was called, for the self-checks."""
        return {"calls": self.log}

    def close(self):
        pass
