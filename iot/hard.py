"""Harder kinds of requests: rules and exceptions in notes, requests in free words,
order of steps, and results that must be written exactly."""

from datetime import timedelta

from .data import EVERY_DAY, month_start
from .scenarios import FLOOR, last_month, need, on_floor, scenario, span, top, update

DATES = """
const now = new Date(), y = now.getFullYear(), m = now.getMonth();
const iso = d => new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())).toISOString().slice(0, 10);
const first = iso(new Date(y, m - 1, 1)), last = iso(new Date(y, m, 0));
"""


def full_name(p):
    return f"{p['first_name']} {p['last_name']}"


def sent(person, text):
    return ("create", "messages", {"direction": "sent", "person_id": person["id"], "text": text})


def cooler(db, room_id):
    (row,) = db.find("devices", room_id=room_id, device_type="air_conditioner")
    return row


def cost(db, device, days):
    return sum(db.usage[device["id"]][d] * [p["price_per_kwh"] for p in db.prices if p["start_date"] <= d][-1] for d in days)


def clear_round(value, digits):
    """The value is not close to a rounding border."""
    return abs(value * 10**digits % 1 - 0.5) > 0.03


@scenario(2, "climate devices messages people", "action")
class mixed_wishes:
    text = "{lead} For each of them, do what their latest message about it asks for. Leave the rooms of the others as they are."

    def setup(db, v):
        rng = db.rng
        people = db.find("people", role="resident")
        rng.shuffle(people)
        db.wishes = {}
        absolute = ["Can you put my AC at {} degrees?", "I would like {} degrees in my room, please.", "Hi Alex, please set the AC in my room to {}."]
        plans = ["set", "set", "up", "up", "down", "down", "set then up", "set then keep", "set then keep", "none", "none", "none"]
        for person, plan in zip(people, plans, strict=True):
            now = cooler(db, person["room_id"])["target_temperature"]
            step = rng.choice([2, 3])
            if plan.startswith("set"):
                wish = rng.choice([t for t in range(18, 28) if t != now])
                db.message(person, rng.choice(absolute).format(wish), rng.randint(6, 9))
                db.wishes[person["room_id"]] = wish
            if plan.endswith("up"):
                db.message(person, f"It is too cold in my room. Please make the AC {step} degrees warmer than it is set now.", rng.randint(3, 5))
                db.wishes[person["room_id"]] = now + step
            elif plan == "down":
                db.message(person, f"My room is too warm. Could you set the AC {step} degrees lower than it is now?", rng.randint(3, 5))
                db.wishes[person["room_id"]] = now - step
            elif plan.endswith("keep"):
                db.message(person, "Please forget what I said about the AC, I want to keep it as it is.", rng.randint(3, 5))
                del db.wishes[person["room_id"]]
            elif plan == "none":
                db.message(person, rng.choice(["The AC in the gym is really loud.", "Is it 30 degrees outside today? So hot!", "Thanks for cleaning my AC filter."]), rng.randint(3, 5))
            if rng.random() < 0.5:
                db.message(person, rng.choice(["See you at dinner!", "Is there any mail for me?", "Have a nice weekend."]), rng.randint(1, 2))
        return {"lead": [
            "Several residents texted me about the target temperature of the air conditioner in their own room.",
            "Some residents want a different target temperature for the air conditioner in their own room and texted me about it.",
            "I got text messages from some residents about the target temperature of the air conditioner in their own room.",
        ][v]}

    def expected(db, p):
        return {"changes": [update("devices", cooler(db, room), target_temperature=t) for room, t in db.wishes.items()]}

    js = """
for (const {person_id} of all(api.people__list_people, {role: "resident"})) {
  const wish = all(api.messages__list_messages, {person_id, direction: "received"})
    .find(m => /my AC at|degrees in my room|AC in my room to|than it is|forget what I said/.test(m.text))?.text;
  if (!wish || /forget/.test(wish)) continue;
  const {room_id} = api.people__show_person({person_id});
  const [{device_id}] = all(api.devices__list_devices, {room_id, device_type: "air_conditioner"});
  const n = Number(wish.match(/\\d+/)[0]), current = api.devices__show_device({device_id}).target_temperature;
  const target_temperature = /warmer/.test(wish) ? current + n : /lower/.test(wish) ? current - n : n;
  api.climate__set_target_temperature({device_id, target_temperature});
}
api.supervisor__complete_task({});"""


@scenario(2, "devices energy", "action")
class save_energy:
    text = "We used too much electricity yesterday. On the {floor_name} floor, turn off devices one after another, starting with the one that used the most energy yesterday, until all devices on that floor that are still on used less than {limit} kWh together yesterday. Never turn off a {keep_name}, but do count it."

    def setup(db, v):
        floor, limit, keep = [(1, 9, "washing_machine"), (2, 10, "heater"), (3, 12, "heater")][v]
        kept = on_floor(db, "devices", floor, device_type=keep)
        need(kept)
        for d in kept[:2]:
            d["is_on"] = True
        return {"floor": floor, "floor_name": FLOOR[floor], "limit": limit, "keep": keep, "keep_name": keep.replace("_", " ")}

    def expected(db, p):
        yesterday = (db.today - timedelta(days=1)).isoformat()
        on = [d for d in on_floor(db, "devices", p["floor"]) if d["is_on"]]
        use = {d["id"]: db.usage[d["id"]][yesterday] for d in on}
        total, changes = sum(use.values()), []
        ranked = sorted((d for d in on if d["device_type"] != p["keep"]), key=lambda d: -use[d["id"]])
        kept = [use[d["id"]] for d in on if d["device_type"] == p["keep"]]
        for d in ranked:
            need(abs(total - p["limit"]) > 0.1)
            if total < p["limit"]:
                break
            changes.append(update("devices", d, is_on=False))
            total -= use[d["id"]]
        n = len(changes)
        need(3 <= n < len(ranked) and total < p["limit"] and use[ranked[n - 1]["id"]] > use[ranked[n]["id"]])
        need(kept)
        # The kept devices matter for the order and for the sum.
        need(max(kept) > use[ranked[n - 1]["id"]] and total + use[ranked[n - 1]["id"]] - sum(kept) < p["limit"])
        return {"changes": changes}

    js = """
const now = new Date();
const day = new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate() - 1)).toISOString().slice(0, 10);
const on = [];
for (const {device_id, device_type} of all(api.devices__list_devices, {floor: P.floor})) {
  if (device_type === "blind" || !api.devices__show_device({device_id}).is_on) continue;
  const [{kwh}] = api.energy__list_daily_usage({device_id, start_date: day, end_date: day});
  on.push({device_id, device_type, kwh});
}
let total = on.reduce((s, d) => s + d.kwh, 0);
for (const d of on.filter(d => d.device_type !== P.keep).sort((a, b) => b.kwh - a.kwh)) {
  if (total < P.limit) break;
  api.devices__turn_off({device_id: d.device_id});
  total -= d.kwh;
}
api.supervisor__complete_task({});"""


@scenario(3, "blinds climate devices messages notes people schedules", "action")
class room_swap:
    text = '{a} and {b} are swapping rooms today. Do everything in my note "Room Swap Checklist" for them. The office updates the people list later, so it still shows their old rooms.'

    def setup(db, v):
        rng = db.rng
        a, b = rng.sample(db.find("people", role="resident"), 2)
        for person in (a, b):
            lights = db.find("devices", room_id=person["room_id"], device_type="light")
            db.schedule(lights[0], "turn_on", f"{rng.randint(6, 9):02d}:15", True, EVERY_DAY)
            db.schedule(lights[1], "turn_off", f"{rng.randint(21, 23):02d}:30", rng.random() < 0.5, EVERY_DAY)
        steps = [
            "Everyone keeps their air conditioner settings: the air conditioner in the new room gets the target temperature, mode and fan speed that the person had in the old room.",
            "Pause all schedules of the devices in both rooms.",
            f"{['Open', 'Close', 'Open'][v]} the blinds in both rooms completely.",
            "Turn off all lights in both rooms. Leave the other devices on or off as they are.",
            'Send each of the two people the message "Welcome to ROOM!", where ROOM is the name of their new room.',
        ]
        db.note("Room Swap Checklist", "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)), 30)
        return {"a": full_name(a), "b": full_name(b), "position": [100, 0, 100][v]}

    def expected(db, p):
        people = [next(x for x in db.find("people") if full_name(x) == p[k]) for k in "ab"]
        fields = ("target_temperature", "mode", "fan_speed")
        changes = []
        for old, new in (people, people[::-1]):
            room = new["room_id"]  # where `old` moves to
            mine, target = cooler(db, old["room_id"]), cooler(db, room)
            need(all(mine[f] != target[f] for f in fields))
            changes.append(update("devices", target, **{f: mine[f] for f in fields}))
            here = db.find("devices", room_id=room)
            changes += [update("devices", d, is_on=False) for d in here if d["device_type"] == "light"]
            changes += [update("devices", d, position=p["position"]) for d in here if d["device_type"] == "blind"]
            need(any(d["device_type"] == "light" and d["is_on"] for d in here) and all(d.get("position") != p["position"] for d in here))
            changes += [update("schedules", s, enabled=False) for d in here for s in db.find("schedules", device_id=d["id"])]
            changes.append(sent(old, f"Welcome to {db.tables['rooms'][room]['name']}!"))
        return {"changes": changes}

    js = """
const {note_id} = all(api.notes__list_notes, {query: "Room Swap Checklist"})[0];
const position = /Open the blinds/.test(api.notes__show_note({note_id}).content) ? 100 : 0;
const people = [P.a, P.b].map(name => api.people__show_person({person_id: all(api.people__list_people, {query: name})[0].person_id}));
const rooms = people.map(p => all(api.devices__list_devices, {room_id: p.room_id}).map(d => api.devices__show_device({device_id: d.device_id})));
const ac = rooms.map(r => r.find(d => d.device_type === "air_conditioner"));
for (const [i, j] of [[0, 1], [1, 0]]) {
  const device_id = ac[j].device_id;
  api.climate__set_target_temperature({device_id, target_temperature: ac[i].target_temperature});
  api.climate__set_mode({device_id, mode: ac[i].mode});
  api.climate__set_fan_speed({device_id, fan_speed: ac[i].fan_speed});
  for (const d of rooms[j]) {
    if (d.device_type === "light" && d.is_on) api.devices__turn_off({device_id: d.device_id});
    if (d.device_type === "blind") api.blinds__set_position({device_id: d.device_id, position});
    for (const s of all(api.schedules__list_schedules, {device_id: d.device_id})) {
      if (s.enabled) api.schedules__update_schedule({schedule_id: s.schedule_id, enabled: false});
    }
  }
  api.messages__send_message({email: people[i].email, text: `Welcome to ${ac[j].room_name}!`});
}
api.supervisor__complete_task({});"""


@scenario(3, "locks notes people", "action")
class door_rules:
    text = 'My note "{title}" says who may use each door. Delete every door access code that breaks these rules.'
    kinds = {
        "Everyone": lambda p: True,
        "Residents and staff": lambda p: p["role"] != "guest",
        "Staff only": lambda p: p["role"] == "staff",
        "Residents only": lambda p: p["role"] == "resident",
        "Residents and staff, but not the {job}": None,
    }

    def setup(db, v):
        rng = db.rng
        rules = list(door_rules.kinds)
        rng.shuffle(rules)
        db.rules, lines = {}, []
        for lock, rule in zip(db.tables["locks"].values(), rules, strict=True):
            job = rng.choice([p["job"] for p in db.find("people", role="staff")])
            lines.append(f"{lock['name']}: {rule.format(job=job)}")
            db.rules[lock["id"]] = door_rules.kinds[rule] or (lambda p, job=job: p["role"] != "guest" and p["job"] != job)
        # One person who may, and one who may not, against the general rule.
        codes = list(db.tables["access_codes"].values())
        broken = [c for c in codes if not db.rules[c["lock_id"]](db.tables["people"][c["person_id"]])]
        fine = [c for c in codes if c not in broken and db.tables["people"][c["person_id"]]["role"] != "guest"]
        db.allowed, db.banned = rng.choice(broken), rng.choice(fine)
        for code, words in ((db.allowed, "may use the {} as an exception."), (db.banned, "may no longer use the {}, whatever the rule above says.")):
            person, lock = db.tables["people"][code["person_id"]], db.tables["locks"][code["lock_id"]]
            lines.append(f"{full_name(person)} {words.format(lock['name'])}")
        title = ["Door Rules", "Who May Enter", "Access Rules"][v]
        db.note(title, "\n".join(lines), 9)
        return {"title": title}

    def expected(db, p):
        gone = [
            c for c in db.tables["access_codes"].values()
            if c["id"] != db.allowed["id"] and (c["id"] == db.banned["id"] or not db.rules[c["lock_id"]](db.tables["people"][c["person_id"]]))
        ]
        used = {db.tables["people"][c["person_id"]]["role"] for c in gone}
        need(used == {"guest", "staff", "resident"})
        lines = db.find("notes", title=p["title"])[0]["content"].splitlines()
        i, job = next((i, x.split("not the ")[1]) for i, x in enumerate(lines) if "not the " in x)
        lock = list(db.tables["locks"])[i]
        need(any(db.tables["people"][c["person_id"]]["job"] == job and c["lock_id"] == lock for c in gone))
        return {"changes": [("delete", "access_codes", c["id"]) for c in gone]}

    js = """
const {note_id} = all(api.notes__list_notes, {query: P.title}).find(n => n.title === P.title);
const lines = api.notes__show_note({note_id}).content.split("\\n");
const people = new Map(all(api.people__list_people).map(p => [p.person_id, api.people__show_person({person_id: p.person_id})]));
for (const {lock_id, name} of all(api.locks__list_locks)) {
  const rule = lines.find(l => l.startsWith(name + ": ")).slice(name.length + 2).toLowerCase();
  const job = rule.split("but not the ")[1];
  for (const c of all(api.locks__list_access_codes, {lock_id})) {
    const p = people.get(c.person_id), who = `${p.first_name} ${p.last_name}`;
    let ok = rule === "everyone" || (rule.includes("staff") && p.role === "staff") || (rule.includes("residents") && p.role === "resident");
    if (job && p.job === job) ok = false;
    if (lines.includes(`${who} may use the ${name} as an exception.`)) ok = true;
    if (lines.some(l => l.startsWith(`${who} may no longer use the ${name},`))) ok = false;
    if (!ok) api.locks__delete_access_code({access_code_id: c.access_code_id});
  }
}
api.supervisor__complete_task({});"""


@scenario(3, "devices messages notes people schedules", "action")
class quiet_hours:
    text = 'Nothing in a resident\'s room may be scheduled to turn on from {start} until 07:00. Move every enabled schedule that does so to 07:00 ({start} itself is not allowed, 07:00 is) and send the resident of that room the message "{text}", only once per person. The people in my note "Night Shift" keep their schedules and get no message.'

    def setup(db, v):
        rng, start = db.rng, ["22:00", "23:00", "21:30"][v]
        people = db.find("people", role="resident")
        rng.shuffle(people)
        hour = int(start[:2])
        early = f"{hour - 1:02d}:45" if start.endswith("00") else "21:15"
        times = [start, "23:30", "00:15", "06:45", "05:30", early, "07:00", "23:45", "02:00", "23:15"]
        for i, (person, time) in enumerate(zip(people, times, strict=False)):
            things = [d for d in db.find("devices", room_id=person["room_id"]) if d["device_type"] in ("light", "air_conditioner")]
            rng.shuffle(things)
            db.schedule(things[0], "turn_on", time, i != 7, EVERY_DAY)  # number 7 is paused
            db.schedule(things[1], "turn_off", rng.choice(["23:30", "00:30"]), True, EVERY_DAY)
            if i in (1, 3):
                db.schedule(things[2], "turn_on", "05:45", True, EVERY_DAY[:5])
        night = people[8:10]
        db.note("Night Shift", "These two work at night this month:\n" + "\n".join(full_name(p) for p in night), 11)
        return {"start": start, "text": ["Your schedule now starts at 07:00 because of the quiet hours.", "Quiet hours: I moved your schedule to 07:00.", "Please note the quiet hours. Your schedule starts at 07:00 now."][v]}

    def expected(db, p):
        names = db.find("notes", title="Night Shift")[0]["content"].splitlines()[1:]
        changes, told = [], []
        for person in db.find("people", role="resident"):
            if full_name(person) in names:
                continue
            for d in db.find("devices", room_id=person["room_id"]):
                for s in db.find("schedules", device_id=d["id"], action="turn_on", enabled=True):
                    if s["time"] >= p["start"] or s["time"] < "07:00":
                        changes.append(update("schedules", s, time="07:00"))
                        told.append(person["id"])
        need(len(set(told)) < len(told))
        return {"changes": changes + [sent({"id": i}, p["text"]) for i in sorted(set(told))]}

    js = """
const {note_id} = all(api.notes__list_notes, {query: "Night Shift"}).find(n => n.title === "Night Shift");
const night = api.notes__show_note({note_id}).content.split("\\n");
const owner = new Map();
for (const {person_id} of all(api.people__list_people, {role: "resident"})) {
  const p = api.people__show_person({person_id});
  owner.set(p.room_id, p);
}
const told = new Set();
for (const s of all(api.schedules__list_schedules)) {
  if (!s.enabled || s.action !== "turn_on" || !(s.time >= P.start || s.time < "07:00")) continue;
  const p = owner.get(api.devices__show_device({device_id: s.device_id}).room_id);
  if (!p || night.includes(`${p.first_name} ${p.last_name}`)) continue;
  api.schedules__update_schedule({schedule_id: s.schedule_id, time: "07:00"});
  told.add(p.email);
}
for (const email of told) api.messages__send_message({email, text: P.text});
api.supervisor__complete_task({});"""


@scenario(3, "devices energy home messages people", "action")
class room_bills:
    text = 'Text every resident of the {floor_name} floor what the electricity in their room cost last month. Add up all devices in the room and apply the price that was valid on each day. Use exactly this message with the right amount, always with two decimals: "Your electricity for {month} cost $0.00."'

    def setup(db, v):
        floor = [3, 2, 3][v]
        return {"floor": floor, "floor_name": FLOOR[floor], "month": f"{month_start(db.today, 1):%B}"}

    def expected(db, p):
        changes, days = [], span(*last_month(db))
        for person in db.find("people", role="resident"):
            if db.tables["rooms"][person["room_id"]]["floor"] == p["floor"]:
                total = sum(cost(db, d, days) for d in db.find("devices", room_id=person["room_id"]) if d["id"] in db.usage)
                need(clear_round(total, 2))
                changes.append(sent(person, f"Your electricity for {p['month']} cost ${total:.2f}."))
        return {"changes": changes}

    js = DATES + """
const rooms = new Set(all(api.home__list_rooms, {floor: P.floor}).map(r => r.room_id));
const prices = all(api.energy__list_prices);
for (const {person_id} of all(api.people__list_people, {role: "resident"})) {
  const p = api.people__show_person({person_id});
  if (!rooms.has(p.room_id)) continue;
  let cost = 0;
  for (const {device_id, device_type} of all(api.devices__list_devices, {room_id: p.room_id})) {
    if (device_type === "blind") continue;
    for (const u of all(api.energy__list_daily_usage, {device_id, start_date: first, end_date: last})) {
      cost += u.kwh * prices.filter(x => x.start_date <= u.date).at(-1).price_per_kwh;
    }
  }
  api.messages__send_message({email: p.email, text: `Your electricity for ${P.month} cost $${cost.toFixed(2)}.`});
}
api.supervisor__complete_task({});"""


@scenario(2, "devices energy sensors", "question")
class wasted_cooling:
    text = "Which air conditioner on the {floor_name} floor used the most energy last month on days when the average temperature in its room was below {limit} degrees? Give the name of the air conditioner."

    def setup(db, v):
        floor, limit = [(2, 23.5), (3, 24), (1, 24)][v]
        rng = db.rng
        for s in on_floor(db, "sensors", floor, sensor_type="temperature"):  # warm and cool days
            values = db.readings[s["id"]]
            shift = limit - sum(values) / len(values) + rng.uniform(-0.6, 0.6)
            for i in range(0, len(values), 24):
                day = shift + rng.uniform(-1.5, 1.5)
                values[i : i + 24] = [round(x + day, 1) for x in values[i : i + 24]]
            s["value"] = values[-1]
        return {"floor": floor, "floor_name": FLOOR[floor], "limit": limit}

    def expected(db, p):
        days, score, plain = span(*last_month(db)), {}, {}
        for s in on_floor(db, "sensors", p["floor"], sensor_type="temperature"):
            ac = cooler(db, s["room_id"])
            means = [sum(db.readings[s["id"]][i * 24 : i * 24 + 24]) / 24 for i in range(len(days))]
            need(all(abs(x - p["limit"]) > 0.005 for x in means))
            score[ac["name"]] = sum(db.usage[ac["id"]][d] for d, x in zip(days, means, strict=True) if x < p["limit"])
            plain[ac["name"]] = sum(db.usage[ac["id"]][d] for d in days)
        answer = top(score, 2)
        need(0 < score[answer] < plain[answer] and answer != max(plain, key=plain.get))
        need(answer != on_floor(db, "devices", p["floor"], device_type="air_conditioner")[0]["name"])
        return {"answer": answer}

    js = DATES + """
let best = {kwh: -1};
for (const s of all(api.sensors__list_sensors, {floor: P.floor, sensor_type: "temperature"})) {
  const sums = {};
  for (const r of all(api.sensors__list_readings, {sensor_id: s.sensor_id, start_time: first + "T00:00:00", end_time: last + "T23:59:59"})) {
    const x = sums[r.time.slice(0, 10)] ??= [0, 0];
    x[0] += r.value; x[1]++;
  }
  const [ac] = all(api.devices__list_devices, {room_id: s.room_id, device_type: "air_conditioner"});
  const use = all(api.energy__list_daily_usage, {device_id: ac.device_id, start_date: first, end_date: last});
  const kwh = use.filter(u => sums[u.date][0] / sums[u.date][1] < P.limit).reduce((t, u) => t + u.kwh, 0);
  if (kwh > best.kwh) best = {kwh, name: ac.name};
}
api.supervisor__complete_task({answer: best.name});"""
