"""The second half of the building: parking, ventilation, maintenance, supplies, visits, bookings,
water, alarms, scenes and the handbook. Data first, then the functions an agent can call.

It draws from its own random numbers, so the first half stays the same with or without it."""

import typing
from datetime import date, datetime, timedelta

from .data import month_start
from .services import DONE, SERVICES, Refused, api, between, done, get, named, one_of, place, when

SERVICES |= {
    "handbook": "The handbook of the building: rules and procedures, one page each.",
    "maintenance": "Maintenance tickets: problems in the building and who takes care of them.",
    "inventory": "Supplies in stock, suppliers with their prices, and orders.",
    "bookings": "Bookings of common rooms.",
    "visits": "Planned visits of guests.",
    "parking": "Parking spots, vehicles and the log of the garage gate.",
    "ventilation": "Ventilation units and their filters.",
    "water": "Daily water use of each room, leak detectors and valves.",
    "alarms": "Motion and door events, and alarm zones.",
    "scenes": "Scenes: saved settings for several devices that can be run together.",
}
COMMON = ["Living Room", "Gym", "Study Room", "North Lounge", "Music Room", "South Lounge"]
SUPPLIES = {
    "cleaning": "Glass Cleaner,Floor Soap,Sponges,Trash Bags,Paper Towels,Gloves,Dish Soap,Mop Heads,Air Freshener",
    "electrical": "Light Bulbs,AA Batteries,AAA Batteries,Fuses,Extension Cords,Cable Ties,Night Lights,Coin Cells,Power Strips",
    "kitchen": "Coffee Beans,Tea Bags,Sugar,Paper Cups,Napkins,Oat Milk,Cocoa,Salt,Baking Paper",
}
SUPPLIERS = ["Northside Supply", "Kim Brothers", "Harbor Wholesale"]
FILTERS = {"VX-100": "Filter F7", "VX-200": "Filter F7", "AeroPure": "Filter H13"}
VALVES = {
    "Valve A": ["Kitchen", "Laundry Room"], "Valve B": ["Lobby", "Living Room", "Office", "Gym"],
    "Valve C": ["Room 201", "Room 202", "Room 203"], "Valve D": ["Room 204", "Room 205", "Room 206"], "Valve E": ["Study Room", "North Lounge"],
    "Valve F": ["Room 301", "Room 302", "Room 303"], "Valve G": ["Room 304", "Room 305", "Room 306"], "Valve H": ["Music Room", "South Lounge"],
}
SETTINGS = {
    "power": ("light", "air_conditioner", "heater", "speaker", "tv", "coffee_machine", "washing_machine", "dehumidifier"),
    "brightness": ("light",), "volume": ("speaker",), "position": ("blind",), "target_temperature": ("air_conditioner", "heater"),
}


def room(db, name):
    return db.find("rooms", name=name)[0]


def build(db):
    rng, now, today = db.rng, db.now, db.today
    for name in "pages tickets items suppliers orders bookings visits spots vehicles units valves leaks alarms zones scenes".split():
        db.tables[name] = {}
    people = list(db.tables["people"].values())
    by_role = {r: [p for p in people if p["role"] == r] for r in ("resident", "staff", "guest")}

    for title, content, days in (
        ("Welcome", "Maple House has three floors and a garden.\nThe office is on the first floor.", 200),
        ("Laundry", "The laundry room is open from 07:00 to 22:00.\nPlease clean the filter after each use.", 120),
        ("Recycling", "Rinse bottles and cans.\nFlat boxes go behind the garage.", 95),
        ("Pets", "Small pets are welcome.\nDogs must be on a leash in the lobby.", 60),
    ):
        page(db, title, content, days)

    for category, names in SUPPLIES.items():
        for name in names.split(","):
            minimum = rng.randint(4, 12)
            db.add("items", name=name, category=category, stock=rng.randint(minimum, 40), minimum=minimum, target=minimum + rng.randint(8, 25), pack_size=rng.choice([3, 4, 5, 6, 10]), discontinued=False)
    for name in dict.fromkeys(FILTERS.values()):
        db.add("items", name=name, category="filters", stock=rng.randint(2, 4), minimum=2, target=6, pack_size=1, discontinued=False)
    for name in SUPPLIERS:
        db.add("suppliers", name=name)
    db.offers = {}
    for item in db.tables["items"]:
        prices = rng.sample(range(300, 2400, 5), 3)
        db.offers[item] = {s: cents / 100 for s, cents in zip(db.tables["suppliers"], prices, strict=True)}
        if rng.random() < 0.5:
            order(db, item, rng.choice(list(db.tables["suppliers"])), rng.randint(1, 3), "received", rng.randint(10, 50))

    for kind, count in (("resident", 12), ("visitor", 9), ("staff", 4)):
        for _ in range(count):
            number = len(db.tables["spots"]) + 1
            db.add("spots", name=f"P{number:02d}", spot_type=kind, has_charger=kind == "visitor" and number % 3 == 0, vehicle_id=None)
    free = {k: db.find("spots", spot_type=k) for k in ("resident", "staff")}
    for person in rng.sample(by_role["resident"], 9) + rng.sample(by_role["staff"], 3) + by_role["guest"]:
        plate = f"{rng.choice('ABCDEFGHJK')}{rng.choice('LMNPRSTUVW')}{rng.randint(1000, 9999)}"
        car = db.add("vehicles", license_plate=plate, person_id=person["id"], is_electric=rng.random() < 0.4)
        if person["role"] != "guest":
            free[person["role"]].pop(0)["vehicle_id"] = car["id"]
    db.gate = []
    for car in db.tables["vehicles"].values():
        moment = datetime.combine(month_start(today, 1), datetime.min.time()) - timedelta(hours=rng.randint(5, 90))
        while True:
            for direction, low, high in (("in", 2, 30), ("out", 3, 60)):
                if moment < now:
                    db.gate.append({"time": moment.isoformat(), "vehicle_id": car["id"], "direction": direction})
                moment += timedelta(minutes=rng.randint(low * 60, high * 60) if direction == "in" else rng.randint(low * 60, high * 60 * 2))
            if moment >= now:
                break
    db.gate.sort(key=lambda r: (r["time"], r["vehicle_id"]))

    for r in db.tables["rooms"].values():
        if not r["is_outdoor"]:
            model = rng.choice(list(FILTERS))
            db.add("units", name=f"{r['name']} Ventilation", room_id=r["id"], model=model, filter_type=FILTERS[model], level=rng.randint(1, 3), running_hours=rng.randint(100, 1900), filter_changed_on=(today - timedelta(days=rng.randint(20, 200))).isoformat())
            db.add("leaks", name=f"{r['name']} Leak Detector", room_id=r["id"], status="dry")
    for name, rooms in VALVES.items():
        db.add("valves", name=name, room_ids=[room(db, n)["id"] for n in rooms], is_open=True)
    first = month_start(today, 1)
    db.water = {}
    for r in db.tables["rooms"].values():
        if not r["is_outdoor"]:
            level = rng.uniform(60, 160)
            db.water[r["id"]] = {(first + timedelta(days=i)).isoformat(): round(level * rng.uniform(0.8, 1.2)) for i in range((today - first).days)}

    # One booking per room and day at most, so nothing overlaps by accident.
    for name in COMMON:
        for days in rng.sample(range(-12, 15), 6):
            start = datetime.combine(today + timedelta(days=days), datetime.min.time()) + timedelta(hours=rng.randint(8, 20))
            booking(db, room(db, name), rng.choice(by_role["resident"] + by_role["guest"]), start, start + timedelta(minutes=rng.choice([60, 90, 120])), 20 + rng.randint(1, 20), rng.choice(["Yoga", "Study Group", "Birthday", "Reading"]))

    for title, text, name in (("Mirror", "The mirror has a crack.", "Gym"), ("Window", "The window handle was loose. Fixed.", "Office"), ("Paint", "The wall needs new paint.", "Lobby")):
        ticket(db, title, text, name, rng.choice(["low", "normal"]), rng.choice(by_role["staff"])["id"], status=rng.choice(["open", "closed"]))

    db.add("zones", name="Ground Floor", room_ids=[r["id"] for r in db.tables["rooms"].values() if r["floor"] == 1], is_armed=False)
    db.add("zones", name="Outdoors", room_ids=[r["id"] for r in db.tables["rooms"].values() if r["is_outdoor"]], is_armed=True)

    for name, where in (("Good Morning", "Living Room"), ("Party", "South Lounge"), ("Concert", "Music Room")):
        steps = []
        for d in db.find("devices", room_id=room(db, where)["id"]):
            setting = {"light": "brightness", "speaker": "volume", "blind": "position"}.get(d["device_type"], "power")
            steps.append(step(d, setting, rng.choice(["on", "off"]) if setting == "power" else rng.randint(2, 9) * 10))
        db.add("scenes", name=name, steps=sorted(steps, key=lambda s: s["device_id"]))


# Rows that scenarios add too


def page(db, title, content, days):
    return db.add("pages", title=title, content=content, updated_on=(db.today - timedelta(days=days)).isoformat())


def order(db, item, supplier, packs, status, days):
    return db.add("orders", item_id=item, supplier_id=supplier, packs=packs, status=status, ordered_on=(db.today - timedelta(days=days)).isoformat())


def booking(db, where, person, start, end, days_ago, title="Private"):
    return db.add("bookings", room_id=where["id"], person_id=person["id"], start_time=start.isoformat(), end_time=end.isoformat(), title=title, created_at=db.ago(days_ago))


def ticket(db, title, description, where, priority="normal", assignee=None, status="open", days=None):
    return db.add("tickets", title=title, description=description, room_id=room(db, where)["id"], priority=priority, status=status, assignee_id=assignee, created_at=db.ago(days or db.rng.randint(1, 20)))


def step(device, setting, value):
    return {"device_id": device["id"], "setting": setting, "value": value}


def fill(db, table, row):
    """Columns that a request does not decide, for corrections in a session."""
    stamp = db.now.isoformat(timespec="seconds")
    return {
        "messages": {"time": stamp}, "access_codes": {"created_at": stamp},
        "orders": {"status": "open", "ordered_on": db.today.isoformat()},
        "tickets": {"description": "", "status": "open", "created_at": stamp},
        "bookings": {"title": "", "created_at": stamp},
    }.get(table, {}) | row


# handbook

DAY = '"2026-01-31"'
TIME = '"2026-01-31T09:00:00"'


def period(db, rows, start_time, end_time):
    start = when(start_time, "start_time") if start_time else datetime.min
    end = when(end_time, "end_time") if end_time else datetime.max
    if start.tzinfo or end.tzinfo:
        raise Refused("Leave the time zone out, e.g. 2026-01-31T09:00:00.")
    return [r for r in rows if start <= datetime.fromisoformat(r["time"]) <= end]


@api("handbook", "List handbook pages without their content.", f'[{{"page_id": 1, "title": "string", "updated_on": {DAY}}}]', query="Only pages whose title or content contains this text.")
def list_pages(db, query: str = "", page_index: int = 0, page_limit: int = 5):
    return [{"page_id": p["id"], "title": p["title"], "updated_on": p["updated_on"]} for p in db.tables["pages"].values() if query.lower() in (p["title"] + "\n" + p["content"]).lower()]


@api("handbook", "Show one handbook page.", f'{{"page_id": 1, "title": "string", "content": "string", "updated_on": {DAY}}}', page_id="ID of the page.")
def show_page(db, page_id: int):
    return named(get(db, "pages", page_id, "page"), "page_id")


# maintenance

PRIORITIES = ("low", "normal", "high", "urgent")


def staff(db, person_id):
    if person_id is not None and get(db, "people", person_id, "person")["role"] != "staff":
        raise Refused("Tickets can only be assigned to staff.")


@api(
    "maintenance", "List tickets without their description.",
    '[{"ticket_id": 1, "title": "string", "room_id": 1, "status": "open or closed", "priority": "string", "assignee_id": 1 or null}]',
    status="open or closed.", room_id="Only tickets for this room.",
)
def list_tickets(db, status: str = None, room_id: int = None, page_index: int = 0, page_limit: int = 5):
    one_of(status, ("open", "closed"), "status")
    return [
        {"ticket_id": t["id"], **{k: t[k] for k in ("title", "room_id", "status", "priority", "assignee_id")}}
        for t in db.tables["tickets"].values() if status in (None, t["status"]) and room_id in (None, t["room_id"])
    ]


@api("maintenance", "Show one ticket with its description.", f'{{"ticket_id": 1, "title": "string", "description": "string", "room_id": 1, "room_name": "string", "floor": 1 or null, "status": "string", "priority": "string", "assignee_id": 1 or null, "created_at": {TIME}}}', ticket_id="ID of the ticket.")
def show_ticket(db, ticket_id: int):
    row = get(db, "tickets", ticket_id, "ticket")
    return {**named(row, "ticket_id"), **place(db, row)}


@api("maintenance", "Create a ticket. It is open at once.", '{"message": "string", "ticket_id": 1}', True, title="Title.", room_id="ID of the room.", priority="low, normal, high or urgent.", assignee_id="Staff member who takes care of it.", description="Description.")
def create_ticket(db, title: str, room_id: int, priority: str = "normal", assignee_id: int = None, description: str = ""):
    get(db, "rooms", room_id, "room")
    one_of(priority, PRIORITIES, "priority")
    staff(db, assignee_id)
    row = db.add("tickets", title=title, description=description, room_id=room_id, priority=priority, status="open", assignee_id=assignee_id, created_at=db.now.isoformat(timespec="seconds"))
    return {**done("Ticket created."), "ticket_id": row["id"]}


@api("maintenance", "Change a ticket. Only the given values change.", DONE, True, ticket_id="ID of the ticket.", status="open or closed.", priority="low, normal, high or urgent.", assignee_id="Staff member who takes care of it.")
def update_ticket(db, ticket_id: int, status: str = None, priority: str = None, assignee_id: int = None):
    row = get(db, "tickets", ticket_id, "ticket")
    one_of(status, ("open", "closed"), "status")
    one_of(priority, PRIORITIES, "priority")
    staff(db, assignee_id)
    row.update({k: v for k, v in {"status": status, "priority": priority, "assignee_id": assignee_id}.items() if v is not None})
    return done("Ticket updated.")


# inventory


@api("inventory", "List items. See inventory__show_item for stock and limits.", '[{"item_id": 1, "name": "string", "category": "string"}]', category="cleaning, electrical, kitchen or filters.", query="Only items whose name contains this text.")
def list_items(db, category: str = None, query: str = "", page_index: int = 0, page_limit: int = 5):
    one_of(category, (*SUPPLIES, "filters"), "category")
    return [{"item_id": i["id"], "name": i["name"], "category": i["category"]} for i in db.tables["items"].values() if category in (None, i["category"]) and query.lower() in i["name"].lower()]


@api("inventory", "Show one item. Stock, minimum and target count single pieces, orders count packs.", '{"item_id": 1, "name": "string", "category": "string", "stock": 1, "minimum": 1, "target": 1, "pack_size": pieces in one pack, "discontinued": false}', item_id="ID of the item.")
def show_item(db, item_id: int):
    return named(get(db, "items", item_id, "item"), "item_id")


@api("inventory", "Take pieces of an item out of the stock.", DONE, True, item_id="ID of the item.", quantity="Number of pieces.")
def take_item(db, item_id: int, quantity: int):
    row = get(db, "items", item_id, "item")
    if not 1 <= quantity <= row["stock"]:
        raise Refused(f"quantity must be from 1 to the stock, which is {row['stock']}.")
    row["stock"] -= quantity
    return done(f"{row['stock']} left.")


@api("inventory", "List suppliers.", '[{"supplier_id": 1, "name": "string"}]')
def list_suppliers(db, page_index: int = 0, page_limit: int = 5):
    return [named(s, "supplier_id") for s in db.tables["suppliers"].values()]


@api("inventory", "List what each supplier charges for one item.", '[{"supplier_id": 1, "price_per_pack": dollars}]', item_id="ID of the item.")
def list_offers(db, item_id: int, page_index: int = 0, page_limit: int = 5):
    get(db, "items", item_id, "item")
    return [{"supplier_id": s, "price_per_pack": p} for s, p in db.offers[item_id].items()]


@api("inventory", "List orders. Open orders have not arrived yet and are not in the stock.", f'[{{"order_id": 1, "item_id": 1, "supplier_id": 1, "packs": 1, "status": "open or received", "ordered_on": {DAY}}}]', item_id="Only orders of this item.", status="open or received.")
def list_orders(db, item_id: int = None, status: str = None, page_index: int = 0, page_limit: int = 5):
    one_of(status, ("open", "received"), "status")
    return [named(o, "order_id") for o in db.tables["orders"].values() if item_id in (None, o["item_id"]) and status in (None, o["status"])]


@api("inventory", "Order packs of an item from a supplier.", '{"message": "string", "order_id": 1}', True, item_id="ID of the item.", supplier_id="ID of the supplier.", packs="Number of packs, not pieces.")
def create_order(db, item_id: int, supplier_id: int, packs: int):
    get(db, "items", item_id, "item")
    get(db, "suppliers", supplier_id, "supplier")
    between(packs, 1, 100, "packs")
    return {**done("Ordered."), "order_id": order(db, item_id, supplier_id, packs, "open", 0)["id"]}


# bookings


@api(
    "bookings", "List bookings, in no particular order.",
    f'[{{"booking_id": 1, "room_id": 1, "person_id": 1, "start_time": {TIME}, "end_time": {TIME}, "title": "string", "created_at": {TIME}}}]',
    room_id="Only bookings of this room.", person_id="Only bookings of this person.",
)
def list_bookings(db, room_id: int = None, person_id: int = None, page_index: int = 0, page_limit: int = 5):
    return [named(b, "booking_id") for b in db.tables["bookings"].values() if room_id in (None, b["room_id"]) and person_id in (None, b["person_id"])]


@api("bookings", "Book a common room for a person. This does not check for overlaps.", '{"message": "string", "booking_id": 1}', True, room_id="ID of the room.", person_id="ID of the person.", start_time="Start, e.g. 2026-01-31T09:00:00.", end_time="End, e.g. 2026-01-31T10:30:00.", title="Title.")
def create_booking(db, room_id: int, person_id: int, start_time: str, end_time: str, title: str = ""):
    if get(db, "rooms", room_id, "room")["name"] not in COMMON:
        raise Refused(f"Only common rooms can be booked: {', '.join(COMMON)}.")
    start, end = when(start_time, "start_time"), when(end_time, "end_time")
    if start.tzinfo or end.tzinfo:
        raise Refused("Leave the time zone out, e.g. 2026-01-31T09:00:00.")
    if end <= start:
        raise Refused("end_time must be after start_time.")
    get(db, "people", person_id, "person")
    row = db.add("bookings", room_id=room_id, person_id=person_id, start_time=start.isoformat(), end_time=end.isoformat(), title=title, created_at=db.now.isoformat(timespec="seconds"))
    return {**done("Booked."), "booking_id": row["id"]}


@api("bookings", "Cancel a booking.", DONE, True, booking_id="ID of the booking.")
def cancel_booking(db, booking_id: int):
    get(db, "bookings", booking_id, "booking")
    del db.tables["bookings"][booking_id]
    return done("Booking cancelled.")


# visits

VISIT = f'{{"visit_id": 1, "person_id": 1, "date": {DAY}, "arrival_time": "14:30", "status": "confirmed, requested or cancelled"'


@api("visits", "List visits, in no particular order.", f"[{VISIT}}}]", date="Only visits on this day, e.g. 2026-01-31.", status="confirmed, requested or cancelled.")
def list_visits(db, date: str = None, status: str = None, page_index: int = 0, page_limit: int = 5):
    one_of(status, ("confirmed", "requested", "cancelled"), "status")
    return [{k: v for k, v in named(r, "visit_id").items() if k not in ("by_car", "pin")} for r in db.tables["visits"].values() if date in (None, r["date"]) and status in (None, r["status"])]


@api("visits", "Show one visit with all details.", VISIT + ', "by_car": true, "pin": "six digits"}', visit_id="ID of the visit.")
def show_visit(db, visit_id: int):
    return named(get(db, "visits", visit_id, "visit"), "visit_id")


@api("visits", "Confirm or cancel a visit.", DONE, True, visit_id="ID of the visit.", status="confirmed or cancelled.")
def update_visit(db, visit_id: int, status: str):
    one_of(status, ("confirmed", "cancelled"), "status")
    get(db, "visits", visit_id, "visit")["status"] = status
    return done(f"Visit {status}.")


# parking


@api("parking", "List parking spots.", '[{"spot_id": 1, "name": "P01", "spot_type": "resident, visitor or staff", "has_charger": true, "vehicle_id": 1 or null if the spot is free}]', spot_type="resident, visitor or staff.")
def list_spots(db, spot_type: str = None, page_index: int = 0, page_limit: int = 5):
    one_of(spot_type, ("resident", "visitor", "staff"), "spot_type")
    return [named(s, "spot_id") for s in db.tables["spots"].values() if spot_type in (None, s["spot_type"])]


@api("parking", "List vehicles.", '[{"vehicle_id": 1, "license_plate": "string", "person_id": 1, "is_electric": true}]', person_id="Only vehicles of this person.")
def list_vehicles(db, person_id: int = None, page_index: int = 0, page_limit: int = 5):
    return [named(v, "vehicle_id") for v in db.tables["vehicles"].values() if person_id in (None, v["person_id"])]


@api("parking", "Give a free parking spot to a vehicle.", DONE, True, spot_id="ID of the spot.", vehicle_id="ID of the vehicle.")
def assign_spot(db, spot_id: int, vehicle_id: int):
    row = get(db, "spots", spot_id, "spot")
    get(db, "vehicles", vehicle_id, "vehicle")
    if row["vehicle_id"] is not None:
        raise Refused(f"{row['name']} is not free.")
    row["vehicle_id"] = vehicle_id
    return done(f"{row['name']} assigned.")


@api("parking", "Make a parking spot free again.", DONE, True, spot_id="ID of the spot.")
def release_spot(db, spot_id: int):
    get(db, "spots", spot_id, "spot")["vehicle_id"] = None
    return done("Spot released.")


@api("parking", "List when vehicles drove in and out of the garage, oldest first. The log starts a few days before the first day of last month.", f'[{{"time": {TIME}, "vehicle_id": 1, "direction": "in or out"}}]', vehicle_id="Only this vehicle.", start_time="First moment to include, e.g. 2026-01-31T09:00:00.", end_time="Last moment to include.")
def list_gate_log(db, vehicle_id: int = None, start_time: str = None, end_time: str = None, page_index: int = 0, page_limit: int = 5):
    return period(db, [dict(r) for r in db.gate if vehicle_id in (None, r["vehicle_id"])], start_time, end_time)


# ventilation


@api("ventilation", "List ventilation units.", '[{"unit_id": 1, "name": "string", "room_id": 1, "room_name": "string", "floor": 1, "model": "string"}]', floor="Only units on this floor.")
def list_units(db, floor: int = None, page_index: int = 0, page_limit: int = 5):
    rows = [{"unit_id": u["id"], "name": u["name"], **place(db, u), "model": u["model"]} for u in db.tables["units"].values()]
    return [r for r in rows if floor in (None, r["floor"])]


@api("ventilation", "Show one ventilation unit.", f'{{"unit_id": 1, "name": "string", "room_id": 1, "room_name": "string", "floor": 1, "model": "string", "filter_type": "name of the filter in the inventory", "level": 0-3, "running_hours": hours with the current filter, "filter_changed_on": {DAY}}}', unit_id="ID of the unit.")
def show_unit(db, unit_id: int):
    row = get(db, "units", unit_id, "unit")
    return {**named(row, "unit_id"), **place(db, row)}


@api("ventilation", "Set how strongly a unit runs.", DONE, True, unit_id="ID of the unit.", level="From 0 (off) to 3 (strong).")
def set_level(db, unit_id: int, level: int):
    between(level, 0, 3, "level")
    get(db, "units", unit_id, "unit")["level"] = level
    return done("Level set.")


@api("ventilation", "Record that a unit got a new filter today. The running hours start at 0 again. This does not change the inventory.", DONE, True, unit_id="ID of the unit.")
def record_new_filter(db, unit_id: int):
    get(db, "units", unit_id, "unit").update(running_hours=0, filter_changed_on=db.today.isoformat())
    return done("New filter recorded.")


# water


@api("water", "List the water a room used on each day until yesterday, oldest first. History starts on the first day of last month.", f'[{{"date": {DAY}, "liters": 1}}]', room_id="ID of the room.", start_date="First day to include, e.g. 2026-01-31.", end_date="Last day to include.")
def list_daily_water(db, room_id: int, start_date: str = None, end_date: str = None, page_index: int = 0, page_limit: int = 5):
    if get(db, "rooms", room_id, "room")["id"] not in db.water:
        raise Refused("This room has no water meter.")
    start = when(start_date, "start_date", date) if start_date else date.min
    end = when(end_date, "end_date", date) if end_date else date.max
    return [{"date": d, "liters": v} for d, v in db.water[room_id].items() if start <= date.fromisoformat(d) <= end]


@api("water", "List leak detectors.", '[{"detector_id": 1, "name": "string", "room_id": 1, "room_name": "string", "floor": 1, "status": "wet or dry"}]')
def list_leak_detectors(db, page_index: int = 0, page_limit: int = 5):
    return [{**named(r, "detector_id"), **place(db, r)} for r in db.tables["leaks"].values()]


@api("water", "List water valves and the rooms they supply.", '[{"valve_id": 1, "name": "string", "room_ids": [1, 2], "is_open": true}]')
def list_valves(db, page_index: int = 0, page_limit: int = 5):
    return [named(v, "valve_id") for v in db.tables["valves"].values()]


@api("water", "Open a valve.", DONE, True, valve_id="ID of the valve.")
def open_valve(db, valve_id: int):
    get(db, "valves", valve_id, "valve")["is_open"] = True
    return done("Valve opened.")


@api("water", "Close a valve. All rooms it supplies have no water then.", DONE, True, valve_id="ID of the valve.")
def close_valve(db, valve_id: int):
    get(db, "valves", valve_id, "valve")["is_open"] = False
    return done("Valve closed.")


# alarms


@api(
    "alarms", "List events, oldest first. A door event says who opened the door with their access code.",
    f'[{{"event_id": 1, "time": {TIME}, "event_type": "motion or door", "room_id": 1, "person_id": 1 or null for motion, "is_acknowledged": false}}]',
    event_type="motion or door.", start_time="First moment to include, e.g. 2026-01-31T09:00:00.", end_time="Last moment to include.",
)
def list_events(db, event_type: str = None, start_time: str = None, end_time: str = None, page_index: int = 0, page_limit: int = 5):
    one_of(event_type, ("motion", "door"), "event_type")
    rows = sorted(db.tables["alarms"].values(), key=lambda e: (e["time"], e["id"]))
    return period(db, [named(e, "event_id") for e in rows if event_type in (None, e["event_type"])], start_time, end_time)


@api("alarms", "Mark an event as checked.", DONE, True, event_id="ID of the event.")
def acknowledge_event(db, event_id: int):
    get(db, "alarms", event_id, "event")["is_acknowledged"] = True
    return done("Acknowledged.")


@api("alarms", "List alarm zones.", '[{"zone_id": 1, "name": "string", "room_ids": [1, 2], "is_armed": true}]')
def list_zones(db, page_index: int = 0, page_limit: int = 5):
    return [named(z, "zone_id") for z in db.tables["zones"].values()]


@api("alarms", "Arm or disarm an alarm zone.", DONE, True, zone_id="ID of the zone.", is_armed="true to arm, false to disarm.")
def set_zone(db, zone_id: int, is_armed: bool):
    get(db, "zones", zone_id, "zone")["is_armed"] = is_armed
    return done("Zone set.")


# scenes


@api("scenes", "List scenes.", '[{"scene_id": 1, "name": "string"}]')
def list_scenes(db, page_index: int = 0, page_limit: int = 5):
    return [{"scene_id": s["id"], "name": s["name"]} for s in db.tables["scenes"].values()]


@api("scenes", "Show a scene with its steps. A scene has at most one step for each device.", '{"scene_id": 1, "name": "string", "steps": [{"device_id": 1, "setting": "string", "value": "on, off or a number"}]}', scene_id="ID of the scene.")
def show_scene(db, scene_id: int):
    return named(get(db, "scenes", scene_id, "scene"), "scene_id")


@api(
    "scenes", "Add a step to a scene. If the scene already has a step for this device, the new one replaces it. This does not change the device now.", DONE, True,
    scene_id="ID of the scene.", device_id="ID of the device.",
    setting="power, brightness (lights), volume (speakers), position (blinds) or target_temperature (air conditioners, heaters). All except power also turn the device on.",
    value='"on" or "off" for power, a number for the others.',
)
def set_step(db, scene_id: int, device_id: int, setting: str, value: typing.Any):
    scene, device = get(db, "scenes", scene_id, "scene"), get(db, "devices", device_id, "device")
    one_of(setting, tuple(SETTINGS), "setting")
    if device["device_type"] not in SETTINGS[setting]:
        raise Refused(f"A {device['device_type']} has no {setting}.")
    if setting == "power":
        one_of(value, ("on", "off"), "value")
    elif not isinstance(value, (int, float)) or isinstance(value, bool):
        raise Refused("value must be a number.")
    else:
        between(value, *((16, 30) if setting == "target_temperature" else (0, 100)), "value")
    steps = [s for s in scene["steps"] if s["device_id"] != device_id] + [step(device, setting, value)]
    scene["steps"] = sorted(steps, key=lambda s: s["device_id"])
    return done("Step saved.")


@api("scenes", "Remove the step of a device from a scene.", DONE, True, scene_id="ID of the scene.", device_id="ID of the device.")
def remove_step(db, scene_id: int, device_id: int):
    scene = get(db, "scenes", scene_id, "scene")
    if all(s["device_id"] != device_id for s in scene["steps"]):
        raise Refused("The scene has no step for this device.")
    scene["steps"] = [s for s in scene["steps"] if s["device_id"] != device_id]
    return done("Step removed.")
