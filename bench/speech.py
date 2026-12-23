"""Speech recognition before and speech output after a request, as fixed GPU work.

Only the load is real. The agent always gets the exact text of the request, so speech cannot
change the accuracy. The work follows from the number of words in the request, never from the
model's answer, so every run and every server gets the same speech work."""

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from .docker import IMAGE, docker

FRAMES = 5  # audio frames per word: 150 words a minute, 12.5 frames a second as in Qwen3-ASR and Qwen3-TTS
TOKENS = 1.3  # text tokens per word
SPOKEN = 25  # words of every spoken reply, about two sentences or 10 s


def post(address, read, write, origin):
    sent = time.monotonic()
    body = json.dumps({"read": read, "write": write}).encode()
    try:
        with urllib.request.urlopen(f"http://{address}/", body, timeout=600) as r:
            work = json.load(r)["work"]
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Speech work failed: {exc.read().decode()}") from exc
    # seconds - work is the wait for the speech of other users
    return {"read": read, "write": write, "sent": round(sent - origin, 6), "seconds": round(time.monotonic() - sent, 6), "work": round(work, 6)}


def listen(addresses, text, origin):
    words = len(text.split())
    return post(addresses["stt"], FRAMES * words, round(TOKENS * words), origin)


def speak(addresses, origin):
    return post(addresses["tts"], round(TOKENS * SPOKEN), FRAMES * SPOKEN, origin)


class Models:
    """bench/speech_load.py twice, one container each for STT and TTS."""

    def __init__(self, size, gpu):
        self.size, self.gpu, self.addresses = size, gpu, None

    def __enter__(self):
        if not self.size:
            return self
        script = Path(__file__).with_name("speech_load.py")
        try:
            for kind in ("stt", "tts"):
                got = docker(
                    f"run -d --name agent-bench-{kind} --gpus '\"device={self.gpu}\"' -p 127.0.0.1::8000 "
                    f"-v {script}:/load.py:ro --entrypoint python3 {IMAGE} /load.py --size {self.size}"
                )
                if got.returncode:
                    raise SystemExit(f"{kind} did not start: {got.stderr[-500:]}")
            self.addresses = {kind: self.ready(kind) for kind in ("stt", "tts")}
        except BaseException:
            self.__exit__()
            raise
        return self

    def ready(self, kind):
        for _ in range(120):
            log = docker(f"logs agent-bench-{kind}")
            if '"ready"' in log.stdout:
                return docker(f"port agent-bench-{kind} 8000").stdout.split()[0]
            if docker(f"inspect -f '{{{{.State.Running}}}}' agent-bench-{kind}").stdout.strip() != "true":
                break
            time.sleep(1)
        raise SystemExit(f"{kind} did not get ready: {log.stderr[-500:]}")

    def __exit__(self, *_):
        if self.size:
            docker("rm -f agent-bench-stt agent-bench-tts")
