# Results

Measured in December 2026 on one RTX 5090 (32 GB). They show what the benchmark measures. They are not a comparison of models or servers.

## Settings

- Model: Qwen4-35B-A3B in Ninfer's format (`qwen4_35b_a3b_lpf32.ninfer`). This model already has sparse attention in 10 of its 40 layers.
- Server: Ninfer, 131,072 tokens of context, KV cache in FP8 with 4 GiB on the GPU and 2 GiB in host memory, speculative decoding (dflash2, adaptive), batch size as listed. Version 8c115d92d with local changes, options `--max-context 131072 --max-concurrency BATCH --kv-dtype fp8 --linear-state-dtype fp32 --ple-placement auto --context-capacity 4GiB --host-cache-capacity 2GiB --memory-headroom 1GiB --spec dflash2 --draft-tokens 7 --spec-length-policy adaptive --proposal-head full --preserve-thinking --pending-timeout 600s`.
- Benchmark: `--short` (36 tasks), `--speech` (1.0 billion weights each), `--steps 80 --turn-marker user`, temperature 0, thinking on.
- Every run on a freshly started server. The machine is shared, so other jobs may have used the CPU.

## Throughput

Three runs of each setting, mean ± 95% interval (Student's t). The interval covers the difference between runs, not the choice of tasks. The wording of seven task kinds was made clearer after these runs.

| Users | Batch size | Background | Requests/s | Output tokens/s | Request p50 (s) | TTFT p95 (s) | TPOT p50 (ms) | Accuracy |
|---|---|---|---|---|---|---|---|---|
| 1 | 4 | 0% | 0.16 ± 0.02 | 475 ± 33 | 5.8 ± 0.6 | 0.06 ± 0.01 | 1.5 ± 0.0 | 88 ± 4% |
| 4 | 4 | 0% | 0.31 ± 0.05 | 949 ± 87 | 12.0 ± 2.1 | 0.13 ± 0.02 | 3.1 ± 0.2 | 94 ± 7% |
| 8 | 4 | 0% | 0.34 ± 0.06 | 995 ± 81 | 23.2 ± 4.8 | 1.29 ± 0.26 | 3.5 ± 0.2 | 93 ± 4% |
| 8 | 8 | 0% | 0.41 ± 0.02 | 1258 ± 122 | 18.8 ± 2.8 | 0.23 ± 0.04 | 5.0 ± 0.3 | 94 ± 0% |
| 4 | 4 | 60% | 0.12 ± 0.03 | 439 ± 81 | 30.2 ± 4.0 | 0.28 ± 0.04 | 8.2 ± 0.4 | 94 ± 8% |

Where the time of a request goes:

| Users | Batch size | Background | STT | Queue + prefill | Decode | Tools | TTS | Output tokens per request |
|---|---|---|---|---|---|---|---|---|
| 1 | 4 | 0% | 2% | 8% | 69% | 14% | 6% | 2,925 |
| 4 | 4 | 0% | 3% | 8% | 76% | 7% | 6% | 3,145 |
| 8 | 4 | 0% | 2% | 46% | 45% | 4% | 3% | 3,127 |
| 8 | 8 | 0% | 3% | 8% | 80% | 5% | 4% | 3,264 |
| 4 | 4 | 60% | 2% | 7% | 85% | 3% | 4% | 3,736 |

- One user: decoding is most of the time. Prefill is small, because over 90% of the prompt tokens come from the prefix cache.
- 8 users with batch size 4: almost half of the time is waiting in the queue. The client cannot separate waiting from prefill, the server log can (see the figure in the README).
- The agent does not write the same amount in every setting (last column), so requests/s and output tokens/s do not change by the same factor.
- 60% background load: the background program got 90% of its planned work done.

TPOT divides the time after the first chunk by all tokens but one. With speculative decoding a chunk holds about four tokens here, so it is a few percent too low for short outputs.

The size of the workload in these 15 runs:

| | Median | p95 | Largest |
|---|---|---|---|
| LLM calls per request | 14 | 26 | 43 |
| Prompt tokens per call | 5,554 | 15,332 | 28,554 |
| Prompt tokens per call that were not in the cache | 288 | 1,427 | 28,554 |
| Output tokens per call | 121 | 661 | 8,192 |

## Data

[data](data) has the records of all 15 runs without the texts: `qps.json`, and for every run the requests, the LLM calls and the options. The tables and the figure can be made again:

```bash
.venv/bin/python -m bench.summary docs/data
.venv/bin/python -m bench.compare --base docs/data/b4-u4-g0-r* --new docs/data/b4-u1-g0-r*
.venv/bin/python -m bench.timeline docs/data/b4-u8-g0-r2 "8 users, batch size 4" --log docs/data/b4-u8-g0-r2/server.jsonl
```

In the names, b is the batch size, u the users, g the background load and r the run.

## Does a loss of accuracy show?

Ninfer was changed so that the sparse attention layers look at fewer tokens. The 96 tasks that existed at that time and all 96 session requests, one run each, no server errors:

| Tokens seen by the sparse layers | Sessions | Single tasks | Together | p against the original |
|---|---|---|---|---|
| 2,048 (original) | 90/96 | 91/96 | 94% | |
| 512 | 91/96 | 88/96 | 93% | 0.81 |
| 128 | 74/96 | 79/96 | 80% | < 0.001 |

A strong reduction shows clearly. At 512 tokens there is no measurable loss: either the model does not get worse or the difference is too small for one run. Four tasks were added and the wording of two kinds was corrected after this experiment.

## How much do runs differ?

36 tasks were run ten times with different load and the same model, temperature 0. 24 tasks passed every time, 12 passed only sometimes, and the totals went from 31 to 36. With one user and the same first prompt, only 12 of 36 first replies were identical. We have not found out why (speculative decoding and the prefix cache are candidates).
