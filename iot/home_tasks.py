"""Four everyday requests with one variant each. They bring the single tasks to 100."""

from datetime import datetime, timedelta

from .facility import COMMON, booking, room
from .facility_tasks import at, empty_days
from .scenarios import need, on_floor, scenario, top, update


@scenario(2, "blinds devices locks", "action", variants=1)
class good_night:
    text = "I am going to bed. Lock all doors that are not locked, and on the first floor turn off all lights, TVs and speakers and close all blinds completely."

    def setup(db, v):
        return {"floor": 1}

    def expected(db, p):
        doors = db.find("locks", is_locked=False)
        here = on_floor(db, "devices", p["floor"])
        on = [d for d in here if d["is_on"] and d["device_type"] in ("light", "tv", "speaker")]
        blinds = [d for d in here if d["device_type"] == "blind" and d["position"]]
        need(2 <= len(doors) < 5 and len(on) >= 6 and len({d["device_type"] for d in on}) == 3 and len(blinds) >= 3)
        need(any(d["is_on"] and d not in on for d in here))
        return {"changes": [update("locks", x, is_locked=True) for x in doors] + [update("devices", d, is_on=False) for d in on] + [update("devices", d, position=0) for d in blinds]}

    js = """
for (const x of all(api.locks__list_locks)) if (!x.is_locked) api.locks__lock_door({lock_id: x.lock_id});
for (const {device_id, device_type} of all(api.devices__list_devices, {floor: P.floor})) {
  if (device_type === "blind" && api.devices__show_device({device_id}).position) api.blinds__set_position({device_id, position: 0});
  if (["light", "tv", "speaker"].includes(device_type) && api.devices__show_device({device_id}).is_on) api.devices__turn_off({device_id});
}
api.supervisor__complete_task({});"""


@scenario(2, "climate devices sensors", "action", variants=1)
class warm_rooms:
    text = "In every room on the third floor where the temperature is above {limit} degrees right now, turn on the air conditioner and set it to {target} degrees."

    def setup(db, v):
        return {"floor": 3, "limit": 24, "target": 22}

    def expected(db, p):
        here = on_floor(db, "sensors", p["floor"], sensor_type="temperature")
        warm = {s["room_id"] for s in here if s["value"] > p["limit"]}
        hit = [d for d in db.find("devices", device_type="air_conditioner") if d["room_id"] in warm]
        need(3 <= len(hit) < len(here) and len({d["is_on"] for d in hit}) == 2 and all(d["target_temperature"] != p["target"] for d in hit))
        need(any(s["value"] > p["limit"] for s in on_floor(db, "sensors", 2, sensor_type="temperature")))
        return {"changes": [update("devices", d, is_on=True, target_temperature=p["target"]) for d in hit]}

    js = """
for (const {sensor_id, room_id} of all(api.sensors__list_sensors, {floor: P.floor, sensor_type: "temperature"})) {
  if (api.sensors__show_sensor({sensor_id}).value <= P.limit) continue;
  const [{device_id}] = api.devices__list_devices({room_id, device_type: "air_conditioner"});
  if (!api.devices__show_device({device_id}).is_on) api.devices__turn_on({device_id});
  api.climate__set_target_temperature({device_id, target_temperature: P.target});
}
api.supervisor__complete_task({});"""


@scenario(2, "messages people sensors", "action", variants=1)
class rain_notice:
    text = 'It is going to rain soon. Send the message "{text}" to every resident who has an open window in their room, only once to each person.'

    def setup(db, v):
        return {"text": "It will rain soon. Please close your window."}

    def expected(db, p):
        opened = [s["room_id"] for s in db.find("sensors", sensor_type="window", value="open")]
        told = [x for x in db.find("people", role="resident") if x["room_id"] in opened]
        need(3 <= len(told) < 10 and any(opened.count(x["room_id"]) == 2 for x in told))
        return {"changes": [("create", "messages", {"direction": "sent", "person_id": x["id"], "text": p["text"]}) for x in told]}

    js = """
const open = [];
for (const {sensor_id} of all(api.sensors__list_sensors, {sensor_type: "window"})) {
  const s = api.sensors__show_sensor({sensor_id});
  if (s.value === "open") open.push(s.room_id);
}
const homes = new Map(all(api.people__list_people, {role: "resident"}).map(p => api.people__show_person({person_id: p.person_id})).map(p => [p.room_id, p.email]));
for (const room_id of new Set(open)) if (homes.has(room_id)) api.messages__send_message({email: homes.get(room_id), text: P.text});
api.supervisor__complete_task({});"""


@scenario(1, "bookings home", "question", variants=1)
class busiest_room:
    text = "Which common room is booked for the most hours in total in the 7 days that start tomorrow? Give the room name."

    def setup(db, v):
        # One room leads in the period. Others lead by number, before it, or after it.
        rooms = db.rng.sample(COMMON, 4)
        people = db.find("people", role="resident")
        for name, days, count, minutes in zip(rooms, ((1, 8), (1, 8), (-9, 1), (8, 15)), (2, 5, 5, 6), (300, 60, 300, 300), strict=True):
            for day in empty_days(db, name, *days)[:count]:
                start = at(day, db.rng.randint(9, 15))
                booking(db, room(db, name), db.rng.choice(people), start, start + timedelta(minutes=minutes), 20)
        return {"days": 7}

    def expected(db, p):
        first, last = (db.today + timedelta(days=n) for n in (1, p["days"]))
        names = {k: r["name"] for k, r in db.tables["rooms"].items()}

        def hours(rows, size=lambda b: (db_time(b["end_time"]) - db_time(b["start_time"])).total_seconds() / 3600):
            sums = dict.fromkeys(COMMON, 0)
            for b in rows:
                sums[names[b["room_id"]]] += size(b)
            return sums

        rows = list(db.tables["bookings"].values())
        inside = [b for b in rows if first.isoformat() <= b["start_time"][:10] <= last.isoformat()]
        answer = top(hours(inside), 0.5)
        most = hours(inside, lambda b: 1)
        future = hours([b for b in rows if b["start_time"][:10] >= first.isoformat()])
        need(most[answer] < max(most.values()) and future[answer] < max(future.values()))
        past = hours([b for b in rows if b["start_time"][:10] <= last.isoformat()])
        need(past[answer] < max(past.values()))
        return {"answer": answer}

    js = """
const now = new Date(), day = n => new Date(now.getFullYear(), now.getMonth(), now.getDate() + n);
const hours = new Map();
for (const b of all(api.bookings__list_bookings)) {
  const start = new Date(b.start_time);
  if (start < day(1)) continue;
  if (start >= day(P.days + 1)) continue;
  hours.set(b.room_id, (hours.get(b.room_id) || 0) + (new Date(b.end_time) - start));
}
const [room_id] = [...hours].sort((a, b) => b[1] - a[1])[0];
api.supervisor__complete_task({answer: all(api.home__list_rooms).find(r => r.room_id === room_id).name});"""


def db_time(text):
    return datetime.fromisoformat(text)
