"""The GPU work of a speech model, without speech. Same text length, same work, every time.

A decoder-only transformer in BF16 with random weights, built like the language part of
Qwen3-ASR 1.7B (width 2048, 8 KV heads, SwiGLU 6144). A job reads `read` tokens in one pass and
then writes `write` tokens one by one, each needing all weights. The output means nothing.

STT: reads audio frames, writes the words. TTS: reads the words, writes audio frames.
One job at a time, others wait in order. Runs in a container with PyTorch, bench.qps starts it."""

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import torch
import torch.nn.functional as F

WIDTH, HEADS, KV_HEADS, HEAD, INNER = 2048, 16, 8, 128, 6144
LAYER = 2 * WIDTH * WIDTH + 2 * WIDTH * KV_HEADS * HEAD + 3 * WIDTH * INNER  # weights in one layer


class Layer(torch.nn.Module):
    def __init__(self, longest):
        super().__init__()
        line = lambda a, b: torch.nn.Linear(a, b, bias=False)
        self.q, self.k, self.v = line(WIDTH, HEADS * HEAD), line(WIDTH, KV_HEADS * HEAD), line(WIDTH, KV_HEADS * HEAD)
        self.o, self.gate, self.up, self.down = line(HEADS * HEAD, WIDTH), line(WIDTH, INNER), line(WIDTH, INNER), line(INNER, WIDTH)
        for name in ("keys", "values"):
            self.register_buffer(name, torch.zeros(1, KV_HEADS, longest, HEAD))

    def forward(self, x, at, mask, end):
        n = x.shape[1]
        h = F.rms_norm(x, (WIDTH,))
        q = self.q(h).view(1, n, HEADS, HEAD).transpose(1, 2)
        self.keys.index_copy_(2, at, self.k(h).view(1, n, KV_HEADS, HEAD).transpose(1, 2))
        self.values.index_copy_(2, at, self.v(h).view(1, n, KV_HEADS, HEAD).transpose(1, 2))
        k, v = (c[:, :, :end].repeat_interleave(HEADS // KV_HEADS, 1) for c in (self.keys, self.values))
        x = x + self.o(F.scaled_dot_product_attention(q, k, v, attn_mask=mask).transpose(1, 2).reshape(1, n, -1))
        h = F.rms_norm(x, (WIDTH,))
        return x + self.down(F.silu(self.gate(h)) * self.up(h))


class Model:
    def __init__(self, billions, longest):
        self.longest = longest
        torch.set_default_dtype(torch.bfloat16)
        with torch.device("cuda"):
            self.layers = torch.nn.ModuleList(Layer(longest) for _ in range(max(1, round(billions * 1e9 / LAYER))))
            self.mask = torch.ones(longest, longest, dtype=torch.bool).tril()
            self.input = torch.randn(1, longest, WIDTH)
            self.places = torch.arange(longest)
        self.weights = sum(p.numel() for p in self.layers.parameters())
        self.lock = threading.Lock()

    def step(self, x, start):
        end = start + x.shape[1]
        for layer in self.layers:
            x = layer(x, self.places[start:end], self.mask[start:end, :end], end)
        return x

    @torch.no_grad()
    def job(self, read, write):
        """Seconds of work, without the wait for other jobs."""
        if read + write > self.longest:
            raise ValueError(f"at most {self.longest} tokens")
        with self.lock:
            start = time.monotonic()
            x = self.step(self.input[:, :read], 0)[:, -1:]
            for i in range(read, read + write):
                x = F.rms_norm(self.step(x, i), (WIDTH,))
                x[0, 0, 0].item()  # a real model reads the token it wrote before the next step
            return time.monotonic() - start


def serve(model, port):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                code, out = 200, {"work": model.job(body["read"], body["write"])}
            except Exception as exc:
                code, out = 500, {"error": repr(exc)[:300]}
            data = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--size", type=float, required=True, help="billions of weights")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--longest", type=int, default=1024)
    args = p.parse_args()
    model = Model(args.size, args.longest)
    for _ in range(3):
        model.job(100, 30)
    speed = {f"{r}+{w}": round(1000 * min(model.job(r, w) for _ in range(3)), 1) for r, w in ((100, 1), (100, 101), (500, 1))}
    print(json.dumps({"ready": True, "weights": model.weights, "ms": speed}), flush=True)
    serve(model, args.port)
