"""Every function an agent can call. The documentation is generated from this file."""

import inspect
import typing
from datetime import date, datetime, timedelta

from .data import EVERY_DAY

SERVICES = {
    "supervisor": "The person who gave the task. Show their profile and report that the task is complete.",
    "home": "Rooms and floors of the building.",
    "people": "Residents, staff and guests, with their rooms and contact details.",
    "devices": "All controllable devices: lights, air conditioners, heaters, blinds, speakers and appliances. Search them, show their state, turn them on or off.",
    "lights": "Brightness and color of lights.",
    "climate": "Target temperature, mode and fan speed of air conditioners and heaters.",
    "blinds": "Position of window blinds.",
    "speakers": "Volume of speakers.",
    "sensors": "Temperature, humidity, CO2, motion and window sensors, with their current values, batteries and hourly history.",
    "energy": "Daily energy use of each device and electricity prices.",
    "locks": "Door locks and the access codes that open them.",
    "schedules": "Schedules that turn a device on or off at a set time.",
    "notes": "The supervisor's notes.",
    "messages": "Text messages between the supervisor and other people.",
}
DEVICE_TYPES = ("light", "air_conditioner", "heater", "blind", "speaker", "tv", "coffee_machine", "washing_machine", "dehumidifier")
SENSOR_TYPES = ("temperature", "humidity", "co2", "motion", "window")
TYPES = {int: "integer", float: "number", str: "string", bool: "boolean", list: "list of strings"}
API = {}
PAGE = {
    "page_index": "Page number, starting from 0.",
    "page_limit": "Results per page, from 1 to 20.",
}


class Refused(ValueError):
    """The call was wrong. The agent sees the reason."""


def api(service, description, returns, write=False, /, **params):
    def register(fn):
        spec = {}
        for name, p in list(inspect.signature(fn).parameters.items())[1:]:
            kind = p.annotation
            if typing.get_args(kind):
                kind = typing.get_args(kind)[0]
            spec[name] = {
                "type": kind, "required": p.default is p.empty,
                "default": None if p.default is p.empty else p.default,
                "description": {**PAGE, **params}[name],
            }
        API[f"{service}__{fn.__name__}"] = {"fn": fn, "description": description, "params": spec, "returns": returns, "write": write}
        return fn

    return register


def call(db, name, args):
    if name not in API:
        raise Refused(f"No function named {name}.")
    spec = API[name]["params"]
    if unknown := args.keys() - spec.keys():
        raise Refused(f"Unknown parameters {sorted(unknown)}. Parameters: {sorted(spec)}.")
    clean = {}
    for key, p in spec.items():
        value = args.get(key)
        if value is None:
            if p["required"]:
                raise Refused(f"Missing parameter {key}.")
            continue
        kind = p["type"]
        if kind in (int, float) and isinstance(value, (int, float)) and not isinstance(value, bool):
            if kind is int and value != int(value):
                raise Refused(f"{key} must be an integer.")
            value = kind(value)
        elif kind is not typing.Any and type(value) is not kind:
            raise Refused(f"{key} must be of type {TYPES[kind]}.")
        clean[key] = value
    if "page_index" in spec:
        index, limit = clean.pop("page_index", 0), clean.pop("page_limit", 5)
        if index < 0 or not 1 <= limit <= 20:
            raise Refused("page_index must be 0 or more and page_limit from 1 to 20.")
        rows = API[name]["fn"](db, **clean)
        return rows[index * limit : (index + 1) * limit]
    return API[name]["fn"](db, **clean)


def document(name):
    row = API[name]
    lines = [row["description"]]
    if row["params"]:
        lines.append("Parameters:")
    for key, p in row["params"].items():
        need = "required" if p["required"] else f"default {p['default']!r}".replace("None", "null")
        kind = TYPES.get(p["type"], "string or number")
        lines.append(f"- {key} ({kind}, {need}): {p['description']}")
    lines.append("Returns: " + row["returns"])
    return "\n".join(lines)


# Helpers


def get(db, table, key, what):
    if key not in db.tables[table]:
        raise Refused(f"No {what} with ID {key}.")
    return db.tables[table][key]


def one_of(value, allowed, name):
    if value is not None and value not in allowed:
        raise Refused(f"{name} must be one of {', '.join(map(str, allowed))}.")


def between(value, low, high, name):
    if not low <= value <= high:
        raise Refused(f"{name} must be from {low} to {high}.")


def when(text, name, kind=datetime):
    try:
        return kind.fromisoformat(text)
    except ValueError:
        example = "2026-01-31" if kind is date else "2026-01-31T09:00:00"
        raise Refused(f"{name} must look like {example}.") from None


def place(db, row):
    room = db.tables["rooms"][row["room_id"]]
    return {"room_id": room["id"], "room_name": room["name"], "floor": room["floor"]}


def located(db, rows, room_id, floor):
    if room_id is not None:
        get(db, "rooms", room_id, "room")
    where = db.tables["rooms"]
    return [r for r in rows if (room_id is None or r["room_id"] == room_id) and (floor is None or where[r["room_id"]]["floor"] == floor)]


def named(row, key):
    """Rows leave with a telling ID name, e.g. device_id."""
    return {key: row["id"], **{k: v for k, v in row.items() if k != "id"}}


def typed_device(db, device_id, *types):
    row = get(db, "devices", device_id, "device")
    if row["device_type"] not in types:
        raise Refused(f"{row['name']} is a {row['device_type']}, not a {' or '.join(types)}.")
    return row


DONE = '{"message": "string"}'


def done(text):
    return {"message": text}


# supervisor


@api("supervisor", "Show the supervisor's name, email and phone number.", '{"first_name": "string", "last_name": "string", "email": "string", "phone_number": "string"}')
def show_profile(db):
    from .data import OWNER

    return dict(OWNER)


@api(
    "supervisor", "Report that the task is finished. Call it once, at the very end.", DONE,
    answer="Only for tasks that ask a question, e.g. 'How many lights are on?'. Keep it short: a number, yes or no, or a name. If the task is not a question, e.g. 'Turn off the TV.', answer must be left out.",
    summary="Optional. One sentence about what you did. It is not checked.",
    status="success, or fail if the task cannot be done.",
)
def complete_task(db, answer: typing.Any = None, summary: str = "", status: str = "success"):
    one_of(status, ("success", "fail"), "status")
    if db.finished:
        raise Refused("The task was already completed.")
    if not (answer is None or isinstance(answer, (str, int, float))):
        raise Refused("answer must be a string or a number.")
    db.finished = {"answer": answer, "summary": summary, "status": status}
    return done("Task completed.")


# home and people


@api("home", "List rooms.", '[{"room_id": 1, "name": "string", "floor": 1 or null for outdoor places, "is_outdoor": true}]', floor="Only rooms on this floor.")
def list_rooms(db, floor: int = None, page_index: int = 0, page_limit: int = 5):
    return [named(r, "room_id") for r in db.tables["rooms"].values() if floor is None or r["floor"] == floor]


@api("people", "List people.", '[{"person_id": 1, "first_name": "string", "last_name": "string", "role": "string"}]', role="resident, staff or guest.", query="Only people whose full name contains this text.")
def list_people(db, role: str = None, query: str = "", page_index: int = 0, page_limit: int = 5):
    one_of(role, ("resident", "staff", "guest"), "role")
    return [
        {"person_id": p["id"], **{k: p[k] for k in ("first_name", "last_name", "role")}}
        for p in db.tables["people"].values()
        if (role is None or p["role"] == role) and query.lower() in f"{p['first_name']} {p['last_name']}".lower()
    ]


@api("people", "Show one person with room, job and email.", '{"person_id": 1, "first_name": "string", "last_name": "string", "role": "string", "job": "string or null", "room_id": 1 or null, "email": "string"}', person_id="ID of the person.")
def show_person(db, person_id: int):
    return named(get(db, "people", person_id, "person"), "person_id")


# devices


@api(
    "devices", "List devices. The list has no state, see devices__show_device for that.",
    '[{"device_id": 1, "name": "string", "device_type": "string", "room_id": 1, "room_name": "string", "floor": 1 or null}]',
    device_type="One of " + ", ".join(DEVICE_TYPES) + ".", room_id="Only devices in this room.", floor="Only devices on this floor.", query="Only devices whose name contains this text.",
)
def list_devices(db, device_type: str = None, room_id: int = None, floor: int = None, query: str = "", page_index: int = 0, page_limit: int = 5):
    one_of(device_type, DEVICE_TYPES, "device_type")
    rows = located(db, db.tables["devices"].values(), room_id, floor)
    return [
        {"device_id": d["id"], "name": d["name"], "device_type": d["device_type"], **place(db, d)}
        for d in rows if (device_type is None or d["device_type"] == device_type) and query.lower() in d["name"].lower()
    ]


@api(
    "devices", "Show one device with its current state.",
    '{"device_id": 1, "name": "string", "device_type": "string", "room_id": 1, "room_name": "string", "floor": 1 or null, "is_on": true or null for blinds, '
    'and for lights: "brightness": 1-100, "color_temperature": kelvin; air conditioners: "mode": "string", "target_temperature": celsius, "fan_speed": "string"; '
    'heaters: "target_temperature": celsius; speakers: "volume": 0-100; blinds: "position": 0 closed to 100 open}',
    device_id="ID of the device.",
)
def show_device(db, device_id: int):
    row = get(db, "devices", device_id, "device")
    return {**named(row, "device_id"), **place(db, row)}


def switch(db, device_id, on):
    row = get(db, "devices", device_id, "device")
    if row["device_type"] == "blind":
        raise Refused("Blinds cannot be turned on or off. Use blinds__set_position.")
    row["is_on"] = on
    return done(f"{row['name']} is {'on' if on else 'off'}.")


@api("devices", "Turn a device on.", DONE, True, device_id="ID of the device.")
def turn_on(db, device_id: int):
    return switch(db, device_id, True)


@api("devices", "Turn a device off.", DONE, True, device_id="ID of the device.")
def turn_off(db, device_id: int):
    return switch(db, device_id, False)


@api("devices", "Change the name of a device.", DONE, True, device_id="ID of the device.", name="New name.")
def rename_device(db, device_id: int, name: str):
    get(db, "devices", device_id, "device")["name"] = name
    return done("Renamed.")


@api("lights", "Set the brightness of a light. This does not turn it on or off.", DONE, True, device_id="ID of the light.", brightness="From 1 to 100 percent.")
def set_brightness(db, device_id: int, brightness: int):
    between(brightness, 1, 100, "brightness")
    typed_device(db, device_id, "light")["brightness"] = brightness
    return done(f"Brightness set to {brightness}.")


@api("lights", "Set the color temperature of a light.", DONE, True, device_id="ID of the light.", color_temperature="From 2700 (warm) to 6500 (cool) kelvin.")
def set_color_temperature(db, device_id: int, color_temperature: int):
    between(color_temperature, 2700, 6500, "color_temperature")
    typed_device(db, device_id, "light")["color_temperature"] = color_temperature
    return done("Color temperature set.")


@api("climate", "Set the target temperature of an air conditioner or heater. This does not turn it on or off.", DONE, True, device_id="ID of the device.", target_temperature="From 16 to 30 degrees celsius.")
def set_target_temperature(db, device_id: int, target_temperature: float):
    between(target_temperature, 16, 30, "target_temperature")
    typed_device(db, device_id, "air_conditioner", "heater")["target_temperature"] = target_temperature
    return done(f"Target temperature set to {target_temperature:g}.")


@api("climate", "Set the mode of an air conditioner.", DONE, True, device_id="ID of the air conditioner.", mode="cool, dry or fan.")
def set_mode(db, device_id: int, mode: str):
    one_of(mode, ("cool", "dry", "fan"), "mode")
    typed_device(db, device_id, "air_conditioner")["mode"] = mode
    return done("Mode set.")


@api("climate", "Set the fan speed of an air conditioner.", DONE, True, device_id="ID of the air conditioner.", fan_speed="low, medium or high.")
def set_fan_speed(db, device_id: int, fan_speed: str):
    one_of(fan_speed, ("low", "medium", "high"), "fan_speed")
    typed_device(db, device_id, "air_conditioner")["fan_speed"] = fan_speed
    return done("Fan speed set.")


@api("blinds", "Move a blind.", DONE, True, device_id="ID of the blind.", position="From 0 (closed) to 100 (open).")
def set_position(db, device_id: int, position: int):
    between(position, 0, 100, "position")
    typed_device(db, device_id, "blind")["position"] = position
    return done("Position set.")


@api("speakers", "Set the volume of a speaker.", DONE, True, device_id="ID of the speaker.", volume="From 0 to 100.")
def set_volume(db, device_id: int, volume: int):
    between(volume, 0, 100, "volume")
    typed_device(db, device_id, "speaker")["volume"] = volume
    return done("Volume set.")


# sensors and energy


@api(
    "sensors", "List sensors. The list has no values, see sensors__show_sensor for that.",
    '[{"sensor_id": 1, "name": "string", "sensor_type": "string", "room_id": 1, "room_name": "string", "floor": 1 or null}]',
    sensor_type="One of " + ", ".join(SENSOR_TYPES) + ".", room_id="Only sensors in this room.", floor="Only sensors on this floor.",
)
def list_sensors(db, sensor_type: str = None, room_id: int = None, floor: int = None, page_index: int = 0, page_limit: int = 5):
    one_of(sensor_type, SENSOR_TYPES, "sensor_type")
    return [
        {"sensor_id": s["id"], "name": s["name"], "sensor_type": s["sensor_type"], **place(db, s)}
        for s in located(db, db.tables["sensors"].values(), room_id, floor) if sensor_type is None or s["sensor_type"] == sensor_type
    ]


@api(
    "sensors", "Show one sensor with its current value, battery and contact person.",
    '{"sensor_id": 1, "name": "string", "sensor_type": "string", "room_id": 1, "room_name": "string", "floor": 1 or null, "value": number, or "open"/"closed" for windows, or "detected"/"clear" for motion, "unit": "string or null", "battery": percent, "contact_person_id": 1}',
    sensor_id="ID of the sensor.",
)
def show_sensor(db, sensor_id: int):
    row = get(db, "sensors", sensor_id, "sensor")
    return {**named(row, "sensor_id"), **place(db, row)}


@api(
    "sensors", "List the hourly history of a temperature, humidity or CO2 sensor, oldest first. History starts on the first day of last month.",
    '[{"time": "2026-01-31T09:00:00", "value": 1.0}]',
    sensor_id="ID of the sensor.", start_time="First moment to include, e.g. 2026-01-31T09:00:00.", end_time="Last moment to include.",
)
def list_readings(db, sensor_id: int, start_time: str = None, end_time: str = None, page_index: int = 0, page_limit: int = 5):
    row = get(db, "sensors", sensor_id, "sensor")
    if sensor_id not in db.readings:
        raise Refused(f"{row['name']} keeps no history.")
    start = when(start_time, "start_time") if start_time else datetime.min
    end = when(end_time, "end_time") if end_time else datetime.max
    if start.tzinfo or end.tzinfo:
        raise Refused("Leave the time zone out, e.g. 2026-01-31T09:00:00.")
    rows = ((db.first_hour + timedelta(hours=i), v) for i, v in enumerate(db.readings[sensor_id]))
    return [{"time": t.isoformat(), "value": v} for t, v in rows if start <= t <= end]


@api(
    "energy", "List the energy a device used on each day, oldest first. History starts on the first day of last month and includes today so far.",
    '[{"date": "2026-01-31", "kwh": 1.0}]',
    device_id="ID of the device.", start_date="First day to include, e.g. 2026-01-31.", end_date="Last day to include.",
)
def list_daily_usage(db, device_id: int, start_date: str = None, end_date: str = None, page_index: int = 0, page_limit: int = 5):
    row = get(db, "devices", device_id, "device")
    if device_id not in db.usage:
        raise Refused(f"{row['name']} does not measure energy.")
    start = when(start_date, "start_date", date) if start_date else date.min
    end = when(end_date, "end_date", date) if end_date else date.max
    return [{"date": d, "kwh": v} for d, v in db.usage[device_id].items() if start <= date.fromisoformat(d) <= end]


@api("energy", "List electricity prices, oldest first. A price is valid from its start date until the day before the next one starts.", '[{"start_date": "2026-01-31", "price_per_kwh": dollars}]')
def list_prices(db, page_index: int = 0, page_limit: int = 5):
    return [dict(p) for p in db.prices]


# locks


@api("locks", "List door locks and whether they are locked.", '[{"lock_id": 1, "name": "string", "room_id": 1, "room_name": "string", "floor": 1 or null, "is_locked": true}]')
def list_locks(db, page_index: int = 0, page_limit: int = 5):
    return [{**named(r, "lock_id"), **place(db, r)} for r in db.tables["locks"].values()]


def bolt(db, lock_id, locked):
    row = get(db, "locks", lock_id, "lock")
    row["is_locked"] = locked
    return done(f"{row['name']} is {'locked' if locked else 'unlocked'}.")


@api("locks", "Lock a door.", DONE, True, lock_id="ID of the lock.")
def lock_door(db, lock_id: int):
    return bolt(db, lock_id, True)


@api("locks", "Unlock a door.", DONE, True, lock_id="ID of the lock.")
def unlock_door(db, lock_id: int):
    return bolt(db, lock_id, False)


@api("locks", "List the access codes of one lock.", '[{"access_code_id": 1, "lock_id": 1, "person_id": 1, "created_at": "2026-01-31T09:00:00"}]', lock_id="ID of the lock.")
def list_access_codes(db, lock_id: int, page_index: int = 0, page_limit: int = 5):
    get(db, "locks", lock_id, "lock")
    return [{k: v for k, v in named(r, "access_code_id").items() if k != "code"} for r in db.find("access_codes", lock_id=lock_id)]


@api("locks", "Give a person an access code for a lock.", '{"message": "string", "access_code_id": 1}', True, lock_id="ID of the lock.", person_id="ID of the person.", code="Six digits.")
def create_access_code(db, lock_id: int, person_id: int, code: str):
    get(db, "locks", lock_id, "lock")
    get(db, "people", person_id, "person")
    if not (len(code) == 6 and code.isdigit()):
        raise Refused("code must have six digits.")
    row = db.add("access_codes", lock_id=lock_id, person_id=person_id, code=code, created_at=db.now.isoformat(timespec="seconds"))
    return {**done("Access code created."), "access_code_id": row["id"]}


@api("locks", "Delete an access code.", DONE, True, access_code_id="ID of the access code.")
def delete_access_code(db, access_code_id: int):
    get(db, "access_codes", access_code_id, "access code")
    del db.tables["access_codes"][access_code_id]
    return done("Access code deleted.")


# schedules


def check_schedule(time, days, action):
    if time is not None:
        try:
            ok = datetime.strptime(time, "%H:%M").strftime("%H:%M") == time
        except ValueError:
            ok = False
        if not ok:
            raise Refused("time must look like 07:30.")
    one_of(action, ("turn_on", "turn_off"), "action")
    if days is not None and (not days or len(set(map(str, days))) != len(days) or set(map(str, days)) - set(EVERY_DAY)):
        raise Refused(f"days must be a list of different values from {', '.join(EVERY_DAY)}.")


SCHEDULE = '{"schedule_id": 1, "name": "string", "device_id": 1, "action": "turn_on or turn_off", "time": "07:30", "days": ["mon", "tue"], "enabled": true}'


@api("schedules", "List schedules.", f"[{SCHEDULE}]", device_id="Only schedules of this device.")
def list_schedules(db, device_id: int = None, page_index: int = 0, page_limit: int = 5):
    return [named(r, "schedule_id") for r in db.tables["schedules"].values() if device_id is None or r["device_id"] == device_id]


@api(
    "schedules", "Create a schedule. It is enabled at once.", '{"message": "string", "schedule_id": 1}', True,
    device_id="ID of the device.", action="turn_on or turn_off.", time="Time of day, e.g. 07:30.", days="Days to run, from " + ", ".join(EVERY_DAY) + ".", name="Name of the schedule.",
)
def create_schedule(db, device_id: int, action: str, time: str, days: list, name: str = ""):
    if get(db, "devices", device_id, "device")["device_type"] == "blind":
        raise Refused("Blinds cannot be turned on or off.")
    check_schedule(time, days, action)
    row = db.add("schedules", name=name, device_id=device_id, action=action, time=time, days=sorted(days, key=EVERY_DAY.index), enabled=True)
    return {**done("Schedule created."), "schedule_id": row["id"]}


@api(
    "schedules", "Change a schedule. Only the given values change.", DONE, True,
    schedule_id="ID of the schedule.", time="New time of day, e.g. 07:30.", days="New days to run, from " + ", ".join(EVERY_DAY) + ".", enabled="false pauses the schedule, true resumes it.", name="New name.",
)
def update_schedule(db, schedule_id: int, time: str = None, days: list = None, enabled: bool = None, name: str = None):
    row = get(db, "schedules", schedule_id, "schedule")
    check_schedule(time, days, None)
    if days is not None:
        days = sorted(days, key=EVERY_DAY.index)
    row.update({k: v for k, v in {"time": time, "days": days, "enabled": enabled, "name": name}.items() if v is not None})
    return done("Schedule updated.")


@api("schedules", "Delete a schedule.", DONE, True, schedule_id="ID of the schedule.")
def delete_schedule(db, schedule_id: int):
    get(db, "schedules", schedule_id, "schedule")
    del db.tables["schedules"][schedule_id]
    return done("Schedule deleted.")


# notes and messages


@api("notes", "List notes without their content.", '[{"note_id": 1, "title": "string", "updated_at": "2026-01-31T09:00:00"}]', query="Only notes whose title or content contains this text.")
def list_notes(db, query: str = "", page_index: int = 0, page_limit: int = 5):
    return [
        {"note_id": n["id"], "title": n["title"], "updated_at": n["updated_at"]}
        for n in db.tables["notes"].values() if query.lower() in (n["title"] + "\n" + n["content"]).lower()
    ]


@api("notes", "Show one note.", '{"note_id": 1, "title": "string", "content": "string", "updated_at": "2026-01-31T09:00:00"}', note_id="ID of the note.")
def show_note(db, note_id: int):
    return named(get(db, "notes", note_id, "note"), "note_id")


@api("notes", "Create a note.", '{"message": "string", "note_id": 1}', True, title="Title.", content="Content.")
def create_note(db, title: str, content: str):
    row = db.add("notes", title=title, content=content, updated_at=db.now.isoformat(timespec="seconds"))
    return {**done("Note created."), "note_id": row["id"]}


@api("notes", "Delete a note.", DONE, True, note_id="ID of the note.")
def delete_note(db, note_id: int):
    get(db, "notes", note_id, "note")
    del db.tables["notes"][note_id]
    return done("Note deleted.")


@api(
    "messages", "List text messages, newest first.",
    '[{"message_id": 1, "direction": "received or sent", "person_id": 1, "text": "string", "time": "2026-01-31T09:00:00"}]',
    person_id="Only messages from or to this person.", direction="received or sent.",
)
def list_messages(db, person_id: int = None, direction: str = None, page_index: int = 0, page_limit: int = 5):
    one_of(direction, ("received", "sent"), "direction")
    rows = [m for m in db.tables["messages"].values() if (person_id is None or m["person_id"] == person_id) and (direction is None or m["direction"] == direction)]
    return [named(m, "message_id") for m in sorted(rows, key=lambda m: (m["time"], m["id"]), reverse=True)]


@api("messages", "Send a text message to one person.", '{"message": "string", "message_id": 1}', True, email="Email of the person.", text="Text to send.")
def send_message(db, email: str, text: str):
    found = db.find("people", email=email.strip().lower())
    if not found:
        raise Refused(f"No person with the email {email}.")
    row = db.add("messages", direction="sent", person_id=found[0]["id"], text=text, time=db.now.isoformat(timespec="seconds"))
    return {**done("Message sent."), "message_id": row["id"]}


from . import facility  # noqa: E402, F401 - registers the other half of the services
