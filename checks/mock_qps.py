"""bench.qps against a scripted server whose limit is known. Needs no model.

Every call takes 0.2 s and at most 2 run at once, so no number of users gets more than 10 calls per second.
Then the same with speech work of a known length around every request."""

import json

import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench import ROOT, mock, qps, speech


class Fake(BaseHTTPRequestHandler):
    """Speech work that takes 10 ms for every token it writes."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        time.sleep(body["write"] / 100)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"work": body["write"] / 100}).encode())

    def log_message(self, *_):
        pass


class Models(speech.Models):
    def __enter__(self):
        if self.size:
            fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
            threading.Thread(target=fake.serve_forever, daemon=True).start()
            self.addresses = dict.fromkeys(("stt", "tts"), f"127.0.0.1:{fake.server_port}")
        return self

    def __exit__(self, *_):
        pass

if __name__ == "__main__":
    out = ROOT / "runs/mock/qps"
    shutil.rmtree(out, ignore_errors=True)
    server, url = mock.Mock(ttft=0.2, slots=2).start()
    table = qps.main(["--url", url, "--model", "gold", "--level", "2", "--limit", "24", "--server", "mock", "--users", "1", "2", "6", "--out", str(out)])
    one, two, six = (r["calls_per_s"] for r in table)
    good = all(r["passed"] == r["requests"] and not r["errors"] for r in table)
    good &= one < 5 and 1.8 < two / one < 2.1 and 9.3 < six < 10.4  # calls cut by the end of the window are counted in part
    print("ok" if good else "WRONG", one, two, six)

    speech.Models, qps.Watch.__enter__, qps.Watch.__exit__ = Models, lambda self: self, lambda *_: None
    out = out.with_name("qps-speech")
    shutil.rmtree(out, ignore_errors=True)
    voiced = qps.main(["--url", url, "--model", "gold", "--level", "2", "--limit", "24", "--server", "mock", "--users", "1", "--speech", "--gpu", "none", "--out", str(out)])[0]
    plain = {t["id"]: t["seconds"] for t in qps.rows(ROOT / "runs/mock/qps/u1-r1", "tasks")}
    more = [t["seconds"] - plain[t["id"]] - t["stt"]["work"] - 1.25 for t in qps.rows(out / "u1-r1", "tasks")]
    fine = voiced["passed"] == voiced["requests"] and max(map(abs, more)) < 0.15 and abs(sum(voiced["time_share"].values()) - 1) < 0.01
    print("speech", "ok" if fine else "WRONG", round(max(map(abs, more)), 3), voiced["time_share"])
    good &= fine
    sys.exit(not good)
