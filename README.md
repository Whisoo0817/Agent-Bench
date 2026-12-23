# Agent Bench

[한국어](#한국어)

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
git clone https://github.com/Whisoo0817/Agent-Bench && cd Agent-Bench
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
| `engine/` | the agent under test: one `js` tool in a sandbox ([source](engine/README.md)) |
| `bench/` | running, load, measuring, comparing, drawing |
| `checks/` | self-checks that need no model |
| `docs/` | [usage](docs/usage.md), [results](docs/results.md) |

MIT License, see [LICENSE](LICENSE).

---

# 한국어

LLM agent serving을 위한 벤치마크입니다. 한 번 실행하면 serving 설정에 대한 두 가지 질문에 답합니다.

- **얼마나 빠른가?** 사용자 N명이 쉬지 않고 요청할 때 초당 처리하는 요청 수(QPS)를 잽니다.
- **Agent가 여전히 정확한가?** 모든 요청을 실행 후의 최종 상태로 채점합니다. 그래서 최적화(sparse attention, KV cache quantization 등) 때문에 정확도가 떨어지면 알 수 있습니다.

Workload는 가상의 스마트 빌딩을 관리하는 agent입니다. Agent는 짧은 JavaScript 프로그램으로 함수를 호출하고, 결과를 보고, 일이 끝날 때까지 반복합니다. 실제 기기나 LLM judge는 쓰지 않습니다.

![사용자별 요청이 처리되는 과정](docs/timeline.svg)

*세 번의 실행에서 20~60초 구간이며, 한 줄이 사용자 한 명입니다. 요청 하나는 음성 인식(STT), 여러 번의 짧은 LLM call(prefill과 decode), 음성 출력(TTS) 순서로 처리됩니다. 세로선은 요청이 끝난 시점이고, 바로 다음 요청이 이어집니다. 회색은 모델을 쓰지 않는 시간입니다. Tool call이거나, (b)에서는 대부분 대기 시간입니다. 서버가 한 번에 call을 4개까지만 처리하기 때문입니다. RTX 5090 한 장에서 Qwen4-35B-A3B로 측정했습니다.*

## 워크로드

| | |
|---|---|
| **도메인** | 스마트홈과 스마트오피스가 있는 건물: 입주자, 직원, 방문객, 방, 기기 |
| **서비스** | 24개, 함수 79개: 조명, 블라인드, 냉난방, 환기, 센서, 도어록, 에너지, 수도, 예약 실행, 장면, 공간 예약, 방문, 주차, 유지보수, 메시지, 안내서 등 |
| **요청** | 단독 요청 100개, 또는 요청 8개짜리 대화 12개([session](docs/usage.md#sessions)) |
| **요청당 작업량** | LLM call 약 15번, output token 약 3,000개. Prompt 길이의 중앙값은 5,500 token |

| 유형 | `--type` | Level 1 | Level 2 | Level 3 | 합계 | 예시 |
|---|---|---|---|---|---|---|
| 질문에 답하기 | `question` | 13 | 3 | – | 16 | 이번 달에 2층에서 에너지를 가장 많이 쓴 기기가 뭐야? |
| 기기 제어 | `control` | 3 | 8 | – | 11 | 2층에서 밝기가 60%보다 높은 조명을 모두 60%로 낮춰 줘. |
| 예약 실행과 장면 바꾸기 | `automation` | 3 | 3 | 6 | 12 | 야외 조명이 매일 23시 30분에 꺼지게 해 줘. 이미 꺼지는 예약이 있는 조명은 빼고. |
| 해당하는 사람에게 알리기 | `notice` | – | 7 | 3 | 10 | 창문이 열려 있는 입주자 모두에게 곧 비가 온다고 알려 줘. |
| 문자로 온 부탁 들어주기 | `wishes` | – | 9 | 3 | 12 | 입주자가 문자로 부탁한 온도로 각 방을 맞춰 줘. |
| 안내서나 메모대로 처리하기 | `procedure` | – | 3 | 27 | 30 | 물이 새는 방마다 누수 안내서에 적힌 대로 처리해 줘. |
| 사용자가 말한 사실 활용하기 | `memory` | – | 9 | – | 9 | 1층 조명을 내 저녁 설정으로 바꿔 줘. |
| **합계** | | **19** | **42** | **39** | **100** | |

Level은 정답에 필요한 서로 다른 함수의 수입니다(4개 이하, 5~7개, 8개 이상). 우리 실행에서 Qwen4-35B-A3B의 정답률은 순서대로 100%, 96%, 90%였습니다. 예시는 이해를 돕기 위해 번역한 것이며, agent가 실제로 받는 요청은 영어입니다.

## 빠른 시작

Linux, Python 3.11, [uv](https://docs.astral.sh/uv/)(또는 pip)가 필요합니다. GPU는 모델 서버에만 필요합니다.

```bash
git clone https://github.com/Whisoo0817/Agent-Bench && cd Agent-Bench
uv venv --python 3.11 .venv && uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python -m bench.catalog                # agent가 읽을 함수 문서를 만듭니다
```

먼저 모델 없이 설치를 확인합니다. 정해진 대로 움직이는 agent가 문제를 풀며, 모두 맞아야 합니다.

```bash
.venv/bin/python checks/iot.py                   # 정답 풀이는 통과하고 틀린 풀이는 실패해야 합니다 (약 1분)
.venv/bin/python checks/mock_live.py gold iot    # 가짜 서버로 전체 과정을 확인합니다, 100/100
```

그다음 서버에 연결합니다. 서버는 OpenAI chat API의 streaming, usage, tool call과 `enable_thinking` template 옵션을 지원해야 하고, context는 65,536 token 이상이어야 합니다. vLLM과 Qwen 모델을 쓰는 예시입니다.

```bash
vllm serve MODEL --max-num-seqs 4 --max-model-len 65536 --enable-prefix-caching --enable-prompt-tokens-details \
  --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3
```

```bash
.venv/bin/python -m bench.qps --url http://127.0.0.1:8000/v1 --model MODEL \
  --server "baseline, batch 4" --users 4 --short --out runs/first
```

`--short`는 문제 종류마다 하나씩만 돌립니다(100개 중 36개). `--server`에는 결과에 표시할 설정 이름을 자유롭게 적습니다. 서버에 key가 필요하면 환경 변수 `OPENAI_API_KEY`에 넣습니다.

## 부하 설정

각 사용자는 요청을 보내고, 완전히 끝나면 바로 다음 요청을 보냅니다. 두 설정을 비교할 때는 사용자 수를 batch size와 같게 하세요. 서버가 꽉 차면서도 자리를 기다리는 요청이 없습니다. 대기의 영향을 보려면 사용자를 더 늘립니다.

| 부하 | 옵션 |
|---|---|
| 동시 사용자 수 | `--users 1 2 4 8` (각각 한 번씩 실행) |
| Batch size | 서버의 설정입니다. 예: vLLM의 `--max-num-seqs` |
| 같은 GPU에서 도는 STT와 TTS | `--speech` (`--speech 1.5`는 weight 15억 개짜리 모델, 기본값 1.0) |
| GPU를 함께 쓰는 다른 프로그램 | `--background 30`은 빈 GPU에서 30%의 시간이 걸리는 연산을 더합니다. `--background-memory`는 MiB 단위로 메모리를 차지합니다 |
| 실행할 문제 | `--type`, `--level`, `--short`, `--task`, `--limit` (아래 참고) |

`--speech`와 `--background`에는 `--gpu`(서버가 쓰는 GPU의 번호나 UUID)와 NVIDIA runtime이 있는 Docker가 필요합니다. PyTorch가 있는 image에서 실행되며, 환경 변수 `BENCH_IMAGE`로 image를 고를 수 있습니다.

**일부 유형이나 level만 실행하기:** 위 표의 이름을 쓰면 되고, 함께 쓸 수도 있습니다. 유형별, level별 정확도는 각 실행 폴더의 `score.json`에 나옵니다.

```bash
.venv/bin/python -m bench.qps ... --type control                       # 11문제
.venv/bin/python -m bench.qps ... --type procedure wishes --level 3    # 30문제
```

**음성은 부하만 줍니다.** STT와 TTS는 weight가 무작위인 BF16 transformer이고, 정해진 양의 연산만 합니다. STT의 연산량은 요청 길이에 비례하고, TTS는 항상 10초 분량입니다. Agent는 언제나 원래 요청문을 그대로 받으므로 음성은 정확도에 영향을 주지 않습니다. [자세히](docs/usage.md#speech)

## 결과 읽기

`bench.qps`는 `qps.json`(모든 실행)과 `summary.json`(반복 실행의 평균과 95% 신뢰구간)을 만듭니다.

| 필드 | 의미 |
|---|---|
| `requests_per_s` | QPS. 초당 끝까지 처리한 사용자 요청 수이며 대기, prefill, decoding, tool call, 음성을 모두 포함합니다 |
| `calls_per_s`, `output_tokens_per_s` | 초당 LLM call 수와 생성한 token 수 |
| `passed` / `requests` | 정확도. 실행한 모든 요청을 기준으로 합니다 |
| `passed_per_s` | 초당 정답 요청 수 |
| `request_s`, `ttft`, `tpot_ms` | 요청의 latency와 LLM call의 latency (p50, p95). TTFT에는 자리를 기다린 시간도 들어갑니다 |
| `cached_share` | Prompt token 중 prefix cache에서 찾은 비율. 서버가 알려 줄 때만 나옵니다 |
| `time_share` | 요청 시간의 구성: `stt`, `queue_prefill`, `decode`, `tools`, `tts` |
| `errors` | 실패한 call 수. 오류가 있는 실행은 무효이며 `bench.summary`와 `bench.compare`가 받지 않습니다 |

실행 끝부분에서 일부 사용자의 요청이 다 떨어진 뒤의 구간은 처리량과 latency 계산에서 뺍니다. `requests_per_s`는 항상 `output_tokens_per_s`와 함께 보세요. Agent는 매번 같은 경로로 움직이지 않아서, 답이 길어진 실행은 끝낸 요청 수가 줄어듭니다.

## 두 설정 비교하기

Temperature가 0이어도 실행마다 결과가 조금씩 다릅니다. 미세한 수치 오차로 가끔 token이 바뀌고, 그러면 agent가 다른 경로로 가기 때문입니다. 그래서 여러 번 반복한 뒤 비교합니다.

```bash
.venv/bin/python -m bench.qps ... --server "baseline"  --users 4 --repeat 5 --before "./start.sh base" --out runs/base
.venv/bin/python -m bench.qps ... --server "optimized" --users 4 --repeat 5 --before "./start.sh new"  --out runs/new

.venv/bin/python -m bench.summary runs/base runs/new                                  # 속도
.venv/bin/python -m bench.compare --base runs/base/u4-r* --new runs/new/u4-r*         # 정확도
```

- `--before`는 실행할 때마다 먼저 돌릴 명령입니다. 서버를 재시작하거나 prefix cache를 비우는 데 씁니다. 그러지 않으면 사용자 수가 다른 실행까지 포함해, 나중 실행이 앞 실행의 prompt를 cache에서 찾게 됩니다. 측정은 서버가 응답하면 바로 시작합니다.
- `bench.compare`는 `kept`(baseline 정확도의 95% 이상), `dropped`, `undecided`(반복이 더 필요함) 중 하나로 판정하고, 나빠진 문제(`lost`)와 좋아진 문제(`gained`)를 보여 줍니다.
- 정확도는 100문제 전체로 비교하세요. `--short`는 속도 측정과 빠른 확인용입니다. 우연과 구분할 수 있는 가장 작은 정확도 차이는 아래와 같습니다(`--short`를 10번 실행한 결과로 추정).

| 설정당 실행 횟수 | `--short` (36) | 전체 (100) | 전체 + session (196) |
|---|---|---|---|
| 1 | 11%p | 6.5 | 5 |
| 3 | 6%p | 4 | 3 |
| 5 | 5%p | 3 | 2 |

## 문제와 채점

100문제는 36종이며, 대부분 사람, 방, 날짜, 숫자를 바꾼 변형이 3개씩 있습니다. 위 표의 예시는 줄여 쓴 것입니다. 모든 요청과 정답은 [iot/TASKS.md](iot/TASKS.md)에 있습니다. `memory` 문제는 필요한 사실이 같은 prompt의 앞부분에 있습니다. 몇 요청 전에 말한 사실을 기억해야 하는 것은 session에서뿐입니다.

**채점**은 [AppWorld](https://github.com/StonyBrookNLP/appworld) 방식을 따릅니다. 필요한 변경이 건물에 모두 반영되고 다른 것은 하나도 바뀌지 않아야 하며, 질문은 답이 정확히 맞아야 합니다. 어떤 방법으로 했는지는 보지 않습니다. 부분 점수는 없고, 마지막에 사용자에게 하는 말은 채점하지 않습니다. 일부러 틀리게 만든 풀이 1,835개 중 통과한 것은 없습니다.

## 기준 결과

RTX 5090 한 장, Ninfer, Qwen4-35B-A3B, `--short --speech`로 측정했습니다. 매번 서버를 새로 켜서 3번씩 실행한 평균 ± 95% 신뢰구간이며, 서버 오류는 없었습니다.

| 사용자 | Batch size | Background | Requests/s | Output tokens/s | Request p50 (s) | TTFT p95 (s) | TPOT p50 (ms) | 정확도 |
|---|---|---|---|---|---|---|---|---|
| 1 | 4 | 0% | 0.16 ± 0.02 | 475 ± 33 | 5.8 ± 0.6 | 0.06 ± 0.01 | 1.5 ± 0.0 | 88 ± 4% |
| 4 | 4 | 0% | 0.31 ± 0.05 | 949 ± 87 | 12.0 ± 2.1 | 0.13 ± 0.02 | 3.1 ± 0.2 | 94 ± 7% |
| 8 | 4 | 0% | 0.34 ± 0.06 | 995 ± 81 | 23.2 ± 4.8 | 1.29 ± 0.26 | 3.5 ± 0.2 | 93 ± 4% |
| 8 | 8 | 0% | 0.41 ± 0.02 | 1258 ± 122 | 18.8 ± 2.8 | 0.23 ± 0.04 | 5.0 ± 0.3 | 94 ± 0% |
| 4 | 4 | 60% | 0.12 ± 0.03 | 439 ± 81 | 30.2 ± 4.0 | 0.28 ± 0.04 | 8.2 ± 0.4 | 94 ± 8% |

사용자가 batch size보다 많으면 주로 대기 시간만 늘어납니다. Batch size를 키우면 처리량은 늘고 token 하나하나는 느려집니다. 사용자가 1명일 때 정확도가 낮은 것은 우연으로 볼 수 있는 범위입니다(p = 0.15). 모든 실행 기록은 [docs/data](docs/data)에 있습니다.

더 많은 수치, 정확한 서버 설정, attention을 줄인 실험은 [docs/results.md](docs/results.md)에 있습니다.

## 한계

- 위 수치는 한 서버(Ninfer)에서 한 모델로 잰 것입니다. vLLM은 Qwen3.5-4B로 6문제만 돌려 봤습니다. 오류는 없었고 tool call도 모두 정상으로 읽혔지만, 이 작은 모델은 한 문제도 풀지 못했습니다.
- 기준 모델의 정확도가 이미 88~94%라 정확도 향상을 보여 줄 여지는 작습니다. 이 벤치마크는 정확도 하락을 찾기 위한 것입니다.
- 사용자의 두 요청 사이에 문제를 불러오고 채점하는 시간이 약 0.1초 있습니다(전체의 0.3~1.9%). 요청 latency에는 들어가지 않지만 `requests_per_s`를 계산하는 시간에는 들어갑니다.
- 건물의 함수는 바로 응답합니다. 실제 기기는 더 느려서 LLM call 사이의 간격이 더 깁니다.
- 문제와 정답이 공개되어 있습니다. 같은 모델로 서버를 비교하는 데는 문제없지만, 모델 순위를 매기는 데는 맞지 않습니다.
- 모든 요청은 실행할 수 있고 필요한 정보가 다 들어 있습니다. 거절하거나 되물어야 하는 요청은 없고, 고장 나는 기기도 없습니다.
- 음성 부하는 실제 모델과 크기, 메모리 사용 방식이 같지만 kernel까지 똑같지는 않습니다.

## 폴더 구성

| 경로 | 내용 |
|---|---|
| `iot/` | 건물, 함수, 문제, 정답 풀이, 채점 |
| `engine/` | 평가에 쓰는 agent: sandbox 안의 `js` tool 하나 ([출처](engine/README.md)) |
| `bench/` | 실행, 부하, 측정, 비교, 그림 |
| `checks/` | 모델 없이 하는 자체 점검 |
| `docs/` | [사용법](docs/usage.md), [결과](docs/results.md) (영어) |

MIT License입니다. [LICENSE](LICENSE)를 참고하세요.
