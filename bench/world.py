"""One AppWorld task in its own process. AppWorld freezes the clock process-wide,
so agents and timers must live elsewhere and talk to it over localhost."""

import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import CATALOG, IOT, ROOT, VENDOR


# Options of AppWorld's Python client, not parameters of any app function.
RESERVED = {"_app_name", "_api_name", "client", "raise_on_failure", "show", "track"}


class Host:
    def __init__(self):
        self.world = None

    def open(self, task, name, reveal=False):
        from appworld import AppWorld

        self.close()
        self.world = AppWorld(
            task_id=task,
            experiment_name=name,
            max_api_calls_per_interaction=10**9,  # The JS tool applies AppWorld's 1000.
            ground_truth_mode="full" if reveal else "minimal",
        )
        t = self.world.task
        now = t.datetime.isoformat()[:19]
        return {
            "instruction": t.instruction,
            "supervisor": dict(t.supervisor),
            "now": now,
            "now_ms": int(datetime.fromisoformat(now).replace(tzinfo=UTC).timestamp() * 1000),
        }

    def call(self, app, api, args):
        if app in ("admin", "api_docs"):
            return {"ok": False, "error": f"No function named {app}__{api}."}
        if reserved := RESERVED & args.keys():
            return {"ok": False, "error": f"Unknown parameters {sorted(reserved)}."}
        try:
            data = self.world.requester.request(app, api, **args)
        except Exception as exc:  # invalid model arguments must not stop the world
            return {"ok": False, "error": str(exc)[:1500]}
        return {"ok": True, "data": data}

    def evaluate(self):
        # A no-op execution makes AppWorld save the end state it grades.
        self.world.execute("pass")
        result = self.world.evaluate()
        return {
            "success": bool(result.success),
            "passed": result.pass_count,
            "tests": result.num_tests,
            "completed": bool(self.world.task_completed()),
            "api_calls": len(self.world.requester.requests),
        }

    def close(self):
        if self.world:
            self.world.close()
            self.world = None


def serve(suite):
    if suite == "iot":
        from iot.world import Host as IotHost

        host = IotHost()
    else:
        os.chdir(VENDOR)
        import appworld

        appworld.update_root(str(VENDOR))
        host = Host()
    # stdin closes when the parent ends, even after a crash.
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            try:
                reply = getattr(host, self.path[1:])(**json.loads(body)) or {}
                code = 200
            except Exception as exc:
                reply, code = {"error": repr(exc)[:2000]}, 500
            data = json.dumps(reply, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    print("PORT", server.server_port, flush=True)
    server.serve_forever()


class World:
    """Client side. Keep one process and reuse it for many tasks."""

    def __init__(self, suite="appworld"):
        self.catalog = IOT / "catalog" if suite == "iot" else CATALOG
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "bench.world", suite],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        for line in self.proc.stdout:
            if line.startswith("PORT"):
                self.url = f"http://127.0.0.1:{line.split()[1]}"
                break
        else:
            raise RuntimeError("World process did not start")

    def request(self, method, **kwargs):
        req = urllib.request.Request(
            f"{self.url}/{method}", data=json.dumps(kwargs).encode()
        )
        try:
            with urllib.request.urlopen(req, timeout=180) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(exc.read().decode()) from exc

    def site(self, info, folder):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "site.json").write_text(
            json.dumps(
                {"url": self.url, "catalog": str(self.catalog), "now_ms": info["now_ms"]}
            )
        )
        return folder

    def stop(self):
        self.proc.terminate()
        self.proc.wait(10)


if __name__ == "__main__":
    serve(sys.argv[1])
