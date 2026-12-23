"""A scripted model server for testing the benchmark without a GPU.
The model name picks the behaviour: gold, or one kind of damage from bench.script."""

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import script


class Mock:
    def __init__(self, ttft=0.0, tpot=0.0, slots=64, fail_every=0):
        self.ttft, self.tpot, self.fail_every = ttft, tpot, fail_every
        self.slots = threading.Semaphore(slots)
        self.count, self.lock = 0, threading.Lock()

    def answer(self, body, task):
        """Next scripted step as (content, code, tokens)."""
        if body.get("min_tokens"):
            return "x", None, body["min_tokens"]
        calls = script.gold(task)
        if body["model"] != "gold":
            calls = script.damage(calls, body["model"]) or calls
        steps = list(script.steps(calls))
        roles = [m["role"] for m in body["messages"]]
        done = roles[::-1].index("user")  # messages since the last request
        done = roles[len(roles) - done :].count("assistant")
        if done < len(steps):
            return "", steps[done], len(steps[done]) // 4
        return "Done.", None, 2

    def make(self):
        mock = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def do_GET(self):
                self.reply(200, {"data": [{"id": k} for k in ("gold", "unfinished", "wrong_answer", "missing_write", "extra_write")]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with mock.lock:
                    mock.count += 1
                    number = mock.count
                if mock.fail_every and number % mock.fail_every == 0:
                    return self.reply(500, {"error": "scripted failure"})
                content, code, tokens = mock.answer(body, self.headers.get("X-Task", ""))
                with mock.slots:
                    time.sleep(mock.ttft)
                    self.send_response(200)
                    self.end_headers()
                    self.event({"content": content or None, "reasoning_content": None if content else "t"})
                    time.sleep(mock.tpot * max(0, tokens - 1))
                    if code is not None:
                        fn = {"name": "js", "arguments": json.dumps({"code": code})}
                        self.event({"tool_calls": [{"index": 0, "id": f"c{number}", "function": fn}]})
                    else:
                        self.event({"content": "."})
                    self.event({}, "tool_calls" if code is not None else "stop")
                size = sum(len(json.dumps(m)) for m in body["messages"]) // 4
                usage = {"prompt_tokens": size, "completion_tokens": tokens}
                self.wfile.write(f"data: {json.dumps({'choices': [], 'usage': usage})}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

            def event(self, delta, finish=None):
                row = {"choices": [{"delta": delta, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(row)}\n\n".encode())
                self.wfile.flush()

            def reply(self, code, row):
                data = json.dumps(row).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        return Handler

    def start(self, port=0):
        server = ThreadingHTTPServer(("127.0.0.1", port), self.make())
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server, f"http://127.0.0.1:{server.server_port}/v1"


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8199)
    p.add_argument("--ttft", type=float, default=0.02)
    p.add_argument("--tpot", type=float, default=0.0)
    p.add_argument("--slots", type=int, default=64)
    a = p.parse_args()
    print(Mock(a.ttft, a.tpot, a.slots).start(a.port)[1], flush=True)
    threading.Event().wait()
