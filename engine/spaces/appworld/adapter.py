"""Expose AppWorld's public API documentation and forward calls to one task world."""

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(os.environ["JOI_SITE"])
SITE = json.loads((ROOT / "site.json").read_text())
ONTOLOGY = Path(SITE["catalog"]) / "ontology"
GUIDE = (Path(__file__).parent / "GUIDE.md").read_text()
# The task clock is fixed. Without this, new Date() would return today's real date.
PRELUDE = """(() => {
  const Real = Date, now = %d;
  globalThis.Date = class extends Real {
    constructor(...args) { args.length ? super(...args) : super(now); }
    static now() { return now; }
  };
})()""" % SITE["now_ms"]


def _call(name, args):
    if not isinstance(args, dict):
        raise ValueError("Pass one object with named parameters, e.g. {page_index: 0}.")
    app, api = name.split("__", 1)
    request = urllib.request.Request(
        SITE["url"] + "/call",
        data=json.dumps({"app": app, "api": api, "args": args}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            reply = json.load(response)
    except OSError as exc:
        raise ValueError(f"World connection failed: {exc}") from exc
    if not reply["ok"]:
        raise ValueError(reply["error"])
    return reply["data"]


def _function(name, doc):
    def call(args={}):  # noqa: B006 - shown to the model as the default
        return _call(name, args)

    call.__name__ = name
    call.__doc__ = doc
    return call


EXPORTS = tuple(
    _function(name, doc)
    for name, doc in json.loads((Path(SITE["catalog"]) / "api.json").read_text()).items()
)
