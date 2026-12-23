"""Kinds of requests with three variants each. More in iot/hard.py.

setup     prepares the building and returns the values used in the request
expected  derives the answer and the allowed changes straight from the tables
js        solves the task with the public functions only, like an agent
Both ways must agree, see iot/check.py.
"""

from datetime import date, datetime, timedelta

from .data import EVERY_DAY, month_start

NOW = [datetime(2026, 5, 18, 14, 20), datetime(2026, 7, 9, 10, 5), datetime(2026, 9, 23, 16, 40)]
FLOOR = {1: "first", 2: "second", 3: "third"}
SCENARIOS = {}
# What a request asks for. Every kind belongs to exactly one type.
TYPES = {
    "question": "energy_top stuffy_room cooling_cost wasted_cooling parking_time busiest_room",
    "control": "dim_lights open_windows save_energy good_night warm_rooms",
    "automation": "away_schedules outdoor_lights quiet_hours scene_update",
    "notice": "low_batteries room_bills water_use rain_notice",
    "wishes": "room_wishes mixed_wishes comfort_requests agreed_bookings",
    "procedure": "guest_codes room_swap door_rules stock_orders booking_conflicts visitor_arrival leak_response filter_service alarm_review move_out",
    "memory": "recall_people recall_pets recall_settings",
}
TYPE_OF = {name: kind for kind, names in TYPES.items() for name in names.split()}
# Same role as AppWorld's find_all_from_pages.
HELPER = """const all = (fn, args = {}) => {
  const out = [];
  for (let i = 0; ; i++) {
    const page = fn({...args, page_index: i, page_limit: 20});
    if (!page.length) return out;
    out.push(...page);
  }
};
"""


class Unclear(Exception):
    """This seed gives a tie or a trivial task. The next seed is tried."""


def need(ok):
    if not ok:
        raise Unclear


def scenario(level, services, kind, variants=3):
    def register(cls):
        cls.variants = variants
        cls.level, cls.services, cls.kind = level, sorted(services.split()), kind
        SCENARIOS[cls.__name__] = cls
        return cls

    return register


def on_floor(db, table, floor, **want):
    return [r for r in db.find(table, **want) if db.tables["rooms"][r["room_id"]]["floor"] == floor]


def outdoors(db, **want):
    return [r for r in db.find("devices", **want) if db.tables["rooms"][r["room_id"]]["is_outdoor"]]


def last_month(db):
    return month_start(db.today, 1), month_start(db.today) - timedelta(days=1)


def span(first, last):
    return [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def update(table, row, **values):
    return ("update", table, row["id"], values)


def top(scores, gap):
    """Key of the clear winner."""
    ranked = sorted(scores, key=scores.get, reverse=True)
    need(len(ranked) > 3 and scores[ranked[0]] - scores[ranked[1]] >= gap)
    return ranked[0]


# Level 1


@scenario(1, "devices energy", "question")
class energy_top:
    text = "What is the name of the device on the {floor_name} floor that used the most energy {period}?"

    def setup(db, v):
        floor, period = [(2, "this month"), (3, "last month"), (1, "this month")][v]
        # One device leads only outside the period, and one leads only on another floor.
        inside = energy_top.days(db, period)
        early = db.rng.choice(on_floor(db, "devices", floor, device_type="air_conditioner"))
        other = db.rng.choice(on_floor(db, "devices", floor % 3 + 1, device_type="air_conditioner"))
        for device, change in ((early, lambda day: 0.7 if day in inside else 4), (other, lambda day: 4)):
            use = db.usage[device["id"]]
            use.update({day: round(kwh * change(day), 2) for day, kwh in use.items()})
        return {"floor": floor, "floor_name": FLOOR[floor], "period": period}

    def days(db, period):
        return span(*last_month(db)) if period == "last month" else span(month_start(db.today), db.today)

    def expected(db, p):
        def best(devices, days):
            return top({d["name"]: sum(db.usage[d["id"]][x] for x in days) for d in devices if d["id"] in db.usage}, 1)

        days, floor = energy_top.days(db, p["period"]), on_floor(db, "devices", p["floor"])
        answer = best(floor, days)
        need(answer not in (best(db.find("devices"), days), best(floor, span(month_start(db.today, 1), db.today))))
        need(answer not in [d["name"] for d in floor[:5]])  # not on the first page
        return {"answer": answer}

    js = """
const now = new Date(), y = now.getFullYear(), m = now.getMonth();
const iso = d => new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())).toISOString().slice(0, 10);
const [start, end] = P.period === "last month" ? [new Date(y, m - 1, 1), new Date(y, m, 0)] : [new Date(y, m, 1), now];
let best = {kwh: -1};
for (const d of all(api.devices__list_devices, {floor: P.floor})) {
  if (d.device_type === "blind") continue;
  const days = all(api.energy__list_daily_usage, {device_id: d.device_id, start_date: iso(start), end_date: iso(end)});
  const kwh = days.reduce((s, x) => s + x.kwh, 0);
  if (kwh > best.kwh) best = {name: d.name, kwh};
}
api.supervisor__complete_task({answer: best.name});"""


@scenario(1, "devices lights", "action")
class dim_lights:
    text = "Lower the brightness to {limit}% for every light on the {floor_name} floor that is turned on and brighter than {limit}%."

    def setup(db, v):
        floor, limit = [(2, 60), (3, 45), (1, 50)][v]
        return {"floor": floor, "floor_name": FLOOR[floor], "limit": limit}

    def expected(db, p):
        lights = on_floor(db, "devices", p["floor"], device_type="light")
        hit = [d for d in lights if d["is_on"] and d["brightness"] > p["limit"]]
        need(len(hit) >= 3 and any(not d["is_on"] and d["brightness"] > p["limit"] for d in lights))
        return {"changes": [update("devices", d, brightness=p["limit"]) for d in hit]}

    js = """
for (const {device_id} of all(api.devices__list_devices, {floor: P.floor, device_type: "light"})) {
  const d = api.devices__show_device({device_id});
  if (d.is_on && d.brightness > P.limit) api.lights__set_brightness({device_id, brightness: P.limit});
}
api.supervisor__complete_task({});"""


@scenario(1, "schedules", "action")
class away_schedules:
    text = 'I will be away for a while. Make my "{name}" schedule run {minutes} minutes {way}, and pause all the other schedules.'

    def setup(db, v):
        minutes, way = [(60, "later"), (45, "earlier"), (90, "later")][v]
        light = db.rng.choice(on_floor(db, "devices", 1, device_type="light"))
        db.schedule(light, "turn_on", ["18:30", "19:15", "20:45"][v], True, EVERY_DAY, "Evening Light")
        return {"name": "Evening Light", "minutes": minutes, "way": way}

    def expected(db, p):
        rows = db.find("schedules")
        keep = [r for r in rows if r["name"] == p["name"]]
        rest = [r for r in rows if r["name"] != p["name"]]
        need(len(keep) == 1 and sum(r["enabled"] for r in rest) >= 4 and not all(r["enabled"] for r in rest))
        moved = datetime.strptime(keep[0]["time"], "%H:%M") + timedelta(minutes=p["minutes"] * (1 if p["way"] == "later" else -1))
        return {"changes": [update("schedules", keep[0], time=moved.strftime("%H:%M")), *(update("schedules", r, enabled=False) for r in rest)]}

    js = """
for (const s of all(api.schedules__list_schedules)) {
  if (s.name === P.name) {
    const [h, m] = s.time.split(":").map(Number);
    const t = h * 60 + m + (P.way === "later" ? P.minutes : -P.minutes);
    const time = [Math.floor(t / 60), t % 60].map(x => String(x).padStart(2, "0")).join(":");
    api.schedules__update_schedule({schedule_id: s.schedule_id, time});
  } else if (s.enabled) api.schedules__update_schedule({schedule_id: s.schedule_id, enabled: false});
}
api.supervisor__complete_task({});"""


# Level 2


@scenario(1, "sensors", "question")
class stuffy_room:
    text = "Which room on the {floor_name} floor had the most days last month on which the CO2 level went above {limit} ppm at least once? Give the room name."

    def setup(db, v):
        floor, limit = [(2, 1000), (3, 900), (1, 950)][v]
        # A room on another floor is stuffy almost every day.
        values = db.readings[db.rng.choice(on_floor(db, "sensors", floor % 3 + 1, sensor_type="co2"))["id"]]
        for noon in range(12, len(values), 24):
            if db.rng.random() < 0.95:
                values[noon + db.rng.randint(-3, 3) if noon + 3 < len(values) else noon] = limit + db.rng.randint(20, 260)
        return {"floor": floor, "floor_name": FLOOR[floor], "limit": limit}

    def expected(db, p):
        first, last = last_month(db)

        def count(sensors, unit):
            out = {}
            for s in sensors:
                values = db.readings[s["id"]][: ((last - first).days + 1) * 24]
                parts = [values[i : i + unit] for i in range(0, len(values), unit)]
                out[db.tables["rooms"][s["room_id"]]["name"]] = sum(max(x) > p["limit"] for x in parts)
            return out

        mine = on_floor(db, "sensors", p["floor"], sensor_type="co2")
        answer = top(count(mine, 24), 1)
        need(answer != db.tables["rooms"][mine[0]["room_id"]]["name"])
        hours = count(mine, 1)  # Counting hours instead of days must give another room.
        need(answer != max(hours, key=hours.get) and answer != top(count(db.find("sensors", sensor_type="co2"), 24), 1))
        return {"answer": answer}

    js = """
const now = new Date(), pad = x => String(x).padStart(2, "0");
const last = new Date(now.getFullYear(), now.getMonth(), 0);
const month = `${last.getFullYear()}-${pad(last.getMonth() + 1)}`;
let best = {n: -1};
for (const s of all(api.sensors__list_sensors, {floor: P.floor, sensor_type: "co2"})) {
  const rows = all(api.sensors__list_readings, {sensor_id: s.sensor_id, start_time: `${month}-01T00:00:00`, end_time: `${month}-${last.getDate()}T23:59:59`});
  const n = new Set(rows.filter(r => r.value > P.limit).map(r => r.time.slice(0, 10))).size;
  if (n > best.n) best = {n, name: s.room_name};
}
api.supervisor__complete_task({answer: best.name});"""


@scenario(1, "devices energy", "question")
class cooling_cost:
    text = "How much did the electricity for all the {kind_name} on the {floor_name} floor cost last month? Apply the price that was valid on each day. Give the total in dollars. Round only the total, to 2 decimals."

    def setup(db, v):
        floor, kind = [(3, "air_conditioner"), (2, "light"), (2, "air_conditioner")][v]
        return {"floor": floor, "floor_name": FLOOR[floor], "kind": kind, "kind_name": kind.replace("_", " ") + "s"}

    def expected(db, p):
        cost = 0
        for d in on_floor(db, "devices", p["floor"], device_type=p["kind"]):
            for day in span(*last_month(db)):
                price = [x["price_per_kwh"] for x in db.prices if x["start_date"] <= day][-1]
                cost += db.usage[d["id"]][day] * price
        need(abs(cost * 100 % 1 - 0.5) > 0.05)
        return {"answer": round(cost, 2)}

    js = """
const now = new Date(), y = now.getFullYear(), m = now.getMonth();
const iso = d => new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())).toISOString().slice(0, 10);
const prices = all(api.energy__list_prices);
let cost = 0;
for (const {device_id} of all(api.devices__list_devices, {floor: P.floor, device_type: P.kind})) {
  for (const u of all(api.energy__list_daily_usage, {device_id, start_date: iso(new Date(y, m - 1, 1)), end_date: iso(new Date(y, m, 0))})) {
    cost += u.kwh * prices.filter(p => p.start_date <= u.date).at(-1).price_per_kwh;
  }
}
api.supervisor__complete_task({answer: Math.round(cost * 100) / 100});"""


@scenario(2, "devices sensors", "action")
class open_windows:
    text = "Turn off the {kind_name} in every room that has an open window."

    def setup(db, v):
        kind = ["air_conditioner", "heater", "light"][v]
        return {"kind": kind, "kind_name": ["air conditioner", "heater", "lights"][v]}

    def expected(db, p):
        rooms = {s["room_id"] for s in db.find("sensors", sensor_type="window", value="open")}
        mine = db.find("devices", device_type=p["kind"], is_on=True)
        hit = [d for d in mine if d["room_id"] in rooms]
        need(len(hit) >= 3 and len(hit) < len(mine))
        return {"changes": [update("devices", d, is_on=False) for d in hit]}

    js = """
const open = new Set();
for (const {sensor_id} of all(api.sensors__list_sensors, {sensor_type: "window"})) {
  const s = api.sensors__show_sensor({sensor_id});
  if (s.value === "open") open.add(s.room_id);
}
for (const d of all(api.devices__list_devices, {device_type: P.kind})) {
  if (open.has(d.room_id) && api.devices__show_device({device_id: d.device_id}).is_on) api.devices__turn_off({device_id: d.device_id});
}
api.supervisor__complete_task({});"""


@scenario(2, "messages people sensors", "action")
class low_batteries:
    text = 'Send the message "{text}" to everyone who is the contact person of at least one sensor with a battery below {limit}%. Send it only once to each person.'

    def setup(db, v):
        return {
            "limit": [20, 15, 25][v],
            "text": ["Please replace the sensor battery.", "One of your sensors needs a new battery.", "Please check your sensor batteries this week."][v],
        }

    def expected(db, p):
        low = [s["contact_person_id"] for s in db.find("sensors") if s["battery"] < p["limit"]]
        need(3 <= len(set(low)) < len(low))
        return {"changes": [("create", "messages", {"direction": "sent", "person_id": i, "text": p["text"]}) for i in sorted(set(low))]}

    js = """
const people = new Set();
for (const {sensor_id} of all(api.sensors__list_sensors)) {
  const s = api.sensors__show_sensor({sensor_id});
  if (s.battery < P.limit) people.add(s.contact_person_id);
}
for (const person_id of people) api.messages__send_message({email: api.people__show_person({person_id}).email, text: P.text});
api.supervisor__complete_task({});"""


@scenario(2, "devices home schedules", "action")
class outdoor_lights:
    text = "Some outdoor lights stay on all night. For each outdoor light that has no enabled schedule to turn it off, create a schedule that turns it off at {time} {day_text}."

    def setup(db, v):
        time, day_text, days = [("23:30", "every day", EVERY_DAY), ("22:45", "from Monday to Friday", EVERY_DAY[:5]), ("00:15", "every day", EVERY_DAY)][v]
        lights = outdoors(db, device_type="light")
        db.rng.shuffle(lights)
        for i, light in enumerate(lights[:7]):  # off, off, off, paused off, paused off, on, on
            db.schedule(light, "turn_off" if i < 5 else "turn_on", ["23:00", "22:00", "01:00", "23:00", "22:30", "19:00", "18:30"][i], i not in (3, 4), EVERY_DAY)
        return {"time": time, "day_text": day_text, "days": days}

    def expected(db, p):
        served = {s["device_id"] for s in db.find("schedules", action="turn_off", enabled=True)}
        hit = [d for d in outdoors(db, device_type="light") if d["id"] not in served]
        need(3 <= len(hit) <= 7)
        fields = {"action": "turn_off", "time": p["time"], "days": p["days"], "enabled": True}
        return {"changes": [("create", "schedules", {"device_id": d["id"], **fields}) for d in hit]}

    js = """
const places = new Set(all(api.home__list_rooms).filter(r => r.is_outdoor).map(r => r.room_id));
for (const d of all(api.devices__list_devices, {device_type: "light"})) {
  if (!places.has(d.room_id)) continue;
  const plans = all(api.schedules__list_schedules, {device_id: d.device_id});
  if (plans.some(s => s.enabled && s.action === "turn_off")) continue;
  api.schedules__create_schedule({device_id: d.device_id, action: "turn_off", time: P.time, days: P.days, name: `${d.name} Off`});
}
api.supervisor__complete_task({});"""


# Level 3


@scenario(3, "locks messages notes people", "action")
class guest_codes:
    text = 'My note "Guest Stays" lists the first and last day of each guest\'s stay. For every guest whose last day was before today, delete all of their door access codes and send them the message "{text}".'

    def setup(db, v):
        guests = db.find("people", role="guest")
        db.rng.shuffle(guests)
        lines = []
        for i, g in enumerate(guests):
            # 4 past stays, one that ends today, 2 current, 2 future
            end = [-19, -8, -3, -1, 0, 2, 6, 12, 20][i]
            start = min(end - db.rng.randint(2, 5), -1) if i < 7 else end - 3
            a, b = (db.today + timedelta(days=x) for x in (start, end))
            lines.append(f"{g['first_name']} {g['last_name']}: {a:%B} {a.day} - {b:%B} {b.day}")
        db.rng.shuffle(lines)
        db.note("Guest Stays", f"{db.today.year}\n" + "\n".join(lines), 2)
        return {"text": ["Your access codes have been removed. Thank you for your stay!", "Thanks for visiting Maple House. Your door codes no longer work.", "Your stay has ended, so your door codes were deleted."][v]}

    def expected(db, p):
        note = db.find("notes", title="Guest Stays")[0]["content"].splitlines()
        ended = set()
        for line in note[1:]:
            name, stay = line.split(": ")
            if datetime.strptime(f"{note[0]} {stay.split(' - ')[1]}", "%Y %B %d").date() < db.today:
                ended.add(name)
        gone = [g for g in db.find("people", role="guest") if f"{g['first_name']} {g['last_name']}" in ended]
        need(len(gone) == 4)
        codes = [c for g in gone for c in db.find("access_codes", person_id=g["id"])]
        return {
            "changes": [("delete", "access_codes", c["id"]) for c in codes]
            + [("create", "messages", {"direction": "sent", "person_id": g["id"], "text": p["text"]}) for g in gone]
        }

    js = """
const {note_id} = all(api.notes__list_notes, {query: "Guest Stays"}).find(n => n.title === "Guest Stays");
const [year, ...lines] = api.notes__show_note({note_id}).content.split("\\n");
const now = new Date(), today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
const ended = new Set();
for (const line of lines) {
  const [name, stay] = line.split(": ");
  if (new Date(`${stay.split(" - ")[1]}, ${year}`) < today) ended.add(name);
}
const gone = new Map(all(api.people__list_people, {role: "guest"})
  .filter(p => ended.has(`${p.first_name} ${p.last_name}`)).map(p => [p.person_id, p]));
for (const {lock_id} of all(api.locks__list_locks)) {
  for (const c of all(api.locks__list_access_codes, {lock_id})) {
    if (gone.has(c.person_id)) api.locks__delete_access_code({access_code_id: c.access_code_id});
  }
}
for (const person_id of gone.keys()) api.messages__send_message({email: api.people__show_person({person_id}).email, text: P.text});
api.supervisor__complete_task({});"""


@scenario(2, "climate devices home messages people", "action")
class room_wishes:
    text = "{who} texted me the temperature they want in their own room. Set the target temperature of the air conditioner in each of these rooms to what its resident asked for. If someone asked more than once, use the latest request."
    ask = ["Could you set my room to {} degrees?", "Hi Alex, {} degrees in my room would be perfect.", "Please change my air conditioner to {} degrees."]
    noise = ["Thank you, that is kind of you!", "By the way, the hallway smells great today.", "See you at dinner."]

    def setup(db, v):
        who, floors = [("The residents of the second floor", [2]), ("The residents of the third floor", [3]), ("All residents", [2, 3])][v]
        rng, rooms = db.rng, db.tables["rooms"]
        for p in db.find("people", role="resident"):
            changed_mind = rng.random() < 0.5
            degrees = rng.sample(range(19, 27), 2)
            if changed_mind:
                db.message(p, rng.choice(room_wishes.ask).format(degrees[0]), rng.randint(6, 9))
            if rooms[p["room_id"]]["floor"] in floors or rng.random() < 0.7:
                db.message(p, rng.choice(room_wishes.ask).format(degrees[1]), rng.randint(2, 4))
            if rng.random() < 0.5:
                db.message(p, rng.choice(room_wishes.noise), 1)
        return {"who": who, "floors": floors}

    def expected(db, p):
        changes, repeated = [], 0
        for person in db.find("people", role="resident"):
            if db.tables["rooms"][person["room_id"]]["floor"] not in p["floors"]:
                continue
            asks = [m for m in db.find("messages", person_id=person["id"], direction="received") if "degrees" in m["text"]]
            repeated += len(asks) > 1
            newest = max(asks, key=lambda m: m["time"])
            wish = next(int(w) for w in newest["text"].split() if w.isdigit())
            (cooler,) = db.find("devices", room_id=person["room_id"], device_type="air_conditioner")
            need(cooler["target_temperature"] != wish)
            changes.append(update("devices", cooler, target_temperature=wish))
        need(repeated >= 2)
        return {"changes": changes}

    js = """
const rooms = new Set(all(api.home__list_rooms).filter(r => P.floors.includes(r.floor)).map(r => r.room_id));
for (const {person_id} of all(api.people__list_people, {role: "resident"})) {
  const {room_id} = api.people__show_person({person_id});
  if (!rooms.has(room_id)) continue;
  const wish = all(api.messages__list_messages, {person_id, direction: "received"}).find(m => /\\d+ degrees/.test(m.text));
  const target_temperature = Number(wish.text.match(/(\\d+) degrees/)[1]);
  const [ac] = all(api.devices__list_devices, {room_id, device_type: "air_conditioner"});
  api.climate__set_target_temperature({device_id: ac.device_id, target_temperature});
}
api.supervisor__complete_task({});"""
