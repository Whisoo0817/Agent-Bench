"""Are the IoT tasks and their grader right? Needs no model.

1. The JS solution, run through the agent's own tool, must pass. Its calls are saved for the mock server.
2. Doing nothing, and every kind of damage to a correct run, must fail.
3. A solution that skips one condition of the request must fail, so every condition matters.
"""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import IOT, catalog, script
from bench.world import World
from iot import world as iot
from iot.services import API

WORKERS = 12
ONE_PAGE = ("const page = fn({...args, page_index: i, page_limit: 20});", "return fn(args);")
# scenario: [(what is skipped, code, replacement)]
SKIPS = {
    "energy_top": [("floor", "{floor: P.floor}", "{}"), ("period", ", start_date: iso(start), end_date: iso(end)", "")],
    "dim_lights": [("floor", "floor: P.floor, ", ""), ("is on", "d.is_on && ", ""), ("brighter", " && d.brightness > P.limit", "")],
    "away_schedules": [("other schedules", "else if (s.enabled)", "else if (false)"), ("later or earlier", '(P.way === "later" ? P.minutes : -P.minutes)', '(P.way === "later" ? -P.minutes : P.minutes)')],
    "stuffy_room": [("floor", "floor: P.floor, ", ""), ("days, not hours", "new Set(rows.filter(r => r.value > P.limit).map(r => r.time.slice(0, 10))).size", "rows.filter(r => r.value > P.limit).length")],
    "cooling_cost": [("floor", "floor: P.floor, ", ""), ("price change", ".at(-1).price", ".at(0).price"), ("last month", "end_date: iso(new Date(y, m, 0))", "end_date: iso(now)")],
    "open_windows": [("open", 'if (s.value === "open") ', ""), ("same room", "open.has(d.room_id) && ", "")],
    "low_batteries": [("battery", "if (s.battery < P.limit) ", ""), ("once", "const people = new Set();", "const people = Object.assign([], {add(x) { this.push(x) }});")],
    "outdoor_lights": [("outdoor", "if (!places.has(d.room_id)) continue;", ""), ("enabled", "s.enabled && ", ""), ("turn off", ' && s.action === "turn_off"', "")],
    "guest_codes": [("before today", "< today", "<= today"), ("ended", 'if (new Date(`${stay.split(" - ")[1]}, ${year}`) < today) ', "")],
    "mixed_wishes": [("latest", ".find(m => /my AC", ".reverse().find(m => /my AC"), ("change of mind", "|forget what I said/", "/"), ("relative", '/warmer/.test(wish) ? current + n : /lower/.test(wish) ? current - n : n', "Math.max(16, n)")],
    "save_energy": [("floor", "{floor: P.floor}", "{}"), ("is on", "|| !api.devices__show_device({device_id}).is_on", ""), ("limit", "if (total < P.limit) break;", ""), ("never turn off", ".filter(d => d.device_type !== P.keep)", ""), ("count it", "on.reduce((s, d) => s + d.kwh, 0)", "on.filter(d => d.device_type !== P.keep).reduce((s, d) => s + d.kwh, 0)"), ("order", "b.kwh - a.kwh", "a.kwh - b.kwh")],
    "room_swap": [("read before writing", "const ac = rooms.map(r => r.find(d => d.device_type === \"air_conditioner\"));", "const ac = rooms.map(r => r.find(d => d.device_type === \"air_conditioner\")); ac[1] = {...ac[1], target_temperature: ac[0].target_temperature, mode: ac[0].mode, fan_speed: ac[0].fan_speed};"), ("lights only", 'd.device_type === "light" && d.is_on', 'd.device_type !== "blind" && d.is_on'), ("schedules", "if (s.enabled) api", "if (false) api"), ("new room name", "ac[j].room_name", "ac[i].room_name")],
    "door_rules": [("job", "if (job && p.job === job) ok = false;", ""), ("allowed person", "as an exception.`)) ok = true;", "as an exception.`)) ok = ok;"), ("banned person", "ok = false;\n    if (!ok)", "ok = ok;\n    if (!ok)")],
    "quiet_hours": [("enabled", "!s.enabled || ", ""), ("turn on", 's.action !== "turn_on" || ', ""), ("start included", "s.time >= P.start", "s.time > P.start"), ("07:00 is fine but earlier is not", ' || s.time < "07:00"', ""), ("night shift", "|| night.includes(`${p.first_name} ${p.last_name}`)", ""), ("once", "const told = new Set();", "const told = Object.assign([], {add(x) { this.push(x) }});")],
    "room_bills": [("floor", "if (!rooms.has(p.room_id)) continue;", ""), ("price change", ".at(-1).price", ".at(0).price"), ("last month", "end_date: last", "end_date: iso(now)"), ("two decimals", "cost.toFixed(2)", "cost.toFixed(3)")],
    "wasted_cooling": [("floor", "{floor: P.floor, sensor_type", "{floor: P.floor % 3 + 1, sensor_type"), ("cool days", ".filter(u => sums[u.date][0] / sums[u.date][1] < P.limit)", ""), ("average", "sums[u.date][0] / sums[u.date][1] < P.limit", "sums[u.date][0] / sums[u.date][1] >= P.limit")],
    "room_wishes": [("floor", "!rooms.has(room_id)", '!all(api.messages__list_messages, {person_id}).some(m => /\\d+ degrees/.test(m.text))'), ("latest", ".find(m => /\\d+ degrees/.test(m.text))", ".filter(m => /\\d+ degrees/.test(m.text)).at(-1)")],
    "comfort_requests": [("today", ".filter(m => new Date(m.time) >= today)", ""), ("fine again", "if (mine.some(m => /my room is fine/.test(m.text))) continue;", ""), ("open window", "if (open) api.messages__send_message({email, text});\n  else if", "if"), ("message", "api.messages__send_message({email, text})", "0"), ("only air conditioning", 'if (kind !== "warm" && kind !== "cold") continue;', 'if (kind === "warm") continue;'), ("brightness", ".brightness !== bright", ".brightness < 0"), ("turn on", "    api.devices__turn_on({device_id});", "")],
    "stock_orders": [("closed supplier", ".filter(o => o.supplier_id !== shut)", ""), ("open orders", '.reduce((s, o) => s + o.packs * x.pack_size, 0)', ".length * 0"), ("open, not received", ', status: "open"', ""), ("packs, not pieces", "o.packs * x.pack_size", "o.packs"), ("discontinued", " || x.discontinued", ""), ("minimum", "have >= x.minimum", "have >= x.target"), ("round up", "Math.ceil", "Math.floor"), ("cheapest", "a.price_per_pack - b.price_per_pack", "b.price_per_pack - a.price_per_pack")],
    "booking_conflicts": [("from tomorrow", ".filter(b => new Date(b.start_time) >= tomorrow)", ""), ("house meeting", "house(a) - house(b) || ", ""), ("guest", "guest(a) - guest(b) || ", ""), ("created first", "(a.created_at < b.created_at ? -1 : 1)", "(a.start_time < b.start_time ? -1 : 1)"), ("touching is fine", "a.start_time < b.end_time && b.start_time < a.end_time", "a.start_time <= b.end_time && b.start_time <= a.end_time"), ("message", "api.messages__send_message", "(() => 0)")],
    "visitor_arrival": [("confirmed", ', status: "confirmed"', ""), ("arrival order", "a.arrival_time < b.arrival_time ? -1 : 1", "a.arrival_time < b.arrival_time ? 1 : -1"), ("has a code", "if (!has.get(lock_id).has(person_id)) ", ""), ("by car", "by_car ? [main, garage] : [main]", "[main, garage]"), ("charger", "car.is_electric ? spots.findIndex(s => s.has_charger) : -1", "-1"), ("no charger for others", "spots.findIndex(s => !s.has_charger)", "0"), ("free", ".filter(s => !s.vehicle_id)", ".filter(s => !s.vehicle_id).slice(1)")],
    "leak_response": [("not the lights", 'device_type !== "light" && ', ""), ("ticket exists", "if (all(api.maintenance__list_tickets", "if (false && all(api.maintenance__list_tickets"), ("only open tickets", '{room_id, status: "open"}', "{room_id}"), ("dry rooms too", "dry.has(p.room_id)", "wet.some(d => d.room_id === p.room_id)"), ("valve", "api.water__close_valve", "(() => 0)")],
    "parking_time": [("inside the month", "Math.max(0, Math.min(b, high) - Math.max(a, low))", "(b > low && a < high ? b - a : 0)")],
    "filter_service": [("reached counts", "over(u) >= 0", "over(u) > 0"), ("over the lifetime", "over(b) - over(a)", "b.running_hours - a.running_hours"), ("order", ".sort((a, b) => over(b) - over(a))", ""), ("inventory", "api.inventory__take_item({item_id, quantity: 1});", ""), ("level", "api.ventilation__set_level({unit_id: u.unit_id, level: 1});", "")],
    "scene_update": [("later change", "/for the lamp, (\\d+) is right/", "/lamp is at (\\d+) percent/"), ("nothing more", "if (!plan.has(device_id)) api.scenes__remove_step({scene_id, device_id});", "0;"), ("ceiling light", 'put("Ceiling Light", "power", "off");', "")],
    "alarm_review": [("acknowledged or old", " || e.time < P.since", ""), ("guests", " && !guests.has(e.person_id)", ""), ("same floor", "rooms.get(d.room_id).floor === floor && ", ""), ("before, not after", "t - new Date(d.time) >= 0 && ", "Math.abs(t - new Date(d.time)) >= 0 && "), ("minutes", "<= minutes * 60000", "<= minutes * 120000"), ("cleaner", " || (name === free && [6, 7].includes(t.getHours()))", ""), ("cleaner hours", " && [6, 7].includes(t.getHours())", "")],
    "water_use": [("limit", "if (more >= P.percent) ", ""), ("week before", "(after / before - 1)", "(after / before)"), ("until yesterday", "end_date: day(1)", "end_date: day(2)")],
    "move_out": [("changed temperature", 'change.match(/now (\\d+) degrees/)', 'readPage("Moving Out").match(/(\\d+) degrees/)'), ("paused, not deleted", "api.schedules__update_schedule({schedule_id: s.schedule_id, enabled: false})", "api.schedules__delete_schedule({schedule_id: s.schedule_id})"), ("changed priority", 'change.match(/priority is now (\\w+)/)[1]', '"normal"'), ("not started yet", "if (new Date(b.start_time) > new Date()) ", ""), ("parking", "if (cars.includes(s.vehicle_id)) api", "if (false) api"), ("codes", "if (c.person_id === person_id) api", "if (false) api")],
    "agreed_bookings": [("cancelled", "do not need the room|", ""), ("refused", "if (!/Sure|works|Of course|(That|later) is fine/.test(rest)) continue;", ""), ("no answer", "if (!rest || ", "if ("), ("counter offer", "rest.match(/What about (\\d\\d:\\d\\d) to (\\d\\d:\\d\\d)/) || ", ""), ("moved", "/one hour later/.test(rest) ? 1 : 0", "0"), ("already booked", "if (all(api.bookings__list_bookings, {room_id, person_id}).some(x => x.start_time === start_time)) continue;", ""), ("this room", "m.text.includes(P.room) && ", "")],
    "recall_pets": [("exception", "if (rooms.has(room_id)) continue;", ""), ("no pet any more", "P.pets.map(", "[...P.pets, P.gone].map("), ("new pet", "P.pets.map(", "P.pets.filter(n => n !== P.came).map("), ("blinds", "api.blinds__set_position({device_id, position: P.position})", "0")],
    "good_night": [("floor", "{floor: P.floor}", "{}"), ("doors", "api.locks__lock_door({lock_id: x.lock_id})", "0"), ("blinds", "api.blinds__set_position({device_id, position: 0})", "0"), ("only these types", '["light", "tv", "speaker"].includes(device_type)', 'device_type !== "blind"')],
    "warm_rooms": [("floor", "{floor: P.floor, sensor_type", "{sensor_type"), ("limit", "if (api.sensors__show_sensor({sensor_id}).value <= P.limit) continue;", ""), ("turn on", "if (!api.devices__show_device({device_id}).is_on) api.devices__turn_on({device_id});", "")],
    "rain_notice": [("open", 'if (s.value === "open") ', ""), ("once", "new Set(open)", "open")],
    "busiest_room": [("from tomorrow", "if (start < day(1)) continue;", ""), ("7 days", "if (start >= day(P.days + 1)) continue;", ""), ("hours, not bookings", "+ (new Date(b.end_time) - start)", "+ 1")],
    "recall_people": [("left", "of P.members", "of [...P.members, P.gone]"), ("joined", "of P.members", "of P.members.filter(n => n !== P.came)")],
    "recall_settings": [("on", " || !now.is_on", ""), ("changed", "brightness: P.new", "brightness: P.old"), ("speakers", "api.speakers__set_volume({device_id, volume: P.volume})", "0")],
}
# (kind, skip): the skip changes nothing in this kind on purpose
SAME = {("agreed_bookings", "no answer")}


def damaged(calls):
    """Python-level variations of a correct run: (kind, calls)."""
    end = len(calls) - 1
    writes = [i for i, (n, _) in enumerate(calls[:end]) if API[n]["write"]]
    yield "nothing", [("supervisor__complete_task", {})]
    yield "unfinished", calls[:end]
    yield "gave up", [*calls[:end], (calls[end][0], {**calls[end][1], "status": "fail"})]
    yield "extra note", [*calls[:end], ("notes__create_note", {"title": "x", "content": "y"}), calls[end]]
    if calls[end][1].get("answer") is None:
        yield "answer not asked for", [*calls[:end], (calls[end][0], {"answer": "Done"})]
    else:
        answer = calls[end][1]["answer"]
        wrong = answer + 0.01 if isinstance(answer, float) else "Room 999"
        yield "wrong answer", [*calls[:end], (calls[end][0], {"answer": wrong})]
        yield "no answer", [*calls[:end], (calls[end][0], {})]
    for i in writes:
        yield "one write missing", [c for j, c in enumerate(calls) if j != i]


def main():
    catalog.build_iot()
    only = sys.argv[1:]  # kinds to check, all if empty
    tasks = [t for t in iot.task_ids() if not only or t.rsplit("_", 1)[0] in only]
    assert len({iot.instruction(t) for t in iot.task_ids()}) == len(iot.task_ids()), "two tasks have the same request"
    pool, worlds = Queue(), [World("iot") for _ in range(WORKERS)]
    for w in worlds:
        pool.put(w)

    def play(job):
        number, task, code = job
        world = pool.get()
        try:
            result = script.play(world, task, f"iot-check/{number}", [code])
            return {**result, **world.request("calls")}
        finally:
            pool.put(world)

    jobs = [(t, "solution", iot.solution(t)) for t in tasks]
    for t in tasks:
        code = iot.solution(t)
        for name, a, b in [("one page only", *ONE_PAGE), *SKIPS[t.rsplit("_", 1)[0]]]:
            assert code.count(a) == 1, (t, name)
            if (t, name) == ("room_wishes_3", "floor"):
                continue  # this one asks for every floor
            if name == "one page only" and t.startswith(("room_swap", "recall_people", "move_out")):
                continue  # the few devices of a room fit on one page
            if (t.rsplit("_", 1)[0], name) in SAME:
                continue
            jobs.append((t, "skips: " + name, code.replace(a, b)))
    with ThreadPoolExecutor(WORKERS) as ex:
        results = list(ex.map(play, ((i, t, c) for i, (t, _, c) in enumerate(jobs))))
    for w in worlds:
        w.stop()

    gold, bad, stats = {}, [], {}
    for (task, kind, code), r in zip(jobs, results, strict=True):
        if kind == "solution":
            if not r["success"] or r["errors"] or not all(ok for *_, ok in r["calls"]):
                bad.append((task, r["problems"], r["errors"]))
            gold[task] = [(n, a) for n, a, _ in r["calls"]]
            lines = len([x for x in code.splitlines()[11:] if x.strip()])
            stats[task] = (len(gold[task]), len({n for n, _ in gold[task]}), lines)
    print("solutions passed", len(tasks) - len(bad), "/", len(tasks), bad[:3])
    old = json.loads((IOT / "gold.json").read_text()) if only else {}
    (IOT / "gold.json").write_text(json.dumps(old | gold))

    leaks, count = [], {}
    for (task, kind, _), r in zip(jobs, results, strict=True):
        if kind != "solution":
            count["one condition skipped"] = count.get("one condition skipped", 0) + 1
            if r["success"]:
                leaks.append((task, kind))
            elif r["errors"] and kind != "skips: one page only":  # a crash proves nothing
                leaks.append((task, kind, "crashed", r["errors"]))
    host = iot.Host()
    for task in tasks:
        for kind, calls in damaged(gold[task]):
            host.open(task)
            for name, args in calls:
                service, function = name.split("__")
                host.call(service, function, args)
            count[kind] = count.get(kind, 0) + 1
            if host.evaluate()["success"]:
                leaks.append((task, kind))
    print("wrong runs", sum(count.values()), count)
    print("wrongly passed or crashed", len(leaks), leaks)
    for level in (1, 2, 3):
        if only:
            break
        part = [stats[t] for t in tasks if iot.SCENARIOS[t.rsplit("_", 1)[0]].level == level]
        services = [len(iot.SCENARIOS[t.rsplit("_", 1)[0]].services) for t in tasks if iot.SCENARIOS[t.rsplit("_", 1)[0]].level == level]
        mean = [round(sum(x) / len(part), 1) for x in zip(*part, strict=True)]
        print(f"level {level}: tasks {len(part)}, services {sum(services) / len(services):.1f}, function kinds {mean[1]}, calls {mean[0]} ({min(p[0] for p in part)}-{max(p[0] for p in part)}), lines {mean[2]}")
    for name, s in iot.SCENARIOS.items():
        if only and name not in only:
            continue
        used = {n.split("__")[0] for n, _ in gold[name + "_1"]} - {"supervisor"}
        if sorted(used) != s.services:
            print("service list differs", name, sorted(used), s.services)
    return bool(bad or leaks)


if __name__ == "__main__":
    sys.exit(main())
