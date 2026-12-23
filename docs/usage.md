# Usage in detail

## Choosing tasks

| By | Option |
|---|---|
| Set | `--split iot` (default) or `--split session` |
| Type | `--type control memory` |
| Level | `--level 1 2 3` |
| One of every kind, 36 tasks | `--short` |
| Service | `--app sensors locks` |
| Single tasks | `--task guest_codes_1` |
| First N | `--limit 10` |

Options can be combined. Only the chosen tasks count. `score.json` in the folder of a run has the choice and the accuracy of every type and level. Options of the agent: `--steps` (JS calls per request), `--error-streak`, `--result-chars` (longest tool result, sets how fast the context grows), `--max-tokens`, `--no-thinking`.

The turn number stands in the user message. `--turn-marker system` puts it into the system prompt, as the agent did at first. That changes the start of the prompt with every new request of a conversation, so the server cannot reuse its prefix cache. For single requests it makes no difference to the cache.

## Accuracy only

`bench.live` takes the same options without the load measurement. With `--rate` requests arrive at random times instead, at most `--agents` at once; the wait for a free agent is in `late`, not in `seconds`. `--agents` is the number of users.

```bash
.venv/bin/python -m bench.live --url URL --model MODEL --server "baseline" --agents 4 --out runs/acc-1
.venv/bin/python -m bench.report runs/acc-1        # how tasks failed, calls, prompt lengths
.venv/bin/python checks/iot_failures.py runs/acc-1 # what exactly was wrong
```

## Sessions

Eight requests in one conversation and one building, 12 sessions, 96 requests. Prompts grow to about 110,000 tokens, so the server needs a context of 131,072.

```bash
.venv/bin/python -m bench.live --split session --agents 3 ... --out runs/sess-1
.venv/bin/python -m bench.live --split session --isolated --agents 3 ... --out runs/alone-1
.venv/bin/python -m bench.context --sessions runs/sess-1 --alone runs/alone-1
```

`--isolated` asks the same requests in the same building state, each in a new conversation. The difference is the effect of the long context. Each request is graded on its own. After a wrong one the building is set to the correct state before the next request, but the conversation stays as it is. The composition is fixed in `iot/sessions.json`.

## Speech

`bench/speech_load.py` runs twice, in one container each for STT and TTS. It is a decoder-only transformer in BF16 with random weights and the layer layout of the language part of Qwen3-ASR 1.7B (width 2048, 8 KV heads, SwiGLU 6144). `--speech SIZE` sets the number of weights in billions through the number of layers.

- **STT** reads 5 audio frames per word of the request in one pass (150 words a minute, 12.5 frames a second) and writes 1.3 tokens per word, one at a time. The same request always gives the same work.
- **TTS** reads 25 words and writes 125 frames, one at a time, about 10 seconds of speech. It does not follow the length of the agent's answer, because that differs from run to run.
- Each handles one job at a time, others wait. In `tasks.jsonl`, `seconds` includes the wait and `work` does not.
- With 1.0 billion weights and a free RTX 5090: STT 0.02–0.3 s, TTS 0.36 s, about 2.7 GB of memory each.

## Background load

`--background 30` gives the GPU matrix multiplications that take 30% of the time on the free GPU. Next to a busy server the same work takes longer. `background_done` says how much of the planned work was done. Work that is late is skipped, so a slow server gets a little less of it.

## The timeline figure

```bash
.venv/bin/python -m bench.timeline runs/a/u4-r1 "4 users" runs/b/u8-r1 "8 users" --out timeline.svg
```

A client cannot tell waiting in the server's queue from prefill, so both appear as prefill. With `--log`, the request log of Ninfer, waiting is separate. It is drawn in grey, like tool calls. `--begin` and `--seconds` choose the part to show.

## Replay

`bench.replay` sends the recorded calls of a run again at fixed arrival rates with the recorded output lengths, so the agent's path no longer changes. The server must support `min_tokens` and `ignore_eos`. It has only been tested with the scripted server so far.

```bash
.venv/bin/python -m bench.replay runs/acc-1 --model MODEL --solo --out runs/solo
.venv/bin/python -m bench.replay runs/acc-1 --model MODEL --baseline runs/solo/baseline.json --rates 0.05 0.1 0.2 --out runs/sweep
```

## Self-checks

```bash
.venv/bin/python checks/iot.py                    # solutions pass, damaged solutions fail. Writes build/iot/gold.json
.venv/bin/python checks/iot_sessions.py           # the same for sessions
.venv/bin/python checks/iot_tool.py               # the sandbox of the js tool
.venv/bin/python checks/mock_live.py gold iot     # everything against a scripted server (after checks/iot.py)
.venv/bin/python checks/mock_qps.py               # throughput against a server with a known limit
.venv/bin/python -m unittest tests.test_bench     # after checks/iot.py
```

After changing a function in `iot/`, run `python -m bench.catalog` and `python -m iot.review` (writes `iot/TASKS.md`).

## AppWorld

The original AppWorld tasks can run in the same harness for reference. Their data may only be redistributed encrypted, so it is not in this repository and must not be committed.

```bash
uv pip install --python .venv/bin/python appworld==0.1.3.post1
.venv/bin/appworld install && .venv/bin/appworld download data --root $PWD/vendor
.venv/bin/python -m bench.catalog
.venv/bin/python -m bench.live --split dev ...
```
