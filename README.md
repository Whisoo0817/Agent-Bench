# JOI Agent Bench

A benchmark for serving LLM agents. It answers two questions about a serving setup in one run:

- **How fast is it?** Requests per second with N users who keep the server busy.
- **Is the agent still right?** Every request is graded by the state it leaves behind, so you see when an optimization (sparse attention, KV cache quantization, ...) costs accuracy.

The workload is an agent that manages a simulated smart building. The agent writes short JavaScript programs that call the functions, looks at the results and continues until the work is done. No real devices, no LLM judge.

![What each user's request is doing over time](docs/timeline.svg)

*Seconds 20 to 60 of three runs, one row per user. A request is speech recognition (STT), then many short LLM calls (prefill and decode), then speech output (TTS). A vertical line marks its end, and the user's next request follows at once. Grey is time without the model: a tool call, or in (b) mostly waiting, because the server works on 4 calls at a time. Qwen4-35B-A3B on one RTX 5090.*

## Workload

| | |
|---|---|
| **Domain** | A smart home and office building: residents, staff and visitors, rooms, devices |
| **Services** | 24 with 79 functions: lights, blinds, climate, ventilation, sensors, locks, energy, water, schedules, scenes, bookings, visits, parking, maintenance, messages, handbook, ... |
| **Requests** | 100 single requests, or 12 conversations of 8 requests ([sessions](docs/usage.md#sessions)) |
| **Work per request** | about 15 LLM calls and 3,000 output tokens. The median prompt has 5,500 tokens |

| Type | `--type` | Level 1 | Level 2 | Level 3 | Total | Example |
|---|---|---|---|---|---|---|
| Answer a question | `question` | 13 | 3 | – | 16 | Which device on the second floor used the most energy this month? |
| Control devices | `control` | 3 | 8 | – | 11 | Dim every light on the second floor that is brighter than 60% to 60%. |
| Change schedules and scenes | `automation` | 3 | 3 | 6 | 12 | Turn off each outdoor light at 23:30 every day, unless a schedule does so already. |
| Tell the right people | `notice` | – | 7 | 3 | 10 | Warn every resident with an open window that it will rain soon. |
| Do what people texted | `wishes` | – | 9 | 3 | 12 | Set each room to the temperature its resident asked for. |
| Follow a handbook or note | `procedure` | – | 3 | 27 | 30 | Do what the handbook says about water leaks in every wet room. |
| Use facts the user mentioned | `memory` | – | 9 | – | 9 | Change the lights on the first floor to my evening setting. |
| **Total** | | **19** | **42** | **39** | **100** | |

The level is the number of different functions a correct solution needs: up to 4, 5 to 7, 8 or more. In our runs Qwen4-35B-A3B got 100%, 96% and 90% of them right.

## Quick start

You need Linux, Python 3.11 and [uv](https://docs.astral.sh/uv/) (or pip). A GPU is only needed for the model server.

```bash
git clone https://github.com/Whisoo0817/joi-agent-bench && cd joi-agent-bench
uv venv --python 3.11 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m bench.catalog                # writes the function documentation the agent reads
```

Check the installation without a model. A scripted agent solves the tasks and must get all of them right:

```bash
.venv/bin/python checks/iot.py                   # reference solutions pass, broken ones fail (about 1 minute)
.venv/bin/python checks/mock_live.py gold iot    # the whole pipeline against a scripted server, 100/100
```

Then point it at your server. It needs the OpenAI chat API with streaming, usage, tool calls and the `enable_thinking` template option, and a context of at least 65,536 tokens. For example with vLLM and a Qwen model:

```bash
vllm serve MODEL --max-num-seqs 4 --max-model-len 65536 --enable-prefix-caching --enable-prompt-tokens-details \
  --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3
```

```bash
.venv/bin/python -m bench.qps --url http://127.0.0.1:8000/v1 --model MODEL \
  --server "baseline, batch 4" --users 4 --short --out runs/first
```

`--short` takes one task of every kind (36 of 100). `--server` is a free text that names your setup in the results. If the server needs a key, put it into the variable `OPENAI_API_KEY`.

## Setting the load

Every user sends a request, waits until it is completely done and sends the next one. To compare two setups, use as many users as the batch size: the server is full and nobody waits for a slot. Use more users to see what waiting does.

| Load | Option |
|---|---|
| Users at the same time | `--users 1 2 4 8` (one run each) |
| Batch size | a setting of your server, e.g. `--max-num-seqs` in vLLM |
| Speech recognition and output on the same GPU | `--speech` (or `--speech 1.5` for models of 1.5 billion weights, default 1.0) |
| Another program on the GPU | `--background 30` adds work that takes 30% of the time on a free GPU, `--background-memory` holds MiB of memory |
| Which tasks | `--type`, `--level`, `--short`, `--task`, `--limit`, see below |

`--speech` and `--background` need `--gpu` (index or UUID of the server's GPU) and Docker with the NVIDIA runtime. They run in an image with PyTorch, which you can choose with the variable `BENCH_IMAGE`.

**Run only some types or levels** with the names from the table above. They can be combined. `score.json` in the folder of each run has the accuracy of every type and level:

```bash
.venv/bin/python -m bench.qps ... --type control                       # 11 tasks
.venv/bin/python -m bench.qps ... --type procedure wishes --level 3    # 30 tasks
```

**Speech is load only.** STT and TTS are BF16 transformers with random weights that do a fixed amount of work: STT in proportion to the length of the request, TTS always for 10 seconds of speech. The agent gets the exact text of the request, so speech can never change the accuracy. [Details](docs/usage.md#speech)

## Reading the results

`bench.qps` writes `qps.json` (every run) and `summary.json` (mean and 95% interval over repeats).

| Field | Meaning |
|---|---|
| `requests_per_s` | QPS. Whole user requests per second, including queueing, prefill, decoding, tool calls and speech |
| `calls_per_s`, `output_tokens_per_s` | LLM calls and generated tokens per second |
| `passed` / `requests` | accuracy, over all requests of the run |
| `passed_per_s` | correct requests per second |
| `request_s`, `ttft`, `tpot_ms` | latency of a request, and of its LLM calls (p50, p95). TTFT includes waiting for a slot |
| `cached_share` | share of the prompt tokens found in the prefix cache, if the server reports it |
| `time_share` | where the time of a request goes: `stt`, `queue_prefill`, `decode`, `tools`, `tts` |
| `errors` | failed calls. Such a run is not valid, and `bench.summary` and `bench.compare` refuse it |

The end of a run, when some users have nothing left to do, does not count for rates and latencies. Always read `requests_per_s` together with `output_tokens_per_s`: the agent does not take the same path twice, and a run with longer answers completes fewer requests.

## Comparing two setups

Even at temperature 0, two runs differ: numeric noise flips a token now and then, and the agent takes another path. So repeat, then compare.

```bash
.venv/bin/python -m bench.qps ... --server "baseline"  --users 4 --repeat 5 --before "./start.sh base" --out runs/base
.venv/bin/python -m bench.qps ... --server "optimized" --users 4 --repeat 5 --before "./start.sh new"  --out runs/new

.venv/bin/python -m bench.summary runs/base runs/new                                  # speed
.venv/bin/python -m bench.compare --base runs/base/u4-r* --new runs/new/u4-r*         # accuracy
```

- `--before` runs a command before every run. Use it to restart the server or empty its prefix cache. Otherwise later runs, also those with another number of users, find the prompts of earlier ones in the cache. The run starts as soon as the server answers.
- `bench.compare` says `kept` (at least 95% of the baseline accuracy), `dropped` or `undecided` (needs more runs), and lists the tasks that got worse (`lost`) and better (`gained`).
- Use all 100 tasks for accuracy. `--short` is for speed and quick checks. The smallest accuracy difference that stands out from chance, estimated from ten runs of `--short`:

| Runs of each setup | `--short` (36) | all (100) | all and sessions (196) |
|---|---|---|---|
| 1 | 11 points | 6.5 | 5 |
| 3 | 6 points | 4 | 3 |
| 5 | 5 points | 3 | 2 |

## Tasks and grading

The 100 tasks are 36 kinds, most with three variants that differ in people, rooms, dates and numbers. The examples above are shortened. All requests with their correct results: [iot/TASKS.md](iot/TASKS.md). In a `memory` task the facts stand at the start of the same prompt. Only in sessions were they said several requests earlier.

**Grading** follows [AppWorld](https://github.com/StonyBrookNLP/appworld): the building must end up with every required change and no other change, and a question needs the exact answer. How the agent gets there does not matter. There is no partial credit, and what the agent tells the user at the end is not graded. Of 1,835 deliberately broken solutions, none passes.

## Reference results

Qwen4-35B-A3B on one RTX 5090 with Ninfer, `--short --speech`, three runs each on a fresh server, mean ± 95% interval, no server errors:

| Users | Batch size | Background | Requests/s | Output tokens/s | Request p50 (s) | TTFT p95 (s) | TPOT p50 (ms) | Accuracy |
|---|---|---|---|---|---|---|---|---|
| 1 | 4 | 0% | 0.16 ± 0.02 | 475 ± 33 | 5.8 ± 0.6 | 0.06 ± 0.01 | 1.5 ± 0.0 | 88 ± 4% |
| 4 | 4 | 0% | 0.31 ± 0.05 | 949 ± 87 | 12.0 ± 2.1 | 0.13 ± 0.02 | 3.1 ± 0.2 | 94 ± 7% |
| 8 | 4 | 0% | 0.34 ± 0.06 | 995 ± 81 | 23.2 ± 4.8 | 1.29 ± 0.26 | 3.5 ± 0.2 | 93 ± 4% |
| 8 | 8 | 0% | 0.41 ± 0.02 | 1258 ± 122 | 18.8 ± 2.8 | 0.23 ± 0.04 | 5.0 ± 0.3 | 94 ± 0% |
| 4 | 4 | 60% | 0.12 ± 0.03 | 439 ± 81 | 30.2 ± 4.0 | 0.28 ± 0.04 | 8.2 ± 0.4 | 94 ± 8% |

More users than the batch size mostly add waiting. A larger batch gives more throughput and slower tokens. The lower accuracy with one user is within chance (p = 0.15). The records of all runs are in [docs/data](docs/data).

More numbers, the exact server settings and an experiment with reduced attention: [docs/results.md](docs/results.md).

## Limits

- The numbers above come from one model on one server (Ninfer). vLLM was only tried with six tasks and Qwen3.5-4B: no errors and every tool call was parsed, but this small model solved none of the six.
- That model already gets 88–94% right, so there is little room to show an improvement. The benchmark is meant to show a loss.
- Loading and grading a task takes about 0.1 s between two requests of a user (0.3–1.9% of the time). It is not part of the request latency, but it is part of the time behind `requests_per_s`.
- Functions of the building answer at once. Real devices are slower, which leaves longer pauses between the LLM calls.
- The tasks and answers are public. That is fine for comparing servers with the same model, but not for ranking models.
- All requests can be done and say everything that is needed. Nothing has to be refused or asked back, and no device fails.
- The speech load has the size and memory traffic of a real model, not its exact kernels.

## Files

| Path | Content |
|---|---|
| `iot/` | the building, its functions, the tasks, their solutions and the grading |
| `engine/` | [JOI Agent](https://github.com/Whisoo0817/JOI_Agent), the agent under test: one `js` tool in a sandbox |
| `bench/` | running, load, measuring, comparing, drawing |
| `checks/` | self-checks that need no model |
| `docs/` | [usage](docs/usage.md), [results](docs/results.md) |

MIT License, see [LICENSE](LICENSE).
