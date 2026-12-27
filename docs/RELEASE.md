# Prior infrastructure release review

This historical report covers the release through da32a53. See the [current answer quality report and checklist](ANSWER-QUALITY.md).

## What changed

- Desktop submissions and recovery now share Redis coordination with the demo. A short lease groups requests by owner and topic. PostgreSQL serializes the final decision, and a dedicated advisory session guards manual writes. Up to four jobs run per process. Configured desktop recovery scans again 30 seconds after each pass.
- Deleting a topic clears all current cache variants for that owner in the same SQL transaction. Stale Redis hints cannot authorize reads. Session email and user ID must match. Trace context follows submission into background generation.
- Delivery outcomes distinguish local capture, acceptance, rejection and uncertainty. A transport timeout leaves the outcome unknown. An interrupted send remains indeterminate for reconciliation. A regression caught an overly broad exception handler that obscured this distinction.
- The original FastAPI app now has a disposable HTTP benchmark and endpoint smoke tests. The evaluation uses the actual desktop ranking node and separately replays synthesis with synthetic dependencies. A new reviewer command scores all five strategies. The historical demo packet is unchanged.

## What was measured

[Application measurements](BENCHMARKS.md) include 222 successful submissions, six expected rate-limit responses, no timeouts and 186 completed jobs. The warm SQL cache avoided 48 synthetic generations. Redis showed no speedup in these small batches. Serializing the worker group raised median cold batch time from 958 to 2,089 ms. The older 74.5% reduction belongs exclusively to the fixture pool experiment.

[Ranking and answers](EVALUATION.md) used 200 synthetic documents and 125 prompts. Two-way fusion achieved 88.5% Recall@10. The desktop node achieved 84.5%. The strict extractive adapter produced zero verified summaries. Excerpts appeared for 120 prompts, including 20 unsupported topics. Five prompts received no answer. These observations do not establish live factual accuracy.

|Coverage scope|Process reports|Statements|Branches|
|---|---:|---:|---:|
|Offline pytest, 80 passed|1|42.76%|26.28%|
|Integration drivers|5|48.34%|23.40%|
|Interrupted child processes|3|17.21%|2.40%|
|Combined union|9|61.65%|41.99%|

Run `dev coverage-all`. [Suite totals](coverage-suites.json) use the same 2,673 statements and 624 branches in src.ai_newsletter and briefing. Coverage.py merged execution data, counting each line or branch once. Drivers include the original route smoke test, database and scheduler checks and checkpoint replay. The three children exited via instrumented os._exit. Two forcibly terminated processes left no report. Browser, model evaluation, timing and independent Redis measurements are outside these percentages.

## What to understand

A successful HTTP response means the request was accepted. Generation can still fail. Redis can disappear or expire during work, so committed rows, claim tokens and session checks determine ownership. Recovery may repeat provider work. An accepted email has no guaranteed inbox receipt. A citation can quote the right text while answering the wrong question.

The demo uses synthetic identity and database capture. The benchmark injects test identity inside a disposable ASGI app and bypasses actual OAuth. Local verification covered CSRF, identity isolation, worker interruption, migration, rollback, backup and restore, Redis and an Edge browser walkthrough. Live providers, end-to-end distributed traces across hosts, real mail, physical partitions and independent human review remain unverified. Linux CVE and Google News discovery are deferred.

## Release verification

A fresh local clone of cc1daf8 passed locked offline sync and `python -B dev.py check` under Python 3.11.9 with 80 tests. The clone stayed clean. All eight loopback URLs responded with HTTP 200 while their services were running. Monitoring was stopped afterward. The review archive includes the sample screenshots and excludes private work logs, deployment automation, credentials, databases and Git history.
