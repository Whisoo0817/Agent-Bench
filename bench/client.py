"""Streaming chat client. Times every call and keeps exactly what was sent."""

import http.client
import json
import os
import time
from urllib.parse import urlsplit

TOOL = {
    "type": "function",
    "function": {
        "name": "js",
        "description": (
            "Run synchronous JavaScript. The result is the last expression, or the values "
            'given to print(...). recall("obs1") returns a recent result by its ref. '
            "ls(prefix), read(path) and grep(words, prefix) work on the files. "
            "Call app functions as api.app__function({name: value}). "
            'Example: ls("ontology/").map(p => p)'
        ),
        "parameters": {
            "type": "object",
            "properties": {"code": {"type": "string"}},
            "required": ["code"],
            "additionalProperties": False,
        },
    },
}


class CallError(RuntimeError):
    pass


def connect(url, timeout):
    kind = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    return kind(url.hostname, url.port, timeout=timeout)


def headers():
    key = os.environ.get("OPENAI_API_KEY")
    return {"Authorization": f"Bearer {key}"} if key else {}


def models(base_url):
    url = urlsplit(base_url)
    conn = connect(url, 10)
    try:
        conn.request("GET", url.path.rstrip("/") + "/models", headers=headers())
        return json.loads(conn.getresponse().read())
    finally:
        conn.close()


def check(base_url, model, wait=0):
    """The model list of the server. Stops with a clear message when the server or the model is missing."""
    until = time.monotonic() + wait
    while True:
        try:
            found = models(base_url)
            names = [m["id"] for m in found["data"]]
            break
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as exc:
            if time.monotonic() >= until:
                raise SystemExit(f"No model list at {base_url}/models ({exc!r}). Is the server ready, and does the URL end in /v1?") from exc
            time.sleep(1)
    if model not in names:
        raise SystemExit(f"The server at {base_url} has no model {model!r}, only {names}")
    return found


def chat(base_url, body, timeout=600, task=""):
    """task goes into a header that only the scripted server reads. Return (message, usage, timing). Times are seconds from the moment of sending."""
    url = urlsplit(base_url)
    conn = connect(url, timeout)
    payload = json.dumps(
        {**body, "stream": True, "stream_options": {"include_usage": True}}
    ).encode()
    started = time.monotonic()
    first = last = finish = None
    text, thought, calls, usage, name = [], [], {}, {}, None
    ended = False
    try:
        conn.request(
            "POST",
            url.path.rstrip("/") + "/chat/completions",
            payload,
            {"Content-Type": "application/json", "X-Task": task, **headers()},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise CallError(f"HTTP {response.status}: {response.read(500).decode()}")
        for raw in response:
            line = raw.decode().strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                ended = True
                break
            event = json.loads(data)
            if "error" in event:
                raise CallError(str(event["error"])[:500])
            usage = event.get("usage") or usage
            name = event.get("id") or name
            for choice in event.get("choices") or []:
                delta = choice.get("delta") or {}
                thinking = delta.get("reasoning_content") or delta.get("reasoning")
                if thinking or delta.get("content") or delta.get("tool_calls"):
                    last = time.monotonic()
                    first = first or last
                if thinking:
                    thought.append(thinking)
                if delta.get("content"):
                    text.append(delta["content"])
                for part in delta.get("tool_calls") or []:
                    slot = calls.setdefault(
                        part.get("index", 0), {"id": "", "name": "", "arguments": ""}
                    )
                    fn = part.get("function") or {}
                    slot["id"] = part.get("id") or slot["id"]
                    slot["name"] = fn.get("name") or slot["name"]
                    slot["arguments"] += fn.get("arguments") or ""
                finish = choice.get("finish_reason") or finish
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise CallError(repr(exc)[:500]) from exc
    finally:
        conn.close()
    if not ended:
        raise CallError("The stream ended without a complete answer")
    if first is None:  # the model said nothing, which is its own mistake and not an error of the server
        first = last = time.monotonic()
    message = {"role": "assistant", "content": "".join(text)}
    if thought:
        message["reasoning_content"] = "".join(thought)
    if calls:
        message["tool_calls"] = [
            {
                "id": c["id"] or f"call_{i}",
                "type": "function",
                "function": {"name": c["name"], "arguments": c["arguments"]},
            }
            for i, c in sorted(calls.items())
        ]
    out = usage.get("completion_tokens", 0)
    return (
        message,
        {**usage, "finish_reason": finish},
        {
            "ttft": first - started,
            "tpot": (last - first) / (out - 1) if out > 1 else 0.0,
            "seconds": time.monotonic() - started,
            "id": name,  # finds the call in the log of the server
        },
    )
