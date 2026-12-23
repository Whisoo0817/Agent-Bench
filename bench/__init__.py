from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor"
ENGINE = ROOT / "engine"
CATALOG = ROOT / "build" / "catalog"
IOT = ROOT / "build" / "iot"
GUIDES = {"iot": ROOT / "iot/GUIDE.md", "appworld": ENGINE / "spaces/appworld/GUIDE.md"}


def suite(split):
    return "iot" if split in ("iot", "session") else "appworld"
