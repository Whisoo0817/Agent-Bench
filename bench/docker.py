"""Containers for the extra GPU work next to the LLM server. Any image with PyTorch and CUDA works."""

import os
import shlex
import subprocess
from functools import cache

IMAGE = os.environ.get("BENCH_IMAGE", "vllm/vllm-openai@sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1")


@cache
def direct():
    """False when the user belongs to the docker group but this login does not know it yet."""
    return subprocess.run(["docker", "version"], capture_output=True).returncode == 0


def docker(command):
    words = ["docker", *shlex.split(command)] if direct() else ["sg", "docker", "-c", f"docker {command}"]
    return subprocess.run(words, capture_output=True, text=True)
