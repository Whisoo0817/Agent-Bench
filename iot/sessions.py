"""Sessions: eight requests in one building, one after another.

Every request is graded on its own. If one goes wrong, the building is set to the correct
state before the next one, so a mistake costs one point and not more. The same request can
also run alone, in a new conversation, from the same state. The difference between both
is the effect of the longer context. Some requests need words that the user said in an earlier
request. When such a request runs alone, it starts with these words.

`python -m iot.sessions` chooses the sessions again and writes sessions.json.
"""

import json
import random
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from itertools import repeat
from pathlib import Path

from . import hard  # noqa: F401 - registers its scenarios
from .data import Building
from .facility import fill
from .facility_tasks import TELL, with_facts
from .scenarios import NOW, SCENARIOS, Unclear

FILE = Path(__file__).with_name("sessions.json")
COUNT, LENGTH = 12, 8  # longer sessions can pass the 131072 tokens of the server
RECALLS, EASY = 2, 1  # requests that need earlier words, and requests of level 1 or 2
LAST = ["room_swap", "move_out"]
GUIDE = """
The user may give several tasks one after another. Each task needs its own supervisor__complete_task call. The building can change between two tasks, so look up the current state again."""


def apply(db, changes):
    """Make the correct changes."""
    for op, table, *rest in changes:
        if op == "update":
            db.tables[table][rest[0]].update(rest[1])
        elif op == "delete":
            del db.tables[table][rest[0]]
        elif table == "schedules":
            db.add(table, name=f"{db.tables['devices'][rest[0]['device_id']]['name']} Off", **rest[0])
        else:
            db.add(table, **fill(db, table, rest[0]))


def truth(db, name, values):
    return {"answer": None, "changes": [], **SCENARIOS[name].expected(db, values)}


def building(seed, setups):
    """All data exists before the first request, so nothing measured changes later."""
    number = int(seed.split("/")[0][1:]) - 1
    db = Building(f"session {seed}", NOW[number % len(NOW)])
    db.finished = None
    return db, {name: SCENARIOS[name].setup(db, v) for name, v in setups}


@cache
def plans():
    return json.loads(FILE.read_text())


def task_ids():
    return [f"{s}_{i + 1:02d}" for s, plan in plans().items() for i in range(len(plan["requests"]))]


def scenario_of(task):
    session, number = task.split("_")
    return plans()[session]["requests"][int(number) - 1]


def prepare(task):
    """The building just before this request, when all earlier ones were done correctly."""
    db, values = before(task)
    return db.copy(), values


@cache
def before(task):
    session, number = task.split("_")
    plan = plans()[session]
    db, values = building(plan["seed"], plan["setups"])
    for name in plan["requests"][: int(number) - 1]:
        apply(db, truth(db, name, values[name])["changes"])
    return db, values


def compose(number, attempt, used):
    seed = f"m{number}/{attempt}"
    rng = random.Random(seed)
    # These kinds are about wishes for rooms in messages, so only one of them fits in a building.
    wishes = ["comfort_requests", "room_wishes", "mixed_wishes"]
    names = [n for n in SCENARIOS if n not in wishes or n == wishes[number % 3]]
    setups = [(n, rng.randrange(3)) for n in names]
    recalls = {n for n in names if hasattr(SCENARIOS[n], "facts")}

    def play(order):
        """The values of each request, if all of them are clear one after another."""
        db, values = building(seed, setups)
        for name in order:
            apply(db, truth(db, name, values[name])["changes"])

    try:
        db, values = building(seed, setups)
    except Unclear:
        return None
    chosen = []

    def take(name):
        """Use this kind if it is clear in the building as it is now."""
        try:
            right = truth(db, name, values[name])
        except Unclear:
            return False
        apply(db, right["changes"])
        chosen.append(name)
        return True

    for group, count in ((recalls, RECALLS), ({n for n in names if SCENARIOS[n].level < 3}, EASY), (set(names) - recalls, LENGTH)):
        # These two end with a person who has no clear room, so they can only come last.
        left = [n for n in names if n in group and n not in LAST]
        left.sort(key=lambda n: (used[n], rng.random()))
        if count == LENGTH:
            left = [n for n in left if SCENARIOS[n].level == 3]
            count = LENGTH - 1 - len(chosen)
        for name in left:
            count -= count > 0 and take(name)
        if count:
            return None
    if not take(LAST[number % 2]):
        return None
    for _ in range(12):
        rng.shuffle(first := chosen[:-1])
        order = first + chosen[-1:]
        if min(order.index(n) for n in recalls & set(order)) < 4:
            continue
        try:
            play(order)
        except Unclear:
            continue
        facts = []
        for name in recalls & set(order):
            one, two = sorted(rng.sample(range(order.index(name) - 2), 2))
            facts += [[one, name, 0], [two, name, 1]]
        return {"seed": seed, "setups": setups, "requests": order, "facts": sorted(facts)}
    return None


def main(file=FILE):
    used, out = dict.fromkeys(SCENARIOS, 0), {}
    for number in range(1, COUNT + 1):
        with ProcessPoolExecutor(8) as pool:
            tries = pool.map(compose, repeat(number), range(160), repeat(used))
            found = [p for p in tries if p]
        # Prefer the kinds that were used least so far.
        plan = min(found, key=lambda p: sum(4 ** used[n] for n in p["requests"]))
        out[f"m{number}"] = plan
        for name in plan["requests"]:
            used[name] += 1
        print(f"m{number}", plan["seed"], plan["requests"])
    file.write_text(json.dumps(out, indent=1))
    print(used)


class SessionState:
    """Used by the host in iot/world.py."""

    def __init__(self, task):
        self.db, self.values = prepare(task)
        self.enter(task, alone=True)

    def enter(self, task, alone=False):
        self.task, self.name = task, scenario_of(task)
        self.db.finished = None
        self.start = self.db.copy()
        self.truth = truth(self.db, self.name, self.values[self.name])
        kind, values = SCENARIOS[self.name], self.values[self.name]
        self.text = kind.text.format(**values)
        if alone:  # nothing was said before
            self.text = with_facts(kind, values, self.text)
        session, number = task.split("_")
        for position, name, i in plans()[session].get("facts", []):
            if position == int(number) - 1:
                self.text += TELL.format(SCENARIOS[name].facts[i].format(**self.values[name]))

    def repair(self):
        """After a wrong result, continue from the correct state."""
        right = self.start.copy()
        apply(right, self.truth["changes"])
        self.db.tables = right.tables


if __name__ == "__main__":
    main()
