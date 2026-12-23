"""Kinds of requests for the second half of the building. The rules are in the
handbook, in notes or in messages, and a later sentence can change an earlier one."""

from datetime import datetime, timedelta

from . import facility
from .data import EVERY_DAY
from .facility import COMMON, booking, page, room, step, ticket
from .hard import clear_round, cooler, full_name, sent
from .scenarios import FLOOR, last_month, need, on_floor, scenario, update

PAGE = """
const readPage = title => api.handbook__show_page({page_id: all(api.handbook__list_pages, {query: title}).find(p => p.title === title).page_id}).content;
"""
WEEKDAY = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()


def job(db, name):
    return db.find("people", job=name)[0]


def handbook(db, title):
    return db.find("pages", title=title)[0]["content"]


def at(day, hour, minute=0):
    return datetime.combine(day, datetime.min.time()) + timedelta(hours=hour, minutes=minute)


def date_of(day):
    return f"{day:%B} {day.day}"


@scenario(3, "blinds climate devices handbook lights messages people sensors ventilation", "action")
class comfort_requests:
    text = '{lead} Do for each of them what the handbook page "Comfort Requests" says. Only messages from today count.'
    says = {
        "stuffy": ["The air in my room feels used up, I get a headache from it.", "It smells stale in my room.", "I can hardly breathe in my room, there is no fresh air at all."],
        "dark": ["I can hardly read my book in my room.", "I keep bumping into the furniture in my room because I see so little."],
        "bright": ["The sun shines right into my face when I sit in my room.", "The sunlight in my room is so strong that I cannot see my screen."],
        "warm": ["I am sweating in my room, even in a T-shirt.", "My room feels like an oven."],
        "cold": ["I am freezing in my room, even under two blankets.", "I am shivering in my room."],
    }
    fine = ["Never mind, my room is fine again.", "You can forget my last message, my room is fine now."]
    other = ["Is there any coffee left in the kitchen?", "My room looks great with the new curtains, thank you!"]

    def setup(db, v):
        rng, people = db.rng, db.find("people", role="resident")
        bright, cool = [80, 90, 70][v], [22, 21, 23][v]
        text = ["Please close your window first.", "Your window is open. Please close it, then the air conditioner can help.", "Please close the window in your room, then write to me again."][v]
        rows = [
            "Bad air: set the ventilation unit of the room to level 3.",
            f"Too dark: turn on the ceiling light and set it to {bright}% brightness.",
            "Too much sun: close the blind completely.",
            f"Too warm: turn on the air conditioner and set it to {cool} degrees.",
            "Too cold: turn off the air conditioner.",
        ]
        rng.shuffle(rows)
        page(db, "Comfort Requests", "\n".join([
            *rows, "", f'If someone is too warm or too cold and a window in their room is open, do not touch the air conditioner. Send them the message "{text}" instead.',
            "If someone wrote later that their room is fine again, do nothing for them.",
        ]), 41)
        rng.shuffle(people)
        plans = ["stuffy", "stuffy", "dark", "dark", "bright", "warm", "warm open", "cold", "cold open", "fine", "old", "other"]
        db.comfort = {"bright": bright, "cool": cool, "text": text, "wants": {}}
        minutes = int((db.now - at(db.today, 6)).total_seconds() // 60)
        for person, plan in zip(people, plans, strict=True):
            here = {d["name"].rsplit(" ", 2 if d["device_type"] in ("light", "air_conditioner") and not d["name"].endswith("Lamp") else 1)[1]: d for d in db.find("devices", room_id=person["room_id"])}
            windows = db.find("sensors", room_id=person["room_id"], sensor_type="window")
            for w in windows:
                w["value"] = "closed"
            if plan.endswith("open"):
                rng.choice(windows)["value"] = "open"
            here["Air"]["is_on"] = not plan.startswith("warm")
            if plan == "dark":
                here["Ceiling"]["is_on"] = False
            if plan in ("bright", "fine", "old"):
                here["Blind"]["position"] = rng.choice([50, 75, 100])
            db.find("units", room_id=person["room_id"])[0]["level"] = rng.randint(1, 2)
            kind = plan.split()[0]
            moments = sorted(rng.sample(range(5, minutes - 5), 2))
            if kind in ("fine", "old"):
                kind = rng.choice(["stuffy", "bright"])
            lines = [rng.choice(comfort_requests.says.get(kind, comfort_requests.other))] + ([rng.choice(comfort_requests.fine)] if plan == "fine" else [])
            for moment, line in zip(moments, lines, strict=False):
                time = at(db.today, 6) + timedelta(minutes=moment) - timedelta(days=3 if plan == "old" else 0)
                db.add("messages", direction="received", person_id=person["id"], text=line, time=time.isoformat(timespec="seconds"))
            if plan not in ("fine", "old", "other"):
                db.comfort["wants"][person["id"]] = kind
        return {"lead": ["Several residents texted me today that something about their room bothers them.", "Today I got text messages from residents who are not comfortable in their rooms.", "Some residents complained about their rooms by text message today."][v]}

    def expected(db, p):
        c, changes, asked = db.comfort, [], 0
        for person, kind in c["wants"].items():
            here = db.find("devices", room_id=db.tables["people"][person]["room_id"])
            pick = lambda word: next(d for d in here if d["name"].endswith(word))
            if kind in ("warm", "cold"):
                if any(w["value"] == "open" for w in db.find("sensors", room_id=here[0]["room_id"], sensor_type="window")):
                    changes.append(sent({"id": person}, c["text"]))
                    asked += 1
                    continue
                need(pick("Air Conditioner")["is_on"] == (kind == "cold"))
                changes.append(update("devices", pick("Air Conditioner"), **({"is_on": True, "target_temperature": c["cool"]} if kind == "warm" else {"is_on": False})))
            elif kind == "stuffy":
                (unit,) = db.find("units", room_id=here[0]["room_id"])
                need(unit["level"] != 3)
                changes.append(update("units", unit, level=3))
            elif kind == "dark":
                need(not pick("Ceiling Light")["is_on"])
                changes.append(update("devices", pick("Ceiling Light"), is_on=True, brightness=c["bright"]))
            else:
                need(pick("Blind")["position"])
                changes.append(update("devices", pick("Blind"), position=0))
        need(asked == 2)
        return {"changes": changes}

    js = PAGE + """
const rules = readPage("Comfort Requests"), bright = Number(rules.match(/(\\d+)% brightness/)[1]), cool = Number(rules.match(/(\\d+) degrees/)[1]), text = rules.match(/the message "(.+?)"/)[1];
const words = {
  stuffy: /used up|stale|fresh air/, dark: /read my book|see so little/, bright: /The sun/, warm: /sweating|oven/, cold: /blankets|shivering/,
};
const now = new Date(), today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
for (const {person_id} of all(api.people__list_people, {role: "resident"})) {
  const mine = all(api.messages__list_messages, {person_id, direction: "received"}).filter(m => new Date(m.time) >= today);
  if (mine.some(m => /my room is fine/.test(m.text))) continue;
  const kind = Object.keys(words).find(k => mine.some(m => words[k].test(m.text)));
  if (!kind) continue;
  const {room_id, email} = api.people__show_person({person_id}), here = all(api.devices__list_devices, {room_id});
  const id = word => here.find(d => d.name.endsWith(word)).device_id;
  if (kind === "stuffy") api.ventilation__set_level({unit_id: all(api.ventilation__list_units).find(u => u.room_id === room_id).unit_id, level: 3});
  if (kind === "bright") api.blinds__set_position({device_id: id("Blind"), position: 0});
  if (kind === "dark") {
    api.devices__turn_on({device_id: id("Ceiling Light")});
    if (api.devices__show_device({device_id: id("Ceiling Light")}).brightness !== bright) api.lights__set_brightness({device_id: id("Ceiling Light"), brightness: bright});
  }
  if (kind !== "warm" && kind !== "cold") continue;
  const open = all(api.sensors__list_sensors, {room_id, sensor_type: "window"}).some(s => api.sensors__show_sensor({sensor_id: s.sensor_id}).value === "open");
  const device_id = id("Air Conditioner");
  if (open) api.messages__send_message({email, text});
  else if (kind === "cold") api.devices__turn_off({device_id});
  else {
    api.devices__turn_on({device_id});
    if (api.devices__show_device({device_id}).target_temperature !== cool) api.climate__set_target_temperature({device_id, target_temperature: cool});
  }
}
api.supervisor__complete_task({});"""


@scenario(3, "handbook inventory", "action")
class stock_orders:
    text = 'Check all {category} supplies in the inventory and place the orders that are needed now. Follow the handbook page "Purchasing".'

    def setup(db, v):
        rng, category = db.rng, ["cleaning", "electrical", "kitchen"][v]
        closed = rng.choice(list(db.tables["suppliers"].values()))
        until = db.today + timedelta(days=rng.randint(3, 9))
        page(db, "Purchasing", "\n".join([
            "1. An item is needed when its stock plus everything on open orders is below its minimum.",
            "2. Order the smallest number of packs that brings the stock plus everything on open orders to the target or above it.",
            "3. Order from the supplier with the lowest price per pack for that item.",
            "4. Never order items that are discontinued.",
            f"Note: {closed['name']} is closed until {date_of(until)}. Use the cheapest of the others until then.",
        ]), 5)
        for kind in facility.SUPPLIES:  # every category has the same traps
            items = db.find("items", category=kind)
            rng.shuffle(items)
            for i, item in enumerate(items[:7]):
                item["stock"] = rng.randint(0, item["minimum"] - 2)
                offers = db.offers[item["id"]]
                if i < 2:  # the closed supplier is the cheapest
                    offers[closed["id"]] = round(min(offers.values()) - 0.55, 2)
                if i in (2, 3):  # enough is on its way
                    packs = (item["minimum"] - item["stock"]) // item["pack_size"] + 1
                    facility.order(db, item["id"], rng.choice(list(offers)), packs, "open", 2)
                if i == 4:  # something is on its way, but not enough
                    item["minimum"], item["target"], item["stock"] = 14, 30, 1
                    facility.order(db, item["id"], rng.choice(list(offers)), 1, "open", 2)
                if i == 5:
                    item["discontinued"] = True
        db.closed_supplier = closed["id"]
        return {"category": category}

    def expected(db, p):
        out, partly = [], 0
        for item in db.find("items", category=p["category"]):
            coming = sum(o["packs"] for o in db.find("orders", item_id=item["id"], status="open")) * item["pack_size"]
            have = item["stock"] + coming
            if have >= item["minimum"] or item["discontinued"]:
                continue
            partly += coming > 0
            offers = {s: c for s, c in db.offers[item["id"]].items() if s != db.closed_supplier}
            need(len(set(offers.values())) == 2)
            out.append(("create", "orders", {"item_id": item["id"], "supplier_id": min(offers, key=offers.get), "packs": -((have - item["target"]) // item["pack_size"])}))
        need(len(out) >= 4 and partly)
        return {"changes": out}

    js = PAGE + """
const closed = readPage("Purchasing").match(/Note: (.+?) is closed/)[1];
const shut = all(api.inventory__list_suppliers).find(s => s.name === closed).supplier_id;
for (const {item_id} of all(api.inventory__list_items, {category: P.category})) {
  const x = api.inventory__show_item({item_id});
  const have = x.stock + all(api.inventory__list_orders, {item_id, status: "open"}).reduce((s, o) => s + o.packs * x.pack_size, 0);
  if (have >= x.minimum || x.discontinued) continue;
  const [best] = all(api.inventory__list_offers, {item_id}).filter(o => o.supplier_id !== shut).sort((a, b) => a.price_per_pack - b.price_per_pack);
  api.inventory__create_order({item_id, supplier_id: best.supplier_id, packs: Math.ceil((x.target - have) / x.pack_size)});
}
api.supervisor__complete_task({});"""


def empty_days(db, name, first, last):
    """Days without any booking of this room."""
    used = {b["start_time"][:10] for b in db.find("bookings", room_id=room(db, name)["id"])}
    days = [db.today + timedelta(days=i) for i in range(first, last)]
    free = [d for d in days if d.isoformat() not in used]
    db.rng.shuffle(free)
    return free


@scenario(3, "bookings handbook messages people", "action")
class booking_conflicts:
    text = 'Some bookings of the common rooms overlap. Solve this for all bookings that start tomorrow or later: cancel bookings as the handbook page "Booking Conflicts" says, and send everyone who loses a booking the message "{text}"'

    def setup(db, v):
        rng = db.rng
        page(db, "Booking Conflicts", "\n".join([
            "When two bookings of the same room overlap, one of them is cancelled:",
            "- A booking with the title House Meeting always stays.",
            "- Otherwise residents come before guests.",
            "- Otherwise the booking that was created first stays.",
            "Two bookings do not overlap when one ends at the moment the other one starts.",
        ]), 70)
        residents, guests = db.find("people", role="resident"), db.find("people", role="guest")
        rng.shuffle(residents)
        rng.shuffle(guests)
        # (first person, second person, title of the second, first one is older, day)
        plans = [("r", "r", "", True, 1), ("r", "r", "", False, 1), ("g", "r", "", True, 1), ("r", "g", "", False, 1), ("r", "g", "House Meeting", True, 1), ("g", "g", "", False, 1), ("r", "r", "", True, -9), ("r", "g", "touch", True, 1), ("r", "r", "touch", True, 1)]
        for i, (a, b, title, older, when) in enumerate(plans):
            name = COMMON[(i + v) % len(COMMON)]
            day = empty_days(db, name, *((1, 16) if when > 0 else (-9, 0)))[0]
            start = at(day, rng.randint(9, 17))
            one, two = ((residents if x == "r" else guests).pop() for x in (a, b))
            later = start + timedelta(minutes=120 if title == "touch" else rng.choice([30, 60, 90]))
            ages = sorted((rng.randint(21, 29), rng.randint(30, 40)), reverse=older)
            rows = [(one, start, start + timedelta(minutes=120), ages[0], "Private"), (two, later, later + timedelta(minutes=120), ages[1], "Private" if title in ("", "touch") else title)]
            for person, x, y, age, name_ in rng.sample(rows, 2):
                booking(db, room(db, name), person, x, y, age, name_)
        return {"text": ["Sorry, your booking overlapped with another one and was cancelled.", "I had to cancel your booking because the room was booked twice.", "Your booking was cancelled because of an overlap. Please choose another time."][v]}

    def expected(db, p):
        tomorrow = (db.today + timedelta(days=1)).isoformat()
        rows = [b for b in db.tables["bookings"].values() if b["start_time"] >= tomorrow]
        role = {k: x["role"] for k, x in db.tables["people"].items()}
        lost, seen = [], []
        for i, a in enumerate(rows):
            for b in rows[i + 1 :]:
                if a["room_id"] == b["room_id"] and a["start_time"] < b["end_time"] and b["start_time"] < a["end_time"]:
                    rank = lambda x: (x["title"] != "House Meeting", role[x["person_id"]] == "guest", x["created_at"])
                    lost.append(max(a, b, key=rank))
                    seen += [a["id"], b["id"]]
        need(len(lost) >= 6 and len(set(seen)) == len(seen) and len({b["person_id"] for b in lost}) == len(lost))
        return {"changes": [("delete", "bookings", b["id"]) for b in lost] + [sent({"id": b["person_id"]}, p["text"]) for b in lost]}

    js = PAGE + """
readPage("Booking Conflicts");
const now = new Date(), tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
const rows = all(api.bookings__list_bookings).filter(b => new Date(b.start_time) >= tomorrow);
const people = new Map(all(api.people__list_people).map(p => [p.person_id, p]));
const guest = b => people.get(b.person_id).role === "guest" ? 1 : 0;
const house = b => b.title === "House Meeting" ? 0 : 1;
rows.forEach((a, i) => rows.slice(i + 1).forEach(b => {
  if (a.room_id !== b.room_id || !(a.start_time < b.end_time && b.start_time < a.end_time)) return;
  const order = house(a) - house(b) || guest(a) - guest(b) || (a.created_at < b.created_at ? -1 : 1);
  const lost = order < 0 ? b : a;
  api.bookings__cancel_booking({booking_id: lost.booking_id});
  api.messages__send_message({email: api.people__show_person({person_id: lost.person_id}).email, text: P.text});
}));
api.supervisor__complete_task({});"""


@scenario(3, "handbook locks parking visits", "action")
class visitor_arrival:
    text = 'Prepare all confirmed visits of {day}. Do for each of them what the handbook page "Visitor Arrival" says.'

    def setup(db, v):
        rng = db.rng
        page(db, "Visitor Arrival", "\n".join([
            "Go through the visits in the order of their arrival time.",
            "1. Create an access code for the Main Entrance with the PIN of the visit.",
            "2. If the visitor comes by car, also create a code with the same PIN for the Garage Gate.",
            "3. Give the car of the visitor the first free visitor spot, that is the one with the lowest number. Electric cars get the first free visitor spot with a charger. If no spot with a charger is left, they get the first free normal one. Other cars never get a spot with a charger.",
            "A visitor who already has a code for a door keeps it and gets no second code for that door.",
        ]), 48)
        guests = db.find("people", role="guest")
        rng.shuffle(guests)
        times = rng.sample(range(16, 40), 9)
        if v == 0:  # visits of today are still to come
            times = [30 + sorted(times).index(t) for t in times]
        for i, g in enumerate(guests):
            day = v if i < 6 or i in (7, 8) else v + rng.choice([-1, 3])
            status = {7: "cancelled", 8: "requested"}.get(i, "confirmed")
            car = db.find("vehicles", person_id=g["id"])[0]
            car["is_electric"] = i in (0, 1, 2, 7)
            db.add("visits", person_id=g["id"], date=(db.today + timedelta(days=day)).isoformat(), arrival_time=f"{times[i] // 2:02d}:{times[i] % 2 * 30:02d}", status=status, by_car=i != 5, pin=f"{rng.randint(0, 999999):06d}")
            for c in list(db.find("access_codes", person_id=g["id"])):  # some keep a code from before
                if rng.random() < 0.6:
                    del db.tables["access_codes"][c["id"]]
        spots = db.find("spots", spot_type="visitor")
        chargers = [s for s in spots if s["has_charger"]]
        for s in [chargers[1], spots[rng.choice([0, 1])]]:  # taken by somebody
            s["vehicle_id"] = db.add("vehicles", license_plate=f"XT{rng.randint(1000, 9999)}", person_id=rng.choice(db.find("people", role="staff"))["id"], is_electric=s["has_charger"])["id"]
        return {"offset": v, "day": ["today", "tomorrow", "the day after tomorrow"][v]}

    def expected(db, p):
        day = (db.today + timedelta(days=p["offset"])).isoformat()
        doors = [db.find("locks", name=n)[0]["id"] for n in ("Main Entrance", "Garage Gate")]
        spots = [dict(s) for s in db.find("spots", spot_type="visitor", vehicle_id=None)]
        changes, kept, fallback, tempting = [], 0, 0, 0
        for visit in sorted(db.find("visits", date=day, status="confirmed"), key=lambda x: x["arrival_time"]):
            person = visit["person_id"]
            for lock in doors if visit["by_car"] else doors[:1]:
                if db.find("access_codes", person_id=person, lock_id=lock):
                    kept += 1
                else:
                    changes.append(("create", "access_codes", {"lock_id": lock, "person_id": person, "code": visit["pin"]}))
            if visit["by_car"]:
                (car,) = db.find("vehicles", person_id=person)
                need(not db.find("spots", vehicle_id=car["id"]))
                fit = [s for s in spots if s["has_charger"]] if car["is_electric"] else []
                fallback += car["is_electric"] and not fit
                fit = fit or [s for s in spots if not s["has_charger"]]
                need(fit)
                tempting += not car["is_electric"] and spots[0]["has_charger"]
                spots.remove(fit[0])
                changes.append(update("spots", fit[0], vehicle_id=car["id"]))
        need(len(changes) >= 9 and kept and fallback == 1 and tempting)
        return {"changes": changes}

    js = PAGE + """
readPage("Visitor Arrival");
const now = new Date();
const date = new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate() + P.offset)).toISOString().slice(0, 10);
const locks = all(api.locks__list_locks), id = name => locks.find(l => l.name === name).lock_id;
const main = id("Main Entrance"), garage = id("Garage Gate");
const has = new Map([main, garage].map(lock_id => [lock_id, new Set(all(api.locks__list_access_codes, {lock_id}).map(c => c.person_id))]));
const spots = all(api.parking__list_spots, {spot_type: "visitor"}).filter(s => !s.vehicle_id).sort((a, b) => a.name < b.name ? -1 : 1);
for (const {visit_id} of all(api.visits__list_visits, {date, status: "confirmed"}).sort((a, b) => a.arrival_time < b.arrival_time ? -1 : 1)) {
  const {person_id, by_car, pin} = api.visits__show_visit({visit_id});
  for (const lock_id of by_car ? [main, garage] : [main]) if (!has.get(lock_id).has(person_id)) api.locks__create_access_code({lock_id, person_id, code: pin});
  if (!by_car) continue;
  const [car] = all(api.parking__list_vehicles, {person_id});
  let i = car.is_electric ? spots.findIndex(s => s.has_charger) : -1;
  if (i < 0) i = spots.findIndex(s => !s.has_charger);
  api.parking__assign_spot({spot_id: spots.splice(i, 1)[0].spot_id, vehicle_id: car.vehicle_id});
}
api.supervisor__complete_task({});"""


@scenario(3, "devices handbook maintenance messages people water", "action")
class leak_response:
    text = "{lead} Follow the handbook page \"Water Leak\" for every room where a leak detector is wet."

    def setup(db, v):
        rng = db.rng
        message = ["The water in your room is off because of a leak. A plumber is on the way.", "There is a leak in the house, so your room has no water for now.", "We had to close a water valve. Your room has no water at the moment."][v]
        page(db, "Water Leak", "\n".join([
            "1. Close the valve that supplies the room.",
            "2. In the room with the leak, turn off every device that is on, except the lights. The ventilation keeps running.",
            '3. Create an urgent ticket for the room with the title "Leak in ROOM", for example "Leak in Office", and assign it to the plumber. If there is already an open ticket with this title, leave it as it is and do not create another one.',
            f'4. Send every resident whose room is supplied by a valve you closed the message "{message}", also when their own room is dry.',
        ]), 140)
        group = rng.choice([v for v in facility.VALVES.values() if v[0].startswith("Room ")])
        other = rng.choice(["Kitchen", "Laundry Room", "Gym", "Music Room", "Study Room"])
        third = rng.choice([n for v in facility.VALVES.values() if v[0].startswith("Room ") and v != group for n in v])
        wet = [*rng.sample(group, 2), other, third]
        for name in wet:
            db.find("leaks", room_id=room(db, name)["id"])[0]["status"] = "wet"
        ticket(db, f"Leak in {wet[0]}", "There is water on the floor.", wet[0], "high", job(db, "plumber")["id"], "open", 1)
        ticket(db, f"Leak in {wet[3]}", "There was water on the floor. Fixed.", wet[3], "high", job(db, "plumber")["id"], "closed", 19)
        return {"lead": ["I got a leak warning.", "The leak detectors found water.", "There seems to be water where it should not be."][v], "message": message}

    def expected(db, p):
        wet = {d["room_id"] for d in db.find("leaks", status="wet")}
        changes, dry, off = [], set(), 0
        for valve in db.tables["valves"].values():
            if wet & set(valve["room_ids"]):
                changes.append(update("valves", valve, is_open=False))
                dry |= set(valve["room_ids"])
        for r in sorted(wet):
            here = db.find("devices", room_id=r)
            hit = [d for d in here if d["is_on"] and d["device_type"] != "light"]
            off += len(hit)
            changes += [update("devices", d, is_on=False) for d in hit]
            title = f"Leak in {db.tables['rooms'][r]['name']}"
            if not db.find("tickets", title=title, status="open"):
                changes.append(("create", "tickets", {"title": title, "room_id": r, "priority": "urgent", "assignee_id": job(db, "plumber")["id"]}))
        need(off >= 4 and any(d["is_on"] for r in wet for d in db.find("devices", room_id=r, device_type="light")))
        told = [x for x in db.find("people", role="resident") if x["room_id"] in dry]
        need(len(told) == 6)
        return {"changes": changes + [sent(x, p["message"]) for x in told]}

    js = PAGE + """
const message = readPage("Water Leak").match(/the message "(.+?)"/)[1];
const people = all(api.people__list_people).map(p => api.people__show_person({person_id: p.person_id}));
const plumber = people.find(p => p.job === "plumber").person_id;
const wet = all(api.water__list_leak_detectors).filter(d => d.status === "wet"), dry = new Set();
for (const v of all(api.water__list_valves)) {
  if (!wet.some(d => v.room_ids.includes(d.room_id))) continue;
  api.water__close_valve({valve_id: v.valve_id});
  v.room_ids.forEach(r => dry.add(r));
}
for (const {room_id, room_name} of wet) {
  for (const {device_id, device_type} of all(api.devices__list_devices, {room_id})) {
    if (device_type !== "light" && api.devices__show_device({device_id}).is_on) api.devices__turn_off({device_id});
  }
  const title = `Leak in ${room_name}`;
  if (all(api.maintenance__list_tickets, {room_id, status: "open"}).some(t => t.title === title)) continue;
  api.maintenance__create_ticket({title, room_id, priority: "urgent", assignee_id: plumber});
}
for (const p of people) if (p.role === "resident" && dry.has(p.room_id)) api.messages__send_message({email: p.email, text: message});
api.supervisor__complete_task({});"""


@scenario(1, "parking people", "question")
class parking_time:
    text = "Which {who} was parked in the garage for the longest total time last month? Count only the time that lies inside last month. Give its license plate."

    def setup(db, v):
        return {"group": ["all", "guest", "electric"][v], "who": ["vehicle", "vehicle of a guest", "electric vehicle"][v]}

    def expected(db, p):
        first, last = last_month(db)
        low, high = at(first, 0), at(last + timedelta(days=1), 0)
        inside, whole, counts, everyone = {}, {}, {}, {}
        for car in db.tables["vehicles"].values():
            mine = {"all": True, "guest": db.tables["people"][car["person_id"]]["role"] == "guest", "electric": car["is_electric"]}[p["group"]]
            log = [r for r in db.gate if r["vehicle_id"] == car["id"]]
            total = full = n = 0
            for a, b in zip(log[::2], [*log[1::2], {"time": db.now.isoformat()}], strict=False):
                x, y = datetime.fromisoformat(a["time"]), datetime.fromisoformat(b["time"])
                total += max(0, (min(y, high) - max(x, low)).total_seconds() / 3600)
                if y > low and x < high:
                    full, n = full + (y - x).total_seconds() / 3600, n + 1
            everyone[car["license_plate"]] = total
            if mine:
                inside[car["license_plate"]], whole[car["license_plate"]], counts[car["license_plate"]] = total, full, n
        best = sorted(inside, key=inside.get)
        need(len(best) >= 4 and inside[best[-1]] - inside[best[-2]] > 1)
        need(best[-1] not in list(everyone)[:5])  # not on the first page
        need(best[-1] != max(whole, key=whole.get) and (p["group"] == "all" or best[-1] != max(everyone, key=everyone.get)))
        return {"answer": best[-1]}

    js = """
const now = new Date(), low = new Date(now.getFullYear(), now.getMonth() - 1, 1), high = new Date(now.getFullYear(), now.getMonth(), 1);
const guests = new Set(all(api.people__list_people, {role: "guest"}).map(p => p.person_id));
let best = {hours: -1};
for (const v of all(api.parking__list_vehicles)) {
  if (P.group === "guest" && !guests.has(v.person_id) || P.group === "electric" && !v.is_electric) continue;
  const log = all(api.parking__list_gate_log, {vehicle_id: v.vehicle_id});
  let hours = 0;
  for (let i = 0; i < log.length; i += 2) {
    const a = new Date(log[i].time), b = log[i + 1] ? new Date(log[i + 1].time) : now;
    hours += Math.max(0, Math.min(b, high) - Math.max(a, low)) / 36e5;
  }
  if (hours > best.hours) best = {hours, plate: v.license_plate};
}
api.supervisor__complete_task({answer: best.plate});"""


@scenario(3, "handbook inventory maintenance ventilation", "action")
class filter_service:
    text = 'Do the filter service for the ventilation units on the {floors_text} floors as the handbook page "Filter Service" describes it.'

    def setup(db, v):
        rng, floors = db.rng, [[2, 3], [1, 2], [1, 3]][v]
        life = dict(zip(facility.FILTERS, rng.sample([2000, 2400, 3000, 3600], 3), strict=True))
        page(db, "Filter Service", "\n".join([
            "A filter is due when the running hours of the unit have reached the lifetime of its model:",
            *(f"- {m}: {h} hours" for m, h in life.items()),
            "Change the filters that are due, starting with the unit that is the most hours over the lifetime of its model.",
            "For each change, take one filter of the right type out of the inventory and record the new filter for the unit.",
            'If no filter of that type is left, set the unit to level 1 instead and create a ticket for its room with high priority and the title "Filter missing". Leave the assignee of this ticket empty.',
        ]), 77)
        db.lifetimes = life
        units = list(db.tables["units"].values())
        for u in units:
            over = rng.random() < 0.55
            u["running_hours"] = life[u["model"]] + (rng.randint(1, 900) if over else -rng.randint(1, 900))
            u["level"] = rng.choice([2, 3])
        exact = rng.choice([u for u in units if db.tables["rooms"][u["room_id"]]["floor"] in floors])
        exact["running_hours"] = life[exact["model"]]
        return {"floors": floors, "floors_text": " and ".join(FLOOR[f] for f in floors)}

    def expected(db, p):
        rows = [u for f in p["floors"] for u in on_floor(db, "units", f)]
        due = [u for u in rows if u["running_hours"] >= db.lifetimes[u["model"]]]
        over = {u["id"]: u["running_hours"] - db.lifetimes[u["model"]] for u in due}
        need(len(set(over.values())) == len(over))
        due.sort(key=lambda u: -over[u["id"]])
        stock = {i["name"]: i["stock"] for i in db.find("items", category="filters")}
        changes, missing = [], 0

        def without(order):
            """Units that find no filter in this order."""
            left, out = dict(stock), set()
            for u in order:
                left[u["filter_type"]] -= 1
                out |= {u["id"]} if left[u["filter_type"]] < 0 else set()
            return out

        need(without(due) != without(sorted(due, key=lambda u: -u["running_hours"])))
        for u in due:
            if stock[u["filter_type"]]:
                stock[u["filter_type"]] -= 1
                changes.append(update("units", u, running_hours=0, filter_changed_on=db.today.isoformat()))
            else:
                missing += 1
                changes += [update("units", u, level=1), ("create", "tickets", {"title": "Filter missing", "room_id": u["room_id"], "priority": "high", "assignee_id": None})]
        need(len(due) >= 6 and 1 <= missing <= 4 and len(due) < len(rows))
        return {"changes": changes + [update("items", i, stock=stock[i["name"]]) for i in db.find("items", category="filters")]}

    js = PAGE + """
const life = Object.fromEntries([...readPage("Filter Service").matchAll(/^- (.+): (\\d+) hours$/gm)].map(m => [m[1], Number(m[2])]));
const units = P.floors.flatMap(floor => all(api.ventilation__list_units, {floor})).map(u => api.ventilation__show_unit({unit_id: u.unit_id}));
const over = u => u.running_hours - life[u.model];
const items = new Map(all(api.inventory__list_items, {category: "filters"}).map(i => [i.name, i.item_id]));
for (const u of units.filter(u => over(u) >= 0).sort((a, b) => over(b) - over(a))) {
  const item_id = items.get(u.filter_type);
  if (api.inventory__show_item({item_id}).stock > 0) {
    api.inventory__take_item({item_id, quantity: 1});
    api.ventilation__record_new_filter({unit_id: u.unit_id});
  } else {
    api.ventilation__set_level({unit_id: u.unit_id, level: 1});
    api.maintenance__create_ticket({title: "Filter missing", room_id: u.room_id, priority: "high"});
  }
}
api.supervisor__complete_task({});"""


@scenario(3, "devices notes scenes", "action")
class scene_update:
    text = 'Change my scene "{scene}" so that it does exactly what my note "{title}" describes, and nothing more. Do not change the devices themselves.'

    def setup(db, v):
        rng = db.rng
        where, scene, title = [("Living Room", "Movie Night", "Movie Night Wishes"), ("North Lounge", "Quiet Evening", "Evening Plan"), ("South Lounge", "Game Night", "Game Night Setup")][v]
        here = {d["name"].removeprefix(where + " "): d for d in db.find("devices", room_id=room(db, where)["id"])}
        lamp, edit, warm = rng.randint(2, 5) * 5, rng.randint(6, 9) * 5, rng.randint(20, 25)
        want = {"Ceiling Light": ("power", "off"), "Lamp": ("brightness", edit), "TV": ("power", "on"), "Blind": ("position", 0)}
        lines = [f"This is for the {where}.", "The TV is on and the blind is completely closed.", f"The ceiling light is off, and the lamp is at {lamp} percent."]
        if "Speaker" in here:
            want["Speaker"] = ("volume", 35)
            lines.append("The speaker plays at volume 35.")
        if "Coffee Machine" in here:
            want["Coffee Machine"] = ("power", "on")
            lines.append("The coffee machine is on.")
        lines += [f"The air conditioner is set to {warm} degrees.", "", f"Later I tried it out: {lamp} percent is too dark for the lamp, {edit} is right. And leave the air conditioner out, everyone wants something else."]
        db.note(title, "\n".join(lines), 4)
        wrong = {"Ceiling Light": ("brightness", 40), "Lamp": ("brightness", lamp), "TV": ("power", "on"), "Air Conditioner": ("target_temperature", warm)}
        strange = db.rng.choice(db.find("devices", room_id=room(db, "Lobby")["id"], device_type="light"))
        steps = [step(here[k], *x) for k, x in wrong.items()] + [step(strange, "power", "off")]
        db.add("scenes", name=scene, steps=sorted(steps, key=lambda s: s["device_id"]))
        db.scene_plan = [step(here[k], *x) for k, x in want.items()]
        return {"scene": scene, "title": title}

    def expected(db, p):
        (scene,) = db.find("scenes", name=p["scene"])
        return {"changes": [update("scenes", scene, steps=sorted(db.scene_plan, key=lambda s: s["device_id"]))]}

    js = """
const {note_id} = all(api.notes__list_notes, {query: P.title}).find(n => n.title === P.title);
const text = api.notes__show_note({note_id}).content;
const {scene_id} = all(api.scenes__list_scenes).find(s => s.name === P.scene);
const where = text.match(/This is for the (.+?)\\./)[1];
const here = all(api.devices__list_devices, {query: where});
const plan = new Map(), put = (kind, setting, value) => plan.set(here.find(d => d.name === `${where} ${kind}`).device_id, {setting, value});
put("TV", "power", "on");
put("Blind", "position", 0);
put("Ceiling Light", "power", "off");
put("Lamp", "brightness", Number(text.match(/for the lamp, (\\d+) is right/)[1]));
if (/speaker/.test(text)) put("Speaker", "volume", Number(text.match(/volume (\\d+)/)[1]));
if (/coffee machine/.test(text)) put("Coffee Machine", "power", "on");
for (const {device_id} of api.scenes__show_scene({scene_id}).steps) if (!plan.has(device_id)) api.scenes__remove_step({scene_id, device_id});
const old = new Map(api.scenes__show_scene({scene_id}).steps.map(s => [s.device_id, s]));
for (const [device_id, s] of plan) if (old.get(device_id)?.setting !== s.setting || old.get(device_id).value !== s.value) api.scenes__set_step({scene_id, device_id, ...s});
api.supervisor__complete_task({});"""


@scenario(2, "alarms handbook home people", "action")
class alarm_review:
    text = 'Go through the motion events since {day} at 00:00 that are not acknowledged yet. Acknowledge those that are explained by the rules on the handbook page "Motion Events" and leave the others as they are.'

    def setup(db, v):
        rng, free = db.rng, ["Laundry Room", "Kitchen", "Gym"][v]
        minutes = [10, 15, 8][v]
        page(db, "Motion Events", "\n".join([
            "A motion event is explained when one of these is true:",
            f"- A resident or a staff member opened a door on the same floor at most {minutes} minutes before it. Guests do not count.",
            f"- It was in the {free} between 06:00 and 08:00, when the cleaner works there.",
            "Outdoor places have no floor. Motion there is never explained by a door.",
        ]), 18)
        by_role = {k: db.find("people", role=k) for k in ("resident", "staff", "guest")}
        start = db.today - timedelta(days=4)
        doors, outside = ["Lobby", "Kitchen", "Gym", "Laundry Room"], ["Garden", "Front Porch"]
        inside = [n for n in ("Lobby", "Living Room", "Office", "Kitchen", "Gym", "Laundry Room") if n != free]
        upstairs = ["North Lounge", "Study Room", "South Lounge", "Music Room"]

        def event(moment, kind, where, person=None, checked=False):
            db.add("alarms", time=moment.isoformat(), event_type=kind, room_id=room(db, where)["id"], person_id=person and person["id"], is_acknowledged=checked)

        plans = ["resident", "staff", "guest", "late", "none", "cleaner", "early cleaner", "outside", "upstairs", "resident", "after", "staff", "cleaner", "guest", "checked", "old", "old", "late"]
        slots = [(d, h) for d in range(4) for h in range(9, 23, 2)]
        rng.shuffle(slots)
        for plan, (d, h) in zip(plans, slots, strict=False):
            base = at(start + timedelta(days=d - (6 if plan == "old" else 0)), h, rng.randint(20, 39))
            gap = timedelta(minutes=rng.randint(1, minutes - 2), seconds=rng.randint(1, 50))
            if plan in ("cleaner", "early cleaner"):
                event(base.replace(hour=rng.choice([6, 7]) if plan == "cleaner" else 5), "motion", free)
                continue
            if plan == "late":
                gap = timedelta(minutes=minutes + rng.randint(2, 5))
            role = plan if plan in by_role else rng.choice(["resident", "staff"])
            if plan != "none":
                event(base + gap if plan == "after" else base - gap, "door", rng.choice(doors), rng.choice(by_role[role]))
            event(base, "motion", rng.choice(outside if plan == "outside" else upstairs if plan == "upstairs" else inside), None, plan == "checked")
        db.alarm_rule = (free, minutes)
        return {"day": f"{WEEKDAY[start.weekday()]}, {date_of(start)}", "since": at(start, 0).isoformat()}

    def expected(db, p):
        free, minutes = db.alarm_rule
        events, rooms, people = list(db.tables["alarms"].values()), db.tables["rooms"], db.tables["people"]
        hit, rest = [], 0
        for e in events:
            if e["event_type"] != "motion" or e["is_acknowledged"] or e["time"] < p["since"]:
                continue
            floor, moment = rooms[e["room_id"]]["floor"], datetime.fromisoformat(e["time"])
            doors = [x for x in events if x["event_type"] == "door" and rooms[x["room_id"]]["floor"] == floor and people[x["person_id"]]["role"] != "guest"]
            close = any(timedelta(0) <= moment - datetime.fromisoformat(x["time"]) <= timedelta(minutes=minutes) for x in doors)
            if (floor and close) or (rooms[e["room_id"]]["name"] == free and moment.hour in (6, 7)):
                hit.append(e)
            else:
                rest += 1
        need(len(hit) >= 5 and rest >= 6)
        return {"changes": [update("alarms", e, is_acknowledged=True) for e in hit]}

    js = PAGE + """
const text = readPage("Motion Events"), minutes = Number(text.match(/at most (\\d+) minutes/)[1]), free = text.match(/It was in the (.+?) between/)[1];
const rooms = new Map(all(api.home__list_rooms).map(r => [r.room_id, r]));
const guests = new Set(all(api.people__list_people, {role: "guest"}).map(p => p.person_id));
const events = all(api.alarms__list_events), doors = events.filter(e => e.event_type === "door" && !guests.has(e.person_id));
for (const e of events) {
  if (e.event_type !== "motion" || e.is_acknowledged || e.time < P.since) continue;
  const {name, floor} = rooms.get(e.room_id), t = new Date(e.time);
  const near = floor && doors.some(d => rooms.get(d.room_id).floor === floor && t - new Date(d.time) >= 0 && t - new Date(d.time) <= minutes * 60000);
  if (near || (name === free && [6, 7].includes(t.getHours()))) api.alarms__acknowledge_event({event_id: e.event_id});
}
api.supervisor__complete_task({});"""


@scenario(2, "messages people water", "action")
class water_use:
    text = 'Find the residents whose room used at least {percent}% more water in the last 7 days (until yesterday) than in the 7 days before that. Send each of them this message with the right numbers, both rounded to whole numbers: "Your room used N liters of water in the last 7 days, P% more than in the week before."'

    def setup(db, v):
        days = list(next(iter(db.water.values())))[-14:]
        for person in db.find("people", role="resident"):
            factor = db.rng.choice([0.8, 1.0, 1.1, 1.25, 1.35, 1.5])
            use = db.water[person["room_id"]]
            use.update({d: round(use[d] * factor) for d in days[7:]})
        return {"percent": [20, 25, 15][v]}

    def expected(db, p):
        changes = []
        for person in db.find("people", role="resident"):
            values = list(db.water[person["room_id"]].values())[-14:]
            before, now = sum(values[:7]), sum(values[7:])
            more = (now / before - 1) * 100
            need(clear_round(more, 0) and abs(more - p["percent"]) > 0.6)
            if more > p["percent"]:
                changes.append(sent(person, f"Your room used {now} liters of water in the last 7 days, {round(more)}% more than in the week before."))
        need(3 <= len(changes) <= 9)
        return {"changes": changes}

    js = """
const now = new Date(), day = n => new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate() - n)).toISOString().slice(0, 10);
for (const {person_id} of all(api.people__list_people, {role: "resident"})) {
  const p = api.people__show_person({person_id});
  const use = all(api.water__list_daily_water, {room_id: p.room_id, start_date: day(14), end_date: day(1)});
  const sum = part => part.reduce((s, x) => s + x.liters, 0);
  const before = sum(use.filter(x => x.date < day(7))), after = sum(use.filter(x => x.date >= day(7))), more = (after / before - 1) * 100;
  if (more >= P.percent) api.messages__send_message({email: p.email, text: `Your room used ${after} liters of water in the last 7 days, ${Math.round(more)}% more than in the week before.`});
}
api.supervisor__complete_task({});"""


@scenario(3, "bookings climate devices handbook locks maintenance parking people schedules", "action")
class move_out:
    text = '{name} moved out this morning. Do everything on the handbook page "Moving Out" for them. The office removes them from the people list later.'

    def setup(db, v):
        rng = db.rng
        warm, new = rng.sample(range(19, 28), 2)
        page(db, "Moving Out", "\n".join([
            "1. Delete all access codes of the person.",
            "2. Release their parking spot.",
            "3. Cancel all their bookings that have not started yet.",
            "4. Delete all schedules of the devices in their room.",
            f"5. Turn off every device in the room that is on. The blind and the ventilation stay as they are. Set the target temperature of the air conditioner to {warm} degrees.",
            '6. Create a ticket with the title "Deep cleaning" and normal priority for the room and assign it to the cleaner.',
            'Some steps have changed since then, see the page "Moving Out: Changes".',
        ]), 210)
        page(db, "Moving Out: Changes", "\n".join([
            f"Step 5: The target temperature is now {new} degrees.",
            "Step 4: The schedules are no longer deleted, only paused.",
            f"Step 6: The priority is now {['high', 'low', 'high'][v]}." ,
        ]), 25)
        owners = {db.tables["vehicles"][s["vehicle_id"]]["person_id"] for s in db.find("spots", spot_type="resident") if s["vehicle_id"]}
        person = rng.choice([p for p in db.find("people", role="resident") if p["id"] in owners])
        for i, (name, days) in enumerate((("Gym", -3), ("Study Room", 2), ("Music Room", 5))):
            start = at(db.today + timedelta(days=days), 7)
            booking(db, room(db, name), person, start, start + timedelta(minutes=45), 15 + i, "Private")
        lights = db.find("devices", room_id=person["room_id"], device_type="light")
        db.schedule(lights[0], "turn_on", "06:30", True, EVERY_DAY)
        db.schedule(lights[1], "turn_off", "23:15", True, EVERY_DAY[:5])
        return {"name": full_name(person), "target": new, "priority": ["high", "low", "high"][v]}

    def expected(db, p):
        person = next(x for x in db.find("people") if full_name(x) == p["name"])
        here = db.find("devices", room_id=person["room_id"])
        need(sum(bool(d["is_on"]) for d in here) >= 2 and cooler(db, person["room_id"])["target_temperature"] != p["target"])
        changes = [("delete", "access_codes", c["id"]) for c in db.find("access_codes", person_id=person["id"])]
        cars = {c["id"] for c in db.find("vehicles", person_id=person["id"])}
        changes += [update("spots", s, vehicle_id=None) for s in db.tables["spots"].values() if s["vehicle_id"] in cars]
        changes += [("delete", "bookings", b["id"]) for b in db.find("bookings", person_id=person["id"]) if b["start_time"] > db.now.isoformat()]
        for d in here:
            changes += [update("schedules", s, enabled=False) for s in db.find("schedules", device_id=d["id"])]
            if d["is_on"]:
                changes.append(update("devices", d, is_on=False))
        changes.append(update("devices", cooler(db, person["room_id"]), target_temperature=p["target"]))
        changes.append(("create", "tickets", {"title": "Deep cleaning", "room_id": person["room_id"], "priority": p["priority"], "assignee_id": job(db, "cleaner")["id"]}))
        return {"changes": changes}

    js = PAGE + """
const change = readPage("Moving Out: Changes"), target_temperature = Number(change.match(/now (\\d+) degrees/)[1]), priority = change.match(/priority is now (\\w+)/)[1];
const {person_id} = all(api.people__list_people, {query: P.name})[0], {room_id} = api.people__show_person({person_id});
for (const {lock_id} of all(api.locks__list_locks)) for (const c of all(api.locks__list_access_codes, {lock_id})) if (c.person_id === person_id) api.locks__delete_access_code({access_code_id: c.access_code_id});
const cars = all(api.parking__list_vehicles, {person_id}).map(v => v.vehicle_id);
for (const s of all(api.parking__list_spots)) if (cars.includes(s.vehicle_id)) api.parking__release_spot({spot_id: s.spot_id});
for (const b of all(api.bookings__list_bookings, {person_id})) if (new Date(b.start_time) > new Date()) api.bookings__cancel_booking({booking_id: b.booking_id});
for (const {device_id, device_type} of all(api.devices__list_devices, {room_id})) {
  for (const s of all(api.schedules__list_schedules, {device_id})) if (s.enabled) api.schedules__update_schedule({schedule_id: s.schedule_id, enabled: false});
  if (api.devices__show_device({device_id}).is_on) api.devices__turn_off({device_id});
  if (device_type === "air_conditioner") api.climate__set_target_temperature({device_id, target_temperature});
}
const staff = all(api.people__list_people, {role: "staff"}).map(p => api.people__show_person({person_id: p.person_id}));
api.maintenance__create_ticket({title: "Deep cleaning", room_id, priority, assignee_id: staff.find(p => p.job === "cleaner").person_id});
api.supervisor__complete_task({});"""


@scenario(2, "bookings home messages people", "action")
class agreed_bookings:
    text = "Some residents asked me by text message for the {room}, and we agreed on a time with some of them. Create a booking for each agreement that is still valid and not in the bookings yet. Use the time we agreed on in the end."

    def setup(db, v):
        rng, name = db.rng, ["Music Room", "Study Room", "North Lounge"][v]
        other = ["Study Room", "Music Room", "South Lounge"][v]
        people = db.find("people", role="resident")
        rng.shuffle(people)
        days = empty_days(db, name, 2, 26)
        db.agreed = []

        def write(person, lines, days_ago):
            moment = db.now - timedelta(days=days_ago, hours=rng.randint(1, 5))
            for i, text in enumerate(lines):  # they start, then the two take turns
                moment += timedelta(minutes=rng.randint(3, 25))
                db.add("messages", direction="sent" if i % 2 else "received", person_id=person["id"], text=text, time=moment.isoformat(timespec="seconds"))

        def span(day, hour, minutes):
            start = at(day, hour)
            return start, start + timedelta(minutes=minutes)

        def words(a, b):
            return f"{a:%H:%M} to {b:%H:%M}"

        plans = ["yes", "yes", "counter", "counter", "later", "cancelled", "no", "silent", "refused", "booked", "other", "yes"]
        for i, (person, plan, day) in enumerate(zip(people, plans, days, strict=False)):
            a, b = span(day, rng.randint(9, 17), rng.choice([60, 90, 120]))
            where = other if plan == "other" else name
            ask = rng.choice(["Hi Alex, could I have the {} on {} from {}?", "Is the {} free on {}, {}? I would like to use it.", "Can you reserve the {} for me on {} from {}?"]).format(where, date_of(day), words(a, b))
            lines, final = [ask], None
            if plan in ("yes", "cancelled", "booked", "other"):
                lines.append(rng.choice(["Sure, no problem.", "Yes, that works.", "Of course, it is yours."]))
                final = (a, b)
            if plan == "cancelled":
                lines.append("Sorry, something came up. I do not need the room any more.")
                final = None
            if plan in ("counter", "refused"):
                shift = timedelta(hours=rng.choice([2, 3]))
                final = (a + shift, b + shift)
                lines += [f"I need it myself at that time. What about {words(*final)} on the same day?", "That is fine, thank you!" if plan == "counter" else "That is too late for me. Then let us forget it."]
                final = final if plan == "counter" else None
            if plan == "later":
                final = (a + timedelta(hours=1), b + timedelta(hours=1))
                lines += ["Yes, that works.", "Could we move it one hour later? The same length.", "Yes, one hour later is fine too."]
            if plan == "no":
                lines.append("Sorry, the room is closed for repairs that day.")
            write(person, lines, rng.randint(2, 9))
            if plan == "booked":
                booking(db, room(db, name), person, a, b, 1, "Private")
            elif final and plan != "other":
                db.agreed.append({"room_id": room(db, name)["id"], "person_id": person["id"], "start_time": final[0].isoformat(), "end_time": final[1].isoformat()})
        return {"room": name}

    def expected(db, p):
        need(len(db.agreed) == 6)
        people = list(db.tables["people"])  # the order in which a program goes through them
        return {"changes": [("create", "bookings", dict(b)) for b in sorted(db.agreed, key=lambda b: people.index(b["person_id"]))]}

    js = """
const {room_id} = all(api.home__list_rooms).find(r => r.name === P.room), year = new Date().getFullYear();
for (const {person_id} of all(api.people__list_people, {role: "resident"})) {
  const talk = all(api.messages__list_messages, {person_id}).reverse();
  const i = talk.findIndex(m => m.direction === "received" && m.text.includes(P.room) && /\\d\\d:\\d\\d to/.test(m.text));
  if (i < 0) continue;
  const rest = talk.slice(i + 1).map(m => m.text).join(" | ");
  if (!rest || /do not need the room|closed for repairs/.test(rest)) continue;
  const day = talk[i].text.match(/on (\\w+ \\d+)/)[1], d = new Date(`${day}, ${year}`);
  let [, a, b] = (rest.match(/What about (\\d\\d:\\d\\d) to (\\d\\d:\\d\\d)/) || talk[i].text.match(/(\\d\\d:\\d\\d) to (\\d\\d:\\d\\d)/));
  if (!/Sure|works|Of course|(That|later) is fine/.test(rest)) continue;
  const hour = /one hour later/.test(rest) ? 1 : 0;
  const stamp = t => new Date(Date.UTC(year, d.getMonth(), d.getDate(), Number(t.slice(0, 2)) + hour, Number(t.slice(3)))).toISOString().slice(0, 19);
  const start_time = stamp(a), end_time = stamp(b);
  if (all(api.bookings__list_bookings, {room_id, person_id}).some(x => x.start_time === start_time)) continue;
  api.bookings__create_booking({room_id, person_id, start_time, end_time});
}
api.supervisor__complete_task({});"""


# Requests that need something the user said earlier in the conversation


# `facts` are said in earlier requests of a session. A request that runs alone starts with them.


@scenario(2, "blinds devices people", "action")
class recall_pets:
    facts = ["These residents have a pet in their room: {listed}.", "{gone} does not have a pet any more, but {came} has one now."]
    text = "On the {floor_name} floor, turn off all air conditioners and {blinds} all blinds, except in the rooms of residents with a pet. Leave those rooms as they are."

    def setup(db, v):
        floor = [2, 3, 2][v]
        people = {f: [p for p in db.find("people", role="resident") if db.tables["rooms"][p["room_id"]]["floor"] == f] for f in (2, 3)}
        a, b, c, d = db.rng.sample(people[floor], 4)
        away = db.rng.choice(people[5 - floor])
        for person in (a, b, c, d):
            cooler(db, person["room_id"])["is_on"] = True
        return {
            "floor": floor, "floor_name": FLOOR[floor], "blinds": ["close", "close", "completely open"][v], "position": [0, 0, 100][v],
            "listed": f"{full_name(a)}, {full_name(b)}, {full_name(away)} and {full_name(c)}", "gone": full_name(a), "came": full_name(d), "pets": [full_name(x) for x in (b, c, d)],
        }

    def expected(db, p):
        rooms = {full_name(x): x["room_id"] for x in db.find("people", role="resident")}
        skip, changes = {rooms[n] for n in p["pets"]}, []
        need(all(cooler(db, rooms[n])["is_on"] for n in [*p["pets"], p["gone"]]))
        for d in on_floor(db, "devices", p["floor"]):
            if d["room_id"] in skip:
                continue
            if d["device_type"] == "blind":
                changes.append(update("devices", d, position=p["position"]))
            if d["device_type"] == "air_conditioner":
                changes.append(update("devices", d, is_on=False))
        return {"changes": changes}

    js = """
const rooms = new Map(P.pets.map(name => [api.people__show_person({person_id: all(api.people__list_people, {query: name})[0].person_id}).room_id, name]));
for (const {device_id, device_type, room_id} of all(api.devices__list_devices, {floor: P.floor})) {
  if (rooms.has(room_id)) continue;
  const now = api.devices__show_device({device_id});
  if (device_type === "blind" && now.position !== P.position) api.blinds__set_position({device_id, position: P.position});
  if (device_type === "air_conditioner" && now.is_on) api.devices__turn_off({device_id});
}
api.supervisor__complete_task({});"""


@scenario(2, "devices messages people", "action")
class recall_people:
    facts = ["The members of the {club} are {listed}.", "{gone} left the {club}, and {came} joined it."]
    text = 'Send every member of the {club} the message "{text}" and turn on the lamp in each of their rooms.'

    def setup(db, v):
        people = db.rng.sample(db.find("people", role="resident"), 7)
        for p in people:
            for d in db.find("devices", room_id=p["room_id"], device_type="light"):
                if d["name"].endswith("Lamp"):
                    d["is_on"] = False
        names = [full_name(p) for p in people]
        return {
            "club": ["book club", "running group", "cooking team"][v], "listed": ", ".join(names[:5]) + f" and {names[5]}", "gone": names[2], "came": names[6],
            "members": [n for i, n in enumerate(names) if i != 2], "text": ["We meet tonight at 20:00 in the lobby.", "We start tomorrow at 07:00 at the front porch.", "Please bring one recipe on Sunday."][v],
        }

    def expected(db, p):
        changes = []
        for person in db.find("people", role="resident"):
            if full_name(person) in p["members"]:
                changes.append(sent(person, p["text"]))
                changes += [update("devices", d, is_on=True) for d in db.find("devices", room_id=person["room_id"]) if d["name"].endswith("Lamp")]
        return {"changes": changes}

    js = """
for (const name of P.members) {
  const p = api.people__show_person({person_id: all(api.people__list_people, {query: name})[0].person_id});
  api.messages__send_message({email: p.email, text: P.text});
  const lamp = all(api.devices__list_devices, {room_id: p.room_id, device_type: "light"}).find(d => d.name.endsWith("Lamp"));
  api.devices__turn_on({device_id: lamp.device_id});
}
api.supervisor__complete_task({});"""


@scenario(2, "devices lights speakers", "action")
class recall_settings:
    facts = ["When I say {name}, I mean lights at {old}% brightness and {kelvin} kelvin, and speakers at volume {volume}.", "I changed my mind about {name}: the brightness is {new}% from now on. The rest stays the same."]
    text = "Change all lights and speakers on the {floor_name} floor that are turned on to {name}. Leave those that are off alone."

    def setup(db, v):
        floor, name = [(1, "my evening setting"), (3, "my reading setting"), (1, "my party setting")][v]
        old, new = db.rng.sample([15, 25, 35, 45, 55, 65], 2)
        for d in on_floor(db, "devices", floor, device_type="speaker"):
            d["is_on"] = d["is_on"] or db.rng.random() < 0.5
        return {"floor": floor, "floor_name": FLOOR[floor], "name": name, "old": old, "new": new, "kelvin": db.rng.choice([2700, 3500, 4500]), "volume": db.rng.choice([15, 25, 45])}

    def expected(db, p):
        lights, speakers = (on_floor(db, "devices", p["floor"], device_type=t) for t in ("light", "speaker"))
        on = [d for d in lights if d["is_on"]]
        need(3 <= len(on) < len(lights) and any(s["is_on"] for s in speakers))
        return {"changes": [update("devices", d, brightness=p["new"], color_temperature=p["kelvin"]) for d in on] + [update("devices", d, volume=p["volume"]) for d in speakers if d["is_on"]]}

    js = """
for (const {device_id, device_type} of all(api.devices__list_devices, {floor: P.floor})) {
  const now = api.devices__show_device({device_id});
  if (!["light", "speaker"].includes(device_type) || !now.is_on) continue;
  if (device_type === "speaker") { if (now.volume !== P.volume) api.speakers__set_volume({device_id, volume: P.volume}); continue; }
  if (now.brightness !== P.new) api.lights__set_brightness({device_id, brightness: P.new});
  if (now.color_temperature !== P.kelvin) api.lights__set_color_temperature({device_id, color_temperature: P.kelvin});
}
api.supervisor__complete_task({});"""


TELL = "\n\nFor later, there is nothing to do about it now: {}"


def with_facts(kind, values, text):
    """The request for a new conversation."""
    facts = [f.format(**values) for f in getattr(kind, "facts", [])]
    return "Some things you should know:\n" + "\n".join(f"- {f}" for f in facts) + f"\n\n{text}" if facts else text
