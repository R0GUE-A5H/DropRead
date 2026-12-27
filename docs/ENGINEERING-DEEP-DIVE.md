# DropRead engineering deep dive

Start with the [architecture diagram](../README.md#architecture) and [request traces](ARCHITECTURE.md). Follow a submission through commit, execution and publication. A crash has different consequences at each boundary.

## Decisions and tradeoffs

**Durability before distribution.** PostgreSQL already stores users and digests. Keeping the request, job and eventual delivery intent close to those rows lets a transaction enforce consistency. Adding a broker would introduce a second publication boundary. In-memory tasks alone lose the wake-up if the API exits after commit. The [desktop sweep](../src/ai_newsletter/services/manual.py) recovers durable running rows. The [fixture worker](../briefing/jobs.py) instead polls a queue. The profiles share primitives but exercise different ownership mechanisms.

**Schema follows the read path.** [Models](../src/ai_newsletter/models/models.py) link users to digests and scheduled mail to a digest and subscription. The digest history index starts with user and title, then descending creation time. The query also orders by ID to break ties. A cache slug index serves exact scoped lookups. A separate HNSW index supports exploratory vector search. Approximate similarity cannot establish account ownership or interchangeable facts. [Query plans](rc-plans.json) include a forced diagnostic index choice on a small synthetic collection. Use representative distributions before changing indexes.

**Transactions and fencing.** The [application router](../src/ai_newsletter/router/digest_router.py) ends its authentication read before trying a short Redis lease. On the slow path it locks the user row and rechecks current work. The commit precedes background enqueue. A [manual runner](../src/ai_newsletter/services/manual.py) holds a dedicated session advisory lock during provider work. For publication, [generation_session](../src/ai_newsletter/services/generation.py) locks the running digest and probes that same connection. Scheduled generation instead checks a database lease and token under a row lock. Never hold a pooled write transaction across provider latency.

**Delivery boundary.** [run_scheduled_digests and dispatch_pending](../src/ai_newsletter/services/scheduler.py) separate creation from sending. Before dispatch, a committed indeterminate state protects against blind retry. A crash before the send can lose delivery until reconciliation. A crash after provider acceptance can otherwise duplicate it. Email acceptance alone cannot prove inbox delivery. Desktop mode disables this scheduler.

**Diagnosis.** Compare API latency with acquisition, slot wait, queue age, worker attempts and generation stage times. [Telemetry](../src/ai_newsletter/utils/telemetry.py) provides span and carrier helpers. [Monitoring](OBSERVABILITY.md) is optional. Keep topics, recipients and job IDs out of metric dimensions. The [pool experiment](BENCHMARKS.md) found connection churn under identical submissions. The separate application benchmark found that reducing generation slots prolonged completion even when submission was faster. Neither identifies live provider costs.

**Retrieval.** The historical [ranking comparison](../rank_study.py) reconstructs a positional join error. FlashRank reordered passages in place. Embeddings for that sorted order were associated with URLs in the original order. Keeping identities attached to scores fixes attribution. The [desktop node](../src/ai_newsletter/orchestration/nodes/rerank.py) uses normalized dense vectors with BM25 fallback. Small validated pools bypass the similarity floor. The non-desktop path still uses FlashRank. Ranking is only a shortlist. [Evidence checks](../src/ai_newsletter/orchestration/evidence.py) separately test whether the requested information and cited facts are present.

**Scaling hypotheses.** At 10×, replay the measured user and topic mix, add skewed owners and slow providers, then profile lock waits, provider quota, queue age and database connection headroom. Count dedicated manual connections as well as pool capacity across processes. At 100×, test admission control, fairness, bounded retries and independent worker capacity against an explicit latency target. Evaluate partitioning only with evidence of contention. A multi-host rollout would require shared durable storage, authenticated service traffic, a connection budget across replicas, coordinated migrations, restart and clock tests, partition drills, trace propagation checks and reconciliation of ambiguous external sends. Local file locks and process-local limits cannot coordinate hosts. These are design considerations, not measured capacity.

## Interview questions

Each entry includes a follow-up, the reasoning to demonstrate and the implementation to inspect.

### Requests and storage

1. **What exactly did a successful submit commit?** What if enqueue fails? Walk through the running row, commit, wake-up and restart scan. [submit](../src/ai_newsletter/router/digest_router.py) and [snapshot](../src/ai_newsletter/services/manual.py).
2. **Why lock the user row?** What happens with two different topics? Both writers could otherwise observe spare topic capacity. The lock trades per-owner parallelism for a consistent check. [submit](../src/ai_newsletter/router/digest_router.py).
3. **How is a replay different from coalescing?** What happens when the payload changes? The demo records owner, key and payload. Different keys can join identical active work. Conflicting key reuse fails. [submit](../briefing/jobs.py).
4. **Why can an HTTP 200 count as a failed submission?** How would a topic limit affect the metric? A successful transport without a digest ID does not prove acceptance. [batch and submit](../application_bench.py).
5. **How do you prevent cross-user reads?** Is a digest UUID enough? Verify the authenticated account and scope the query by owner even if the ID is known. [get_current_user](../src/ai_newsletter/services/auth.py) and [get_digest_by_id](../src/ai_newsletter/services/digest.py).
6. **Why this composite index order?** What if timestamps tie? Equality predicates narrow the history before time ordering. The ID tie-break may still require sorting. [Digest](../src/ai_newsletter/models/models.py) and [init_pipeline](../src/ai_newsletter/router/digest_router.py).
7. **Why keep SQL as the job store?** When would you reconsider? Explain atomic scheduling and row contention. Measure backlog, write amplification and polling before adding another system. [schema](../briefing/schema.sql) and [schedule](../briefing/jobs.py).

### Cache and concurrency

8. **What invalidates a desktop cache entry?** Can identical words yield different results tomorrow? Trace owner, UTC day, prompt, model and search inputs in [scoped_key](../src/ai_newsletter/services/cache.py).
9. **Can a stale Redis UUID leak deleted content?** What if invalidation fails? SQL must still match scope and validity. Exercise deletion and owner isolation in [application_bench](../application_bench.py) and [get_cached_digest](../src/ai_newsletter/services/cache.py).
10. **Can two callers both think they lead?** What if the lease expires mid-call? Redis suppresses redundant work opportunistically. SQL rechecks state before writes. [leader](../src/ai_newsletter/services/desktop_cache.py) and [init_pipeline](../src/ai_newsletter/router/digest_router.py).
11. **Why compare tokens in Lua?** What if a slow renderer completes after takeover? A stale renderer must neither replace the value nor release a successor's lock. [cached](../briefing/accelerator.py) and [FINISH](../src/ai_newsletter/services/accelerator.py).
12. **What changes during Redis failure?** Can the same global rate still be promised? A shared counter becomes unavailable. Local limits and SQL protections have different scope. [limited](../src/ai_newsletter/services/accelerator.py) and [throttled](../src/ai_newsletter/services/desktop_cache.py).
13. **Why could fewer connections help?** Would you apply that setting to every endpoint? Compare acquisition and lock waits with a warm retained pool under the same workload. Recheck independent owners. [start and db](../briefing/jobs.py) and [pool replay](../compare_pool.py).

### Failure and recovery

14. **How do workers avoid claiming the same row?** Is ordering strictly fair? Locked rows are skipped, so availability and scheduling can reorder jobs. [claim](../briefing/jobs.py).
15. **Why check expiry as well as the token?** Can an expired owner publish before takeover? The conditional update also requires running state and database time inside the lease. [finish](../briefing/jobs.py).
16. **What happens if generation exceeds its lease?** What if heartbeat fails? Renewal must still own the claim. A lost worker cannot rely on cancellation alone to prevent writes. [heartbeat and owns](../src/ai_newsletter/services/generation.py).
17. **How is disconnect different from process death?** Could a reconnected client silently regain ownership? A dedicated session ending releases its advisory lock. The old writer probes that connection under a digest lock. [_run_one](../src/ai_newsletter/services/manual.py) and [generation_session](../src/ai_newsletter/services/generation.py).
18. **What prevents endless fixture retries?** How does a crash on the final attempt differ? Explain jitter, the attempt cap and terminal handling of expired rows. [claim and finish](../briefing/jobs.py).
19. **How do two schedulers avoid duplicate sends?** What survives a crash between creation and generation? Trace the conditional slot advance and unique delivery intent in [run_scheduled_digests](../src/ai_newsletter/services/scheduler.py) and [ScheduledMail](../src/ai_newsletter/models/models.py).
20. **Why can a timeout require human reconciliation?** What happens after acceptance but before recording it? Explain the ambiguity window and duplicate risk in [dispatch_pending](../src/ai_newsletter/services/scheduler.py) and [delivery tests](../tests/test_scheduler_delivery.py).
21. **How would you roll back safely?** What if there are active claims? Drain writers, retain history and test restoring a backup. Show the refused downgrade in [integration](../local_db.py).

### Quality, measurement and scale

22. **Why did the old ranker misattribute scores?** How would you reproduce it? Permute a passage list and compare a positional join with ID-based mapping. [compare](../rank_study.py).
23. **Why can a cross-encoder lower recall?** Can it rescue a missing candidate? Its candidate window caps recall, and an uncalibrated cutoff can discard every hit. [evaluate](../evaluation.py).
24. **What separates relevance from sufficiency?** Would an approval year answer a funding question? Require the requested fact type in a supporting statement. [detail and compatible](../src/ai_newsletter/orchestration/facts.py).
25. **Why were there zero frozen summaries?** Was the verifier responsible? No proposals reached it. Distinguish retrieval loss, admission loss and the literal adapter. [extract](../answer_check.py) and [stages](../quality_report.py).
26. **What does reviewer agreement measure?** Why exclude empty unions from Jaccard? Shared abstentions can dominate apparent overlap. Report unsupported agreement and denominators separately. [agreement](../review.py).
27. **Why is batch p95 noisy here?** How can submission improve while completion slows? With eight samples nearest-rank p95 is the maximum. Background semaphore waits extend the batch. [HTTP benchmark](../application_bench.py).
28. **How would you diagnose a slow briefing?** What if HTTP latency looks normal? Correlate spans with queue age, acquisition delay, retries and stage durations. [timed_stage](../src/ai_newsletter/utils/metrics.py) and [span](../src/ai_newsletter/utils/telemetry.py).
29. **What would you test at 10× traffic?** Which resource would you cap first? Measure each stage under varied topics, then budget connections and workers against the observed constraint. [resume_manual](../src/ai_newsletter/services/manual.py).
30. **What breaks at 100× across hosts?** Does the local restart drill prove partition safety? Identify coordination scope, shared rate enforcement, lease edge cases and external delivery ambiguity. Specify a partition and recovery test beyond [drill](../release_drill.py).
