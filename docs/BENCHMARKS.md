# Application submission and generation

Run `dev redis`, stop optional monitoring, then run `dev app-bench` with the integration prerequisites in [LOCAL.md](LOCAL.md). [Raw per-request results](application-bench.json) cover the application behind 8080. They use FastAPI create_app and HTTPX ASGITransport on Windows with no network listener, lifespan or browser. Authentication injects a synthetic session before the normal database user lookup. CSRF, rate limits, templates, transaction boundaries, advisory locks, generation service, cache reads and writes are active. Disposable PostgreSQL and loopback Redis are real. Gatekeeper, embeddings and a 50 ms pipeline are synthetic. No external services participate.

After a two-user warmup, each scenario ran three times, reversing order in the second pass. Each batch uses fresh users, a new SQLAlchemy pool without overflow and fresh topic keys. Warm runs seed SQL content with cold Redis hints. Outage means connection refusal on loopback port 1. Redis off skips the shared operations. A slot admits one background job per process.

|Case|Clients|Redis|Pool / slots|Submit p95 ms|Batch ms|Acquire ms|Slot wait ms|
|---|---:|---|---|---:|---:|---:|---:|
|Same topic, one user|5|On|5 / 4|313.4|443.7|194.7|0.0|
|Same topic, one user|5|Off|5 / 4|299.1|426.5|206.1|0.0|
|Different topics, one user|3|On|5 / 4|262.8|427.1|111.2|0.0|
|Rate-limit probe|7|On|5 / 4|302.5|520.9|196.4|0.0|
|Independent, cold|8|On|5 / 4|426.1|957.5|188.7|330.0|
|Independent, warm|8|On|5 / 4|455.8|808.9|201.1|246.7|
|Independent, cold|8|Off|5 / 4|293.7|939.1|189.1|318.5|
|Independent, cold|8|Outage|5 / 4|621.0|1702.3|325.4|592.9|
|Independent, warm|8|Outage|5 / 4|612.0|1615.0|308.9|558.7|
|Pool constrained|8|On|1 / 4|413.9|961.2|46.4|278.1|
|Workers constrained|8|On|5 / 1|312.2|2089.3|206.5|1477.2|

Each column shows the median of three batch statistics. Submit timing ends when the final HTTP body is sent. At these small sample sizes nearest-rank p95 equals the maximum successful request. Batch timing includes background completion. Acquire is maximum initial database acquisition including connection setup. Slot wait is maximum semaphore wait. The separate job count comes from committed rows. The harness counts responses missing a job ID as failures even when HTTP status is 200. Status 0 indicates no usable response. Warm-case deletion checks run after timing.

Across 228 measured requests, 222 succeeded and six returned the expected HTTP 429. No request timed out. All 186 distinct jobs reached ready. Warm jobs avoided 48 pipeline calls. Redis added overhead in these small runs. The clearest bottleneck was serializing the workers. Neither these results nor the older same-key experiment predict live provider latency.

## Reading the measurements

Run `python verify_results.py` from the repository root to recalculate submission percentiles from successful samples, compare status and job totals, check the fixture runs, recompute archived retrieval metrics and reconcile replay counts. The script reads local files only. Rerun timing commands in a disposable checkout because they replace reports.

**Environment** · The local validation host has an AMD Ryzen 7 7445HS, 6 cores and 12 logical processors, about 15.2 GiB visible memory, Windows 11, CPython 3.11.9 and uv 0.12.3. Docker Desktop reported 12 virtual CPUs and about 7.4 GiB for its Linux VM. This describes the machine at audit time. The older samples do not independently establish CPU frequency, free memory, VM allocation, thermal state or competing activity. The HTTP harness requires monitoring off. No live inference or internet round trip was timed.

**Workload definitions** · Concurrency is the number submitted together. Request count sums all batches. Fixture requests/s is client submission throughput during a batch. Fixture completion_ms includes status polling. ASGI batch_ms ends after background tasks return for the group. A returned job ID can refer to existing work. Neither an individual HTTP response nor an individual task returning establishes that the reader has received a completed digest. The harness checks committed job states separately.

**Separate worker drill** · [Recorded samples](release-drill.json) and [driver](../release_drill.py) show 60 batches of four concurrent calls directly to jobs.submit. Each group used a fresh common key. Two worker processes completed 60 jobs. The 240 submissions took 33.14 seconds including intentional half-second pauses and drain, about 7.24 submissions/s. This is paced throughput. The drill does not measure saturation or HTTP percentiles. Queue depth peaked at two at sample times. Recovery probes ran separately.

**Pool comparison** · The early 723.07 ms and paired 575.24 ms figures came from different runs. Machine state was insufficiently recorded to attribute the difference. The later [four-arm replay](pool-replay.json) alternated 12, 4, 4 and 12 slots while retaining four connections. Across six 50-client batches per setting, median batch p95 fell from 736.66 to 187.62 ms (74.5%). This result applies only to the fixture same-key HTTP submission workload.

## Historical fixture measurements


See the [engineering audit](ENGINEERING-AUDIT.md) for updated desktop integration, measurements and limitations.

Run dev up, then dev bench, dev eval and optionally dev models. Results overwrite the corresponding JSON reports. Do not run simultaneous benchmarks. Data is synthetic. The measurements used Windows, Ryzen 7 7445HS, 12 logical processors and CPython 3.11.9. The historical benchmark implementation is at 5626e18. These are local observations with no production extrapolation.

## Submission

[Raw samples](bench.json) include one warm-up request followed by three runs per batch size. Each batch uses a fresh UUID and one identical payload. Latencies measure submission through the returned job ID. The client separately polls completion. Every measured batch produced one job and one worker attempt, with zero HTTP errors across 183 measured requests.

| Concurrent clients | Median of run p50, ms | Median of run p95, ms | Median requests/s |
|---:|---:|---:|---:|
| 1 | 27.82 | 27.82 | 35.45 |
| 10 | 144.48 | 146.13 | 66.25 |
| 50 | 530.04 | 723.07 | 66.22 |

The original 50-client run exhausted the 12-connection pool. A five-second bounded semaphore now waits for capacity. There is no comparable successful pre-fix timing. Windows process lifetime peak working sets were 66.4 MiB for the fixture API and 29.7 MiB for the client. These exclude the database and worker and include startup. Median elapsed times through observed completion were 434, 401 and 765 ms respectively, including polling delay. The benchmark does not time model generation.

## Retrieval

[Local CPU model results](models.json) and [lightweight comparison](eval.json) use ten authored sources, 40 answerable queries and ten unsupported cases. Labels are provisional. Each query has at most one target. The stricter lexical rule was developed using these examples, so its scores are descriptive. The CPU run used four Torch threads, cached BGE small English v1.5 embeddings and BGE reranker base. Median times exclude loading. Each method runs once per query.

| Method | Recall@3 | MRR | Unsupported hits out of 10 | Median ms |
|---|---:|---:|---:|---:|
| Lexical | 1.00 | 1.00 | 4 | 0.035 |
| Majority term coverage | 0.95 | 0.95 | 0 | 0.039 |
| BGE cosine | 1.00 | 0.9875 | 6 | 17.94 |
| Reciprocal rank fusion | 1.00 | 1.00 | 6 | 24.88 |
| Cross-encoder with logit cutoff 0 | 0.60 | 0.60 | 0 | 142.65 |

The fixture uses majority term coverage. The cross-encoder cutoff discarded too many relevant examples. The cache sweep separates five development topics and five held-out topics, with ten pairs per topic. At cosine 0.82 the held-out set had 25 wrong reuses and zero misses. At 0.90 it still had 24 wrong reuses. These generated pairs are deliberately similar and share templates. This does not estimate general traffic.

## Query plans

Run dev integration for a new rc-plans.json in a disposable checkout. Historical [EXPLAIN output](plans.json) uses a disposable cluster, PostgreSQL random seed 0.42 and 1,000 synthetic 384-dimensional vectors. The planner initially preferred a sequential scan. The diagnostic run disables sequential scans locally for the HNSW query only. Compare the top ten against a scan with index scans disabled. This is a single probe and includes no general speedup claim. The worker claim plan uses a tiny test queue. No duplicate vector index was created.

## Independent fixture review

Copy [review.csv](review.csv) to a separate file. For each query, judge the ten sources in briefing/sources.py and enter space-separated relevant IDs or none. Judge each excerpt separately against its cited source with yes or no in supported, or na for abstentions. Use the development Python interpreter to run `python review.py --score completed.csv`. The scorer checks the packet against current fixture output and rejects incomplete sheets. One excerpt counts as one claim. Provisional answers are omitted from the sheet. This exercise evaluates the fixture reader only. Human review remains pending.

## Paired pool experiment

[Before](before.json) and [after](after.json) were collected with the same harness and one warm-up, three runs at each concurrency. The embedded commit is the base checkout. The after run includes the uncommitted four-slot change subsequently committed with the harness as 9f3e100. Both runs predate Redis and monitoring. Use the fixture Python environment, APP_ENV=offline and POSTGRES_HOST=127.0.0.1. Start the matching checkout with dev up, then run python profile_local.py comparison. Wait a minute between batches. UUID keys are fresh each run.

|50 clients, medians|p50 ms|p95 ms|p99 ms|requests/s|API CPU seconds, full run|API peak working set bytes|
|---|---:|---:|---:|---:|---:|---:|
|4 retained, 12 slots|397.74|575.24|595.87|80.94|1.219|62959616|
|4 retained, 4 slots|128.50|164.47|175.16|241.68|0.563|69312512|

No measured HTTP errors. These historical runs aborted on failed requests. The current harness records failures. At 50 samples nearest-rank p99 is the maximum. The direct 50-thread profile includes semaphore and pool wait. Median acquisition fell from 380.82 to 125.97 ms while advisory lock time rose from 5.69 to 7.50 ms. Lookup fell from 1.80 to 1.18 ms. No logging or serialization change was needed. API routes use synchronous handlers in FastAPI's thread pool. Event-loop lag, logging and serialization costs were not isolated. The workload does not measure provider performance or guarantee a gain under independent topics.
