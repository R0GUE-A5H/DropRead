# DropRead local architecture

The Windows launcher starts the development Compose project and runs Alembic against the loopback database. It then creates the separate demo schema in briefing/schema.sql. The FastAPI service and worker run in different Python processes. Each uses a bounded connection pool. The live OAuth, model, crawler and mail clients are absent from the fixture service.

## Request path

1. POST /jobs accepts a UUID key and topic. A transaction locks the fixture owner, checks the stored request payload, and either returns an existing ID or inserts a digest and job. The same key with different input returns 409. Different keys can join identical active work under the same user. A user-level lock also serializes distinct requests briefly. This trades write throughput for a small lock scope with no additional service.
2. A worker claims one available row using FOR UPDATE SKIP LOCKED, sets a 15-second lease and replaces the claim token. A slow render renews the lease. The final update requires a live token. Failed work retries with exponential delay and jitter, up to three attempts. Cancellation invalidates the token. The fixture renderer returns retained excerpts or abstains. It never contacts publishers.
3. The page follows a same-site fixture event stream and can poll the status endpoint. Browser writes require a loopback origin and custom header. The local identity is shared by all users of this computer. Use only synthetic content. This service has no production identity path and must never be exposed on a network.
4. A scheduled job and advancement of its UTC slot commit together. The subscription stores an IANA zone, currently UTC in the UI. Weekly arithmetic picks the first occurrence on a fold and moves forward across a gap. Simulate due run changes the next slot to now. The scheduled digest and local outbox insert share one commit. Capture is a subsequent database update. No message leaves the database.
5. /live checks the API, /ready also requires PostgreSQL and a recent worker heartbeat, and /metrics reports aggregate counts and oldest due time. Worker logs include job, attempt and elapsed time. No topics or recipients are metric labels.

## Application path

The provider-backed application remains separate. The subscription module manages preferences. The mail adapter formats a restricted set of HTML tags and supplies the SDK a stable key based on digest ID. The scheduler compares the original slot before advancing it and inserting a running digest. Generation occurs outside that transaction. A successful scheduled generation commits content and scheduled_mail together. The dispatcher claims pending mail before contacting the provider. An interrupted claim remains indeterminate and requires reconciliation. Acceptance never establishes delivery. An unsubscribe cancels pending mail. It cannot retract an already claimed send.

For scheduled work the subscription advance, running digest and queued mail intent are one transaction. Each invocation processes at most 25 claims. PostgreSQL SKIP LOCKED assigns a token and 90-second lease. The worker checks it every 25 seconds and locks the row before changing progress or publishing content. If the process dies, a later scheduler tick can reclaim the same ID after expiry. The next claim after three interrupted attempts marks generation failed. A completed refusal is terminal. Cancellation invalidates the token and marks unfinished digests failed. Uncertain provider acceptance still requires reconciliation.

Manual topic submissions use a user row lock and a single latest history row. New manual jobs run as application background tasks. The single-instance desktop launcher snapshots pending manual IDs before accepting requests, excludes scheduled work and resumes eligible jobs after graph initialization. Recovery skips deleted jobs and bypasses cached responses. The configured launcher repeats the scan after each pass. An advisory session and row check fence local writers. Multi-host behavior remains untested. The desktop profile keeps the scheduler and real sends disabled. A low-signal manual desktop result may show explicitly labelled, short extracts from the retained sources. Excerpts never enter the cache or mail queue. The original checkpoint keeps its refusal. Checkpoint restoration validates the stable digest ID and original topic. Older checkpoints use their canonical title. Gatekeeping and cache lookup precede graph execution. The process-death test mocks upstream services. A separate two-process test exercises PostgreSQL checkpoint storage with synthetic graph nodes.

## Decisions and limits

- PostgreSQL handles contention and slot uniqueness. The optional Redis service handles acceleration and shared limits.
- Exact cache lookup in create_digest includes the owner, original topic, slug, mode, UTC date, active feed configuration, language, search limit, model, prompt templates and pipeline version. SQL also rejects future entries and entries older than 24 hours. Anonymous requests bypass reuse. The historical semantic search helper remains for offline comparison. Changes within an individual feed do not invalidate earlier same-day hits. A ready topic already on the dashboard is retained until a new generation is requested.
- Static fetching rejects ambiguous DNS, nonpublic addresses, credentials, nonstandard ports, redirects, compressed or oversized responses. HTTPS verifies the original hostname over the pinned address. The browser fallback was removed because it could issue additional uncontrolled requests. Some JavaScript-rendered sites will have only snippets. Tests used no live publishers.
- The synthesis prompt labels retained sources. Output checks reject missing citations, unsupported numbers and weak lexical matches. Word overlap does not establish truth or entailment. Synthetic excerpts and actual model outputs have different reliability characteristics.
- The [offline workflow](../.github/workflows/offline.yml) runs on pull requests. For PR #1, [GitHub Actions run 52081025884](https://github.com/R0GUE-A5H/DropRead/actions/runs/52081025884) passed on hosted Ubuntu with a disposable PostgreSQL service. This verifies that revision’s tests, migrations and concurrency checks. It does not establish live provider behavior, external telemetry, production readiness or email delivery. The [deployment workflow](../.github/workflows/deploy.yml) requires a confirmed manual dispatch on main.
## Local execution paths

```mermaid
flowchart LR
    Browser --> API[Fixture API 8000]
    API --> Redis[Redis limiter and exact cache]
    API --> PG[(PostgreSQL)]
    Worker --> PG
    Worker --> Redis
    PG --> Outbox[Captured fixture mail]
    API --> OTLP
    Worker --> OTLP
    OTLP --> Prometheus
    OTLP --> Jaeger
    Grafana --> Jaeger
    Grafana --> Prometheus
    Browser --> Original[Provider application 8080]
    Original --> Redis
    Original --> OTLP
    Original --> Graph[LangGraph]
    Graph --> Checkpoints[(Separate application database)]
```

See [decision 001](adr/001-local-coordination.md) and the [failure investigation](RELIABILITY.md).


## Where the profiles meet
Both profiles import shared Redis coordination primitives, delivery outcomes and telemetry from src/ai_newsletter. The demo deliberately uses a fixed identity, demo schema, durable worker process and database mailbox. The desktop route has authenticated sessions and CSRF, a three-topic limit, exact per-owner cache, real graph and background tasks. A bounded four-slot worker group and recovery sweep handle manual work. The scheduled dispatcher uses leased SQL claims and is disabled by the desktop launcher.

The [application benchmark](application-bench.json) runs create_app with an in-process ASGI transport, synthetic identity injection and temporary database. Its test header is only interpreted inside the benchmark process. The public router exposes no test authentication switch.
