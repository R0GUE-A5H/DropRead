# DropRead · Weekly briefings with source checks

DropRead helps readers follow a topic without scanning the same articles every week. Save a topic, read a briefing with linked evidence and schedule the next one. When the sources cannot support a summary, the desktop app shows qualifying excerpts or explains that the evidence is insufficient.

**Backend engineering focus** · FastAPI accepts the request. PostgreSQL records the work before generation starts and decides which worker may publish. Redis reduces repeated work. The recovery tests interrupt workers and reject late writes.

|Local experiment|Measured result|What it establishes|
|---|---|---|
|[Application HTTP path](docs/application-bench.json) with a simulated provider|222 successful submissions and 6 expected rate limits across 228 requests. 186 distinct jobs completed.|Request acceptance and job completion are separate events.|
|[Worker recovery and duplicates](docs/release-drill.json) with two fixture workers|60 batches of four concurrent same-key submissions produced 60 ready jobs. Zero submission errors.|One job per batch on one host. The load was deliberately paced.|
|[Frozen answer replay](docs/stages-v2.json) with archived desktop candidates|51 excerpt responses among 100 provisionally answerable questions. All 25 unsupported questions withheld. Zero summaries.|The fallback is conservative. Live summary accuracy remains unknown.|

[Technical deep dive](docs/ENGINEERING-DEEP-DIVE.md) · [Benchmark methods](docs/BENCHMARKS.md) · [Release checklist](docs/PUBLIC-RELEASE.md) · [Verification report](docs/FINAL-HANDOVER.md)

![Offline reader showing a briefing and locally captured mail](docs/demo-desktop.png)

[Mobile screenshot at 375 px](docs/demo-mobile.png)

## Original application and deployment

The original FastAPI entry point remains `src.ai_newsletter.app:app`. The [original pipeline diagram](docs/Arch.png) shows the earlier provider flow. See the [current architecture](docs/ARCHITECTURE.md) for the separate reader and worker. The desktop profile disables scheduled sends. The provider application outside desktop mode can schedule mail, use paid services and write to the configured database. Use the offline reader for a first run.

The [pull request checks](.github/workflows/offline.yml) use a disposable database. The [deployment workflow](.github/workflows/deploy.yml) in this revision requires a confirmed manual dispatch on main. Pushes and merges do not dispatch it. AWS deployment is deferred. See the [redeployment prerequisites](docs/AWS-REDEPLOYMENT.md) before considering a release.

## Choose a profile

| |Offline demo · 8000|Original application · 8080|
|---|---|---|
|Reader|Fixed synthetic identity|Authenticated session with Google OAuth|
|Sources|Ten local documents, deterministic excerpts|Search, crawl, validate, rank and synthesize|
|Execution|Separate fixture worker, retries and captured mailbox|Bounded manual jobs and recovery scan. Scheduling and sending disabled locally.|
|Dependencies|Local PostgreSQL, optional Redis, no account|Separate application database and provider configuration. Live requests may consume quota.|

## Run the offline reader

Use Windows, PowerShell, uv, Python 3.11 and Docker Desktop with Linux containers and the desktop-linux context. Start Docker Desktop and open PowerShell at the repository root. The first sync and container pull require internet access. The demo needs no API keys or external accounts.

```powershell
uv python install 3.11
.\dev.cmd setup
.\dev.cmd redis
.\dev.cmd up
.\dev.cmd doctor
```

Check that doctor reports the API ready, the worker lock held and the development database with pgvector. A fresh install needs free loopback ports 8000, 55433 and 56379. Use one local checkout at a time because the launcher shares a per-user environment and development volume.

These links open services on your own computer. Start the corresponding profile first.

Open [the local demo reader](http://127.0.0.1:8000/). Use `.\dev.cmd down` and `.\dev.cmd redis-stop` to stop the local stack. The development volume persists. Use the launcher with its explicit development Compose project. Use only compose.dev.yaml for the demo.

The [local desktop app](http://localhost:8080/) starts separately with `.\dev.cmd original`. It uses its own database, OAuth and provider configuration. Manual live generation can consume quota. Desktop scheduling and sending are disabled. Use the [local runbook](docs/LOCAL.md) for configuration, ports, recovery and shutdown. The offline application tests inject synthetic sessions and providers in an isolated process.

## Architecture

```mermaid
flowchart LR
    Browser --> Demo["Offline reader · 8000"]
    Browser --> App["Desktop application · 8080"]
    Demo --> Queue[(Demo jobs)]
    Queue --> Worker[Fixture worker]
    Worker --> Capture[(Local mailbox)]
    App --> Jobs[(Application PostgreSQL)]
    Jobs --> Manual[Bounded manual workers]
    Manual --> Graph[Search and ranking]
    Graph --> Verify[Citation checks]
    Verify --> Jobs
    App --> Redis["Redis · optional"]
    Demo --> Redis
    Worker --> Redis
    Manual --> Redis
    App --> Telemetry[Local metrics and traces]
    Worker --> Telemetry
```

**Request lifecycle** · The demo posts a topic and UUID to `/jobs`. One transaction records the request and its job. A separate worker claims a lease, renders excerpts and commits the result only while its token remains valid. The browser follows server-sent events with a polling fallback. A due subscription adds a local mailbox record.

On the original app, `POST /api/pipeline/init` checks session and CSRF, then reuses a matching digest or commits a running row before scheduling work. A dedicated PostgreSQL session guards manual generation. The reader can return before the background task finishes. [Detailed request path](docs/ARCHITECTURE.md)

PostgreSQL decides who can publish. Redis reduces repeated work and shares rate limits. During an outage, database checks and process-local limits remain active. [Decision record](docs/adr/001-local-coordination.md) · [Recovery behavior](docs/RELIABILITY.md) · [Monitoring](docs/OBSERVABILITY.md)

## Three-minute demonstration

1. **0–1 minute** · Select the simulated failure option, enter **Python** and submit. Watch the retry and second attempt. The worker reuses the same job.
2. **1–2 minutes** · Compare the citations with [the sample sources](briefing/sources.py). Subscribe and simulate a due run. The mailbox reports local capture. No email is sent.
3. **2–3 minutes** · Clear the failure option and try **Python snakes**. Show the abstention. Compare the [local demo metrics](http://127.0.0.1:8000/metrics) with the application measurements below. The [failure drill](docs/RELIABILITY.md) also covers process death and database disconnects.

## Measured behavior

The original application benchmark exercised 228 in-process HTTP submissions. It recorded 222 successes, six expected 429 responses and 186 completed jobs. Durations below are medians over three batches of eight independent users with synthetic providers.

|Case|Submission p95|Full batch|
|---|---:|---:|
|Cold, four generation slots|426 ms|958 ms|
|Warm SQL cache|456 ms|809 ms|
|Redis unavailable|621 ms|1,702 ms|
|One generation slot|312 ms|2,089 ms|

Submission p95 ends at the final response body. Full batch time includes background work for all eight clients. Neither column measures live inference or individual reader wait time. These are local measurements. The [raw samples](docs/application-bench.json) and [comparison methodology](docs/BENCHMARKS.md) explain the separate fixture experiment.

## Reproduce the checks

The offline suite has **144 tests**. Integration, application benchmarks and answer replay use port 55432 and automatically start a disposable pgvector/pgvector:pg18 container when native PostgreSQL tools are missing. If all native tools are on PATH, install matching pgvector for PostgreSQL 18. Browser checks use Microsoft Edge. Retrieval requires [cached models](docs/EVALUATION.md). The release drill also needs the two cached images listed in the [runbook](docs/LOCAL.md). Keep monitoring off while benchmarking. Run database commands sequentially. Use a disposable copy for measurement commands that write reports. To check the archived numbers without rewriting files, run `python verify_results.py` with Python 3.11.

```powershell
.\dev.cmd check
.\dev.cmd redis-test
.\dev.cmd browser
.\dev.cmd coverage-all
.\dev.cmd release-drill
.\dev.cmd app-bench
.\dev.cmd retrieval
.\dev.cmd answers
```

## Review the evidence

Run `.\dev.cmd review` after setup to open the offline 200-document review in your browser. Choose relevant articles or mark a topic unsupported, judge evidence sufficiency, then check quotation fidelity or claim support and grade the response. Save progress or export the completed CSV for independent scoring. Use the [two-reviewer protocol](docs/REVIEW.md).

## Limits

The reader demo uses ten documents. The larger evaluation has 125 synthetic questions. On the original desktop candidates, unsupported excerpt responses fell from 20 to zero, while responses to provisionally answerable prompts fell from 100 to 51. The offline adapter produced no verified summaries on the frozen set. Separate development controls verified successful synthesis. The stricter policy still misses relevant evidence. Independent review, live provider behavior and real inbox delivery remain unverified.
