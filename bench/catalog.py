"""Write the function documentation of both suites in the engine's file layout."""

import json
import shutil

from . import CATALOG, IOT, VENDOR

HIDDEN = {"admin", "api_docs"}  # The engine's ls/read/grep replace the documentation app.


def describe(row):
    lines = [row["description"]]
    if row["parameters"]:
        lines.append("Parameters:")
    for p in row["parameters"]:
        need = "required" if p["required"] else f"default {json.dumps(p['default'])}"
        extra = "".join(f", {c}" for c in p.get("constraints") or [])
        lines.append(f"- {p['name']} ({p['type']}, {need}{extra}): {p['description']}")
    lines.append("Returns: " + json.dumps(row["response_schemas"]["success"]))
    return "\n".join(lines)


def build(out=CATALOG):
    from appworld.apps import APP_TO_DESCRIPTION

    shutil.rmtree(out, ignore_errors=True)
    functions = out / "ontology" / "functions"
    functions.mkdir(parents=True)
    docs, apps = {}, []
    for path in sorted((VENDOR / "data/api_docs/standard").glob("*.json")):
        app = path.stem
        if app in HIDDEN:
            continue
        rows = json.loads(path.read_text())
        apps.append({"app": app, "description": APP_TO_DESCRIPTION[app]})
        listing = []
        for api, row in rows.items():
            name = f"{app}__{api}"
            docs[name] = describe(row)
            listing.append({"name": name, "description": row["description"]})
        dump(functions / f"{app}.json", listing)
    dump(out / "ontology/apps.json", apps)
    dump(out / "api.json", docs)
    return docs


def dump(path, rows):
    # One record per line keeps grep results short.
    if isinstance(rows, list):
        text = "[\n" + ",\n".join(json.dumps(r) for r in rows) + "\n]\n"
    else:
        text = json.dumps(rows)
    path.write_text(text)


def build_iot(out=IOT / "catalog"):
    from iot.services import API, SERVICES, document

    shutil.rmtree(out, ignore_errors=True)
    functions = out / "ontology" / "functions"
    functions.mkdir(parents=True)
    for service in SERVICES:
        rows = [{"name": n, "description": f["description"]} for n, f in API.items() if n.startswith(service + "__")]
        dump(functions / f"{service}.json", rows)
    dump(out / "ontology/apps.json", [{"app": k, "description": v} for k, v in SERVICES.items()])
    docs = {name: document(name) for name in API}
    dump(out / "api.json", docs)
    return docs


if __name__ == "__main__":
    print("iot", len(build_iot()), "functions")
    if VENDOR.exists():
        print("appworld", len(build()), "functions")
