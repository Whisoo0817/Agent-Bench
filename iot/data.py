"""Generate one building. The same seed and date always give the same data."""

import copy
import random
from datetime import date, datetime, timedelta

BUILDING = "Maple House"
OWNER = {
    "first_name": "Alex",
    "last_name": "Morgan",
    "email": "alex.morgan@maplehouse.example",
    "phone_number": "5550100",
}
INDOOR = {
    1: ["Lobby", "Kitchen", "Living Room", "Laundry Room", "Office", "Gym"],
    2: [*(f"Room {n}" for n in range(201, 207)), "Study Room", "North Lounge"],
    3: [*(f"Room {n}" for n in range(301, 307)), "Music Room", "South Lounge"],
}
OUTDOOR = ["Garden", "Parking Lot", "Front Porch"]
FIRST = (
    "Emma Liam Olivia Noah Ava Ethan Sophia Mason Mia Lucas Amelia Logan Harper Elijah Ella "
    "James Grace Henry Chloe Owen Lily Jack Nora Leo Zoe Ryan Hannah Caleb"
).split()
LAST = (
    "Clark Lewis Walker Hall Young King Wright Scott Green Baker Adams Nelson Carter Mitchell "
    "Turner Phillips Parker Evans Collins Stewart Morris Rogers Reed Cook Bell Bailey Cooper Ward"
).split()
JOBS = ["electrician", "cleaner", "gardener", "security guard", "plumber"]
WATTS = {  # usual kWh per day
    "light": 0.3, "air_conditioner": 5.0, "heater": 4.0, "tv": 0.8, "coffee_machine": 0.6,
    "washing_machine": 1.5, "dehumidifier": 2.2, "speaker": 0.1,
}
EXTRA_DEVICES = {
    "Lobby": ["tv", "speaker"], "Kitchen": ["coffee_machine"], "Living Room": ["tv", "speaker"],
    "Laundry Room": ["washing_machine", "dehumidifier"], "Office": ["coffee_machine"],
    "Gym": ["tv", "speaker"], "Study Room": ["dehumidifier"], "North Lounge": ["tv", "coffee_machine"],
    "Music Room": ["speaker", "dehumidifier"], "South Lounge": ["tv", "coffee_machine"],
}
UNITS = {"temperature": "celsius", "humidity": "percent", "co2": "ppm"}
EVERY_DAY = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def month_start(day, back=0):
    first = day.replace(day=1)
    for _ in range(back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


class Building:
    """Tables are {id: row}. `history` holds measurements, which no function can change."""

    def __init__(self, seed, now):
        self.rng = random.Random(seed)
        self.now = now
        self.today = now.date()
        self.tables = {
            name: {}
            for name in "rooms people devices sensors locks access_codes schedules notes messages".split()
        }
        self.usage, self.readings, self.prices = {}, {}, []
        self.rooms()
        self.people()
        self.devices()
        self.sensors()
        self.locks()
        self.schedules()
        self.texts()
        self.history()
        from . import facility

        rng, self.rng = self.rng, random.Random(f"{seed}/facility")
        facility.build(self)
        self.rng = rng

    def copy(self):
        """Measurements never change, so only the tables are copied."""
        other = copy.copy(self)
        other.tables, other.rng = copy.deepcopy(self.tables), copy.deepcopy(self.rng)
        return other

    def add(self, table, **row):
        """IDs are irregular on purpose, so they cannot be guessed."""
        rows = self.tables[table]
        key = max(rows, default=self.rng.randint(100, 900)) + self.rng.randint(1, 7)
        rows[key] = {"id": key, **row}
        return rows[key]

    def find(self, table, **want):
        return [r for r in self.tables[table].values() if all(r[k] == v for k, v in want.items())]

    def ago(self, days, hour=None):
        moment = self.now - timedelta(days=days, minutes=self.rng.randint(1, 50))
        return (moment if hour is None else moment.replace(hour=hour)).isoformat(timespec="seconds")

    def rooms(self):
        for floor, names in INDOOR.items():
            for name in names:
                self.add("rooms", name=name, floor=floor, is_outdoor=False)
        for name in OUTDOOR:
            self.add("rooms", name=name, floor=None, is_outdoor=True)

    def people(self):
        first, last = self.rng.sample(FIRST, 26), self.rng.sample(LAST, 26)
        homes = [r for r in self.tables["rooms"].values() if r["name"].startswith("Room ")]
        rows = [("resident", r["id"], None) for r in homes]
        rows += [("staff", None, job) for job in JOBS] + [("guest", None, None)] * 9
        self.rng.shuffle(rows)
        for a, b, (role, room, job) in zip(first, last, rows, strict=True):
            self.add(
                "people", first_name=a, last_name=b, role=role, job=job, room_id=room,
                email=f"{a}.{b}@mail.example".lower(),
            )

    def devices(self):
        rng = self.rng
        rows = []
        for room in self.tables["rooms"].values():
            name = room["name"]
            if room["is_outdoor"]:
                rows += [(room, "light", f"{name} Light {i}") for i in (1, 2, 3)]
                continue
            rows += [(room, "light", f"{name} Ceiling Light"), (room, "light", f"{name} Lamp")]
            rows += [(room, "air_conditioner", f"{name} Air Conditioner"), (room, "blind", f"{name} Blind")]
            if rng.random() < 0.6:
                rows.append((room, "heater", f"{name} Heater"))
            rows += [(room, t, f"{name} {t.replace('_', ' ').title().replace('Tv', 'TV')}") for t in EXTRA_DEVICES.get(name, [])]
        rng.shuffle(rows)
        for room, kind, name in rows:
            row = {"name": name, "device_type": kind, "room_id": room["id"], "is_on": rng.random() < 0.55}
            if kind == "light":
                row |= {"brightness": rng.randint(2, 20) * 5, "color_temperature": rng.choice([2700, 3000, 4000, 5000])}
            elif kind == "air_conditioner":
                row |= {"mode": rng.choice(["cool", "dry", "fan"]), "target_temperature": rng.randint(20, 27), "fan_speed": rng.choice(["low", "medium", "high"])}
            elif kind == "heater":
                row |= {"target_temperature": rng.randint(18, 24)}
            elif kind == "speaker":
                row |= {"volume": rng.randint(1, 10) * 10}
            elif kind == "blind":
                row = {**row, "is_on": None, "position": rng.choice([0, 25, 50, 75, 100])}
            self.add("devices", **row)

    def sensors(self):
        rng = self.rng
        contacts = [p["id"] for p in self.tables["people"].values() if p["role"] != "guest"]
        rows = []
        for room in self.tables["rooms"].values():
            if room["is_outdoor"]:
                rows.append((room, "temperature", "Temperature Sensor"))
                continue
            rows += [(room, k, f"{'CO2' if k == 'co2' else k.title()} Sensor") for k in UNITS]
            rows.append((room, "motion", "Motion Sensor"))
            count = rng.choice([1, 1, 2])
            rows += [(room, "window", f"Window Sensor {i + 1}" if count > 1 else "Window Sensor") for i in range(count)]
        rng.shuffle(rows)
        for room, kind, name in rows:
            low = rng.random() < 0.09
            self.add(
                "sensors", name=f"{room['name']} {name}", sensor_type=kind, room_id=room["id"],
                unit=UNITS.get(kind),
                value=rng.choice(["open", "closed", "closed"]) if kind == "window" else rng.choice(["detected", "clear"]) if kind == "motion" else None,
                battery=rng.randint(3, 19) if low else rng.randint(20, 100),
                contact_person_id=rng.choice(contacts),
            )

    def locks(self):
        rng, rooms = self.rng, self.tables["rooms"].values()
        doors = [("Main Entrance", "Lobby"), ("Back Door", "Kitchen"), ("Garage Gate", "Parking Lot"), ("Gym Door", "Gym"), ("Laundry Door", "Laundry Room")]
        for name, room in doors:
            self.add("locks", name=name, room_id=next(r["id"] for r in rooms if r["name"] == room), is_locked=rng.random() < 0.6)
        for person in self.tables["people"].values():
            for lock in rng.sample(list(self.tables["locks"].values()), rng.randint(1, 3)):
                self.add("access_codes", lock_id=lock["id"], person_id=person["id"], code=f"{rng.randint(0, 999999):06d}", created_at=self.ago(rng.randint(20, 300)))

    def schedules(self):
        rng = self.rng
        kinds = {"light": "Light", "heater": "Heater", "coffee_machine": "Coffee", "speaker": "Speaker"}
        pool = [d for d in self.tables["devices"].values() if d["device_type"] in kinds]
        rooms = self.tables["rooms"]
        for device in rng.sample(pool, 16):
            if rooms[device["room_id"]]["is_outdoor"]:
                continue
            action = rng.choice(["turn_on", "turn_off"])
            self.schedule(device, action, f"{rng.randint(5, 22):02d}:{rng.choice(['00', '15', '30', '45'])}", rng.random() < 0.7)

    def schedule(self, device, action, time, enabled, days=None, name=None):
        name = name or f"{device['name']} {'On' if action == 'turn_on' else 'Off'}"
        days = days or self.rng.choice([EVERY_DAY, EVERY_DAY[:5], EVERY_DAY[5:]])
        return self.add("schedules", name=name, device_id=device["id"], action=action, time=time, days=list(days), enabled=enabled)

    def note(self, title, content, days):
        return self.add("notes", title=title, content=content, updated_at=self.ago(days))

    def message(self, person, text, days, hour=None):
        return self.add("messages", direction="received", person_id=person["id"], text=text, time=self.ago(days, hour))

    def texts(self):
        rng = self.rng
        self.note("Wi-Fi", "Network: maple-guest\nThe password is on the board in the lobby.", 80)
        self.note("Garbage Days", "Paper: Tuesday\nPlastic: Thursday\nGlass: first Monday of the month", 41)
        self.note("Shopping List", "light bulbs, AA batteries, air filters, dish soap", 6)
        self.note("Repairs", "Gym: replace the mirror\nKitchen: check the tap", 12)
        small = [
            "Thanks for fixing the lamp so quickly!", "Is the gym open this weekend?",
            "There is a package for me in the lobby, right?", "The washing machine was a bit loud yesterday.",
            "Could I borrow a ladder tomorrow?", "I will be home late tonight.",
        ]
        people = list(self.tables["people"].values())
        for _ in range(14):
            self.message(rng.choice(people), rng.choice(small), rng.randint(1, 25))

    def history(self):
        rng, start = self.rng, month_start(self.today, 1)
        days = [start + timedelta(days=i) for i in range((self.today - start).days + 1)]
        for d in self.tables["devices"].values():
            if usual := WATTS.get(d["device_type"]):
                level = usual * rng.uniform(0.5, 1.5)
                self.usage[d["id"]] = {
                    day.isoformat(): round(level * rng.uniform(0.6, 1.4) if rng.random() < 0.9 else 0.0, 2)
                    for day in days
                }
        # One price change inside last month and one this month.
        cents = rng.sample(range(14, 32), 3)
        changes = [start - timedelta(days=60), start + timedelta(days=rng.randint(9, 19)), month_start(self.today)]
        self.prices = [{"start_date": d.isoformat(), "price_per_kwh": c / 100} for d, c in zip(changes, cents, strict=True)]
        hours = int((self.now - datetime.combine(start, datetime.min.time())).total_seconds() // 3600)
        for s in self.tables["sensors"].values():
            kind = s["sensor_type"]
            if kind not in UNITS:
                continue
            busy = rng.uniform(0.15, 0.75)
            base = {"temperature": rng.uniform(21, 25), "humidity": rng.uniform(35, 55), "co2": rng.uniform(480, 620)}[kind]
            values = []
            for h in range(hours + 1):
                if h % 24 == 0:
                    crowded, peak = rng.random() < busy, rng.randint(9, 21)
                near = max(0, 3 - abs(h % 24 - peak))
                if kind == "co2":
                    values.append(round(base + near * (rng.uniform(140, 230) if crowded else rng.uniform(10, 110)) + rng.uniform(-30, 30)))
                else:
                    values.append(round(base + near * 0.6 + rng.uniform(-0.8, 0.8), 1))
            self.readings[s["id"]] = values
            s["value"] = values[-1]
        self.first_hour = datetime.combine(start, datetime.min.time())

    def day(self, text):
        return date.fromisoformat(text)
