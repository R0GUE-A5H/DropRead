# DropRead release candidate

This report records the release candidate at f4f9a84. The [portfolio checklist](PUBLIC-RELEASE.md) records subsequent tooling checks.

**Scope** · A local Windows validation of a weekly briefing application. Feature development is frozen. The original app and offline demo have separate workers. The synthetic evaluation does not establish real-world accuracy or production capacity.

## Evidence matrix

Run the commands below from PowerShell with `.\dev.cmd` followed by the command name. Use the [installation guide](../README.md), [operational runbook](LOCAL.md) and [model prerequisites](EVALUATION.md). Run commands using port 55432 sequentially.

|Question|Implementation and check|Command|Result|
|---|---|---|---|
|Does the passage supply the requested kind of fact?|[Typed cues](../src/ai_newsletter/orchestration/facts.py), [verifier](../src/ai_newsletter/orchestration/evidence.py), [paired cases](../tests/test_evidence_regressions.py), [additional cases](../tests/test_evidence_types.py)|check|4 of 8 paired cases failed before correction. All 8 and 32 additional cases passed afterwards. 134 offline tests passed including the previous 91.|
|Why was a question unanswered?|[Replay](../answer_check.py), [attribution](../quality_report.py), [controls](../quality_cases.py)|answers|[Stage counts](stages-v2.json) and [per-question traces](answers-v2.json) separate proposal and publication.|
|Can an independent reviewer grade the output?|[Reader](../frontend/judgments.html), [scorer](../review.py), [validation tests](../tests/test_review_v2.py)|review, then use the [scoring instructions](ANSWER-QUALITY.md#review-locally)|[Edge check](../review_browser_check.py) exercised range selection, storage, restore, CSV and five-strategy scoring with temporary test inputs. Temporary batch exports returned 10, 25 and one final row. No human grades collected.|
|Do both profiles start?|[Desktop launcher](../provider_local.py), [demo check](../browser_check.py)|original, up, doctor, browser|8080 home and local readiness and 8000 home and readiness returned 200. Mobile layout, retry, abstention and mailbox passed on 8000.|
|Are writes scoped and recoverable?|[HTTP smoke](../application_bench.py), [database races](../db_checks.py), [scheduler](../scheduler_check.py), [mail tests](../tests/test_scheduler_delivery.py)|coverage-all|Original ASGI routes with synthetic sessions, 50 ms provider delay, competing claims, disconnects, scheduler interruption and delivery outcomes passed.|
|Does coordination degrade safely?|[Redis tests](../redis_check.py), [container drill](../release_drill.py)|redis-test, release-drill|50 calls through ten threads caused 50 fixture computations without coalescing and one with it. Owner throttle and cache isolation passed. [Drill samples](release-drill.json) below.|
|Can the schema roll back?|[Disposable database](../local_db.py)|integration or coverage-all|A legacy indeterminate delivery survived upgrade and downgrade. Active generation blocked downgrade. Backup restored into a new database.|

## How to interpret the answers

The [original baseline](ANSWER-QUALITY.md) contains two provisionally relevant documents per answerable request. The template often puts aliases in titles or across articles. None of the 200 designated bodies cleared the old majority-token rule. The current semantic filter can accept a related passage, while the offline extractive adapter requires a self-contained literal answer. Ranking and generation do not consult the targets.

|First point without a provisional target or proposal|Archived desktop|Saved dense|
|---|---:|---:|
|No target retrieved|2|6|
|Target retrieved but none admitted to synthesis|48|43|
|Target admitted but adapter proposed nothing|50|51|
|Verified summaries|0|0|
|Unsupported questions withheld separately|25/25|25/25|

The first three rows partition 100 provisionally answerable questions. They measure target loss, not necessarily abstention. Desktop invoked the adapter 51 times and published 51 excerpt responses. Fifty contained a target and 63/77 citations matched one (81.8%). Dense invoked it 52 times and published 52 excerpt responses with 65/74 matches (87.8%). One response in each run cited only non-targets. These results match the preceding replay. No proposed summary reached verification in either frozen run. All records finished in the ready state. There were no observed synthesis exceptions or rejected proposals to explain these zeroes. A failed job would stop the replay.

With all documents supplied, 36 separate development questions produced 36 verified extractive claims and 12 unsupported controls abstained. This measures the path with direct wording. The controls cannot measure free-form writing. The [blind review](ANSWER-QUALITY.md#review-locally) uses the saved dense responses and all five archived candidate lists for later scoring. Quotation fidelity, relevance and factual support are separate judgments.

**Limits** · English rules are useful for rejecting obvious errors. They cannot prove entailment. Nested clauses, unfamiliar verbs, ambiguous dates, multiple amounts attached to different entities, pronouns and implicit causation can defeat them. Review false negatives on new development passages with explicit aliases and supporting spans before considering any policy change. Keep a fresh independent holdout. Do not lower the threshold to match this collection.

## Local operations

Two independent demo workers processed 60 batches of four concurrent submissions sharing one key per batch. In 33.14 seconds, 0/240 submissions failed and 60 distinct jobs became ready. Peak sampled queued plus running jobs was two. At half-second intervals the two Windows worker trees together peaked at 93.6 MiB summed RSS and used about 3.36 CPU seconds including launchers. Shared pages may be counted twice. The database, HTTP server and Redis are outside those resource figures.

A separate probe waited 15.2 seconds for a 15-second lease and reclaimed it at 15.219 seconds. The original token could no longer publish. PostgreSQL restart to a successful pooled query was 1.812 seconds with four failed probes. During Redis downtime the fallback completed in 219 ms. Restart to a confirmed cache hit took 422 ms. Restore matched the ready-row count. These are individual local observations. The restart probes ran separately from the bounded workload. They do not establish multi-host behavior, a recovery objective, sustained peak capacity or exactly-once email delivery.

For comparison, the [archived application benchmark](application-bench.json) recorded 222 successes and six rate-limit responses in 228 in-process HTTP submissions, with 186 jobs completed. [Timings](BENCHMARKS.md) separate submission from batch completion. The container workload above goes directly through the fixture job interface and cannot be used to claim an HTTP speedup.

### Coverage

[Suite counts](rc-coverage-suites.json) use the same 2,811 statements and 700 branches in the application and briefing packages. [Offline file detail](rc-coverage-summary.json) excludes driver scripts and the browser UI.

|Suite|Reports|Statements|Branches|
|---|---:|---:|---:|
|Offline|1|44.01%|31.57%|
|Integration|5|47.85%|23.14%|
|Child processes|3|17.22%|2.14%|
|Combined union|9|62.01%|45.43%|

Forced termination can prevent coverage flush. Two killed processes contributed no data. Separate browser, model and restart runs are outside the union.

## Technical walkthrough

- **Why keep PostgreSQL authoritative?** Redis can disappear or retain a stale pointer. An owner-scoped database lookup decides whether a cached result is usable. [Manual jobs](../src/ai_newsletter/services/manual.py) guard publication through a separate database session.
- **Why can an expired worker still be dangerous?** A pause can outlast a lease. [Fixture jobs](../briefing/jobs.py) check ownership on completion. A stale token cannot commit even when the previous process resumes.
- **Why withhold an answer with a high retrieval score?** A report can describe the project but omit the price, date or cause. [Evidence tests](../tests/test_quality.py) distinguish topicality, requested information and citation support.
- **Why avoid retrying ambiguous delivery?** A timeout can occur after acceptance. Reconcile indeterminate rows first. [Recovery and rollback](LOCAL.md#recovery-rollback-and-isolation) describe the safe order.

### Demonstrable accomplishments

- Built and tested owner-scoped digest submission and recovery against disposable PostgreSQL and Redis. Demonstrated stale-write rejection and 60 ready fixture jobs across two local workers from 60 paced batches of four concurrent submissions sharing one key per batch.
- Instrumented a 125-question synthetic replay, exposed a zero-proposal failure and separated quotation checks from claim support in an offline review workflow.

## Reproduction scope

A fresh local clone of 357c03c installed with `uv sync --offline --locked --group dev` from the local cache. The fresh interpreter passed `python -B dev.py check` and left the checkout clean. The populated rollback test was subsequently run in the working tree with `coverage-all`. All nine linked loopback endpoints returned HTTP 200 while their services were running. Monitoring was then stopped. The browser review and scorer were checked with temporary inputs, without a completed human CSV. Commands for saving keys, contacting providers and interacting with external accounts are outside this validation.

## Release checklist

- [x] Run the locked offline checks, real database integration, isolated worker recovery, browser workflow and replay.
- [x] Retain the [historical measurements](RELEASE.md) and document the [three-minute demonstration](../README.md#three-minute-demonstration).
- [ ] Obtain independent grades. Evaluate live discovery, sign-in, generation and delivery separately before making public accuracy or availability claims. No production, remote, paid or real-mail tests were performed.

The [release notes](../CHANGELOG.md) summarize compatibility. The adapter, provisional judgments and semantic thresholds remain experimental. The demo captures mail locally. Desktop scheduling and outbound mail remain disabled.
