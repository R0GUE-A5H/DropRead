# Historical baseline audit

See the [release handover](FINAL-HANDOVER.md) for current results. This page describes the preceding baseline.

Reviewed the local changes based on f56a7b3. All measurements use synthetic data and local services. No authenticated account, outbound email, paid model or deployed service was exercised.

## Desktop application on port 8080

Both / and /local/ready returned HTTP 200 before and after stopping optional monitoring. Jaeger listed dropread-desktop and Prometheus returned dr_requests_total for that service. MetricsMiddleware and timed_stage use shared instrumentation in src/ai_newsletter/utils/telemetry.py. Only request export was confirmed through the live listener. Provider-stage telemetry and authenticated generation were checked through code and isolated components.

| Area | Implementation and evidence | Remaining risk |
|---|---|---|
|Duplicate submissions|digest_router serializes lookup and insert per owner. Concurrent requests in scheduler_check.py reused the running digest and queued one background task. Initial and retry work now use the same manual lock as recovery.|A hot owner can queue unrelated submissions.|
|Ownership|manual.py uses a dedicated advisory-lock session. generation_session locks the running row and probes that session before writing. A terminated PostgreSQL backend exposed a stale write in the regression before the fix. The old owner now loses its claim and a replacement can run.|A connection is occupied during generation. A pending manual job may wait for restart after loss. Checkpoints and external work can repeat.|
|Scheduled recovery|generation.py checks the generation token and database lease. Disposable PostgreSQL tests exercised expiry, stale completion, competing sessions and outbox handling. db_checks.py also killed competing fixture workers.|Single host only. Backend termination exercises disconnect recovery. No physical network partition or exactly-once provider guarantee.|
|Redis|desktop_cache.py adds a five-request per minute owner limit alongside SlowAPI and a five-minute UUID hint. SQL rechecks the scoped key and 24-hour validity. redis_check.py exercised separate owners, sixth-request rejection and pointer isolation.|On outage the shared limit drops out. Redis cannot authorize access. No measured desktop latency gain.|
|Ranking|The historical rerank_node fused FlashRank, BM25 and BGE cosine above 0.5 on validated pages before weekly selection. A rejected set previously admitted all pages. tests/test_desktop_graph.py covers that failure and an empty lexical index.|A rank alone does not establish support. Model availability, source coverage and validation still matter.|

## Submission benchmark

[Historical run](bench.json) and [paired baseline](before.json) each report a median of three 50-client batch p95s. They are separate runs with the original 12-slot configuration. The latter batches were about 575, 694 and 571 ms. The original recordings lack enough machine-state evidence to explain the entire 723.07 versus 575.24 ms difference. Compare 575.24 only with its [paired result](after.json) of 164.47 ms. Prior direct profiling showed median acquisition time falling from 380.82 to 125.97 ms. This supports pool contention as a contributor.

Run `dev up`, `dev redis`, then `dev compare-pool` without other loads. The [replay](pool-replay.json) used the working tree based on f56a7b3 and a fresh fixture listener on 18000 per arm. Four retained connections, one warmup per arm, three repetitions at 1, 10 and 50 clients, fresh common key per batch. The order counters simple time trends. Each p95 is nearest rank. The client measures through job ID receipt. Completion is separate.

|Slot limit in order|Median 50-client batch p95 (ms)|
|---|---:|
|12|737.43|
|4|186.75|
|4|187.69|
|12|735.89|

**Fixture result** — Reduced median batch p95 for 50 concurrent same-key submissions from 736.66 to 187.62 ms (74.5%) in a local PostgreSQL fixture by limiting the connection pool to four slots. Six batches per setting, zero HTTP failures across 732 measured submissions at all concurrency levels. This measures neither provider generation nor production traffic. Discarded zero CPU samples from launcher accounting. Future runs read the listening process.

## Retrieval and citation evidence

`dev eval` uses a character TF-IDF proxy. `dev models` used cached CPU models. [Raw results](models.json) contain 40 single-target prompts and 10 unsupported prompts over ten synthetic documents. Metrics use answerable prompts. The last column counts unsupported prompts returning any candidate. Recall@10 is weak evidence with this corpus size.

|Method|Recall@5|Recall@10|MRR|nDCG@10|Unsupported hits / 10|
|---|---:|---:|---:|---:|---:|
|BM25|1|1|1|1|4|
|BGE|1|1|0.9875|0.9908|6|
|BM25 + BGE|1|1|1|1|6|
|Fusion then BGE cross-encoder threshold|0.60|0.60|0.60|0.60|0|
|Desktop three-way fusion before weekly selection|1|1|1|1|10|
|Fixture qualified overlap|0.95|0.95|0.95|0.95|0|

The desktop ranking comparison uses the same fusion and cached model families on fixture text. FlashRank ranks every supplied passage. Hybrid ranking showed no advantage over BM25 on these labels. The fixture renderer produced 38 citations, all with exact source excerpts and matching provisional targets, and abstained on two answerable and all ten unsupported prompts. These mechanical checks establish copy fidelity only. Independent judgments in [review.csv](review.csv), generated-claim support and real-news recall remain unmeasured.

## Verification boundary

- `dev coverage` passed 72 offline tests. Its original coverage counters are superseded. Use the [release candidate suite reports](rc-coverage-suites.json) for verifiable counts.
- `dev integration` passed on disposable PostgreSQL including migrations and restore. `dev redis-test` used local Redis. `dev browser` passed fixture retry, digest, subscription, mailbox, mobile width and abstention on 8000. Ruff lint and formatting passed.
- Highest priorities for further assurance are a partition test on separate hosts, continuous manual recovery with bounded connections, authenticated end-to-end tests using isolated provider substitutes and broader independent relevance judgments. Linux CVEs and Google News remain deferred.
