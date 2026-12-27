# Public release checklist

## What to show

Start with the [three-minute demo](../README.md#three-minute-demonstration). Use the [deep dive](ENGINEERING-DEEP-DIVE.md) for design questions and the [benchmark guide](BENCHMARKS.md) for the limits of each number. The [handover](FINAL-HANDOVER.md) is the previous release candidate report. The historical reports retain their original inputs and measurements.

## Local verification

- [x] Lockfile checked offline. Python 3.11 and the dev group installed from cache in a fresh local clone. Setup, Redis, up and doctor reused the existing loopback development volume. Disposable integration independently exercised an empty database, migrations, rollback, recovery and restore.
- [x] Offline suite now includes one additional review-agreement test. The recorded coverage percentages belong to the earlier 134-test release candidate. They have not been relabelled as a new coverage run.
- [x] Recalculate public measurements with [verify_results.py](../verify_results.py). Keep the original JSON and CSV evidence alongside the code. No external inference was measured. Historical durations are observations from the recorded runs.
- [x] Review the [pull-request workflow](../.github/workflows/offline.yml). Its read-only job installs the lock, runs offline checks and uses a disposable PostgreSQL service for migration, race and recovery checks. Local YAML, step references and equivalent Windows checks were validated. Hosted Ubuntu execution, action resolution and service networking remain unverified.
- [x] Check launcher commands, local shortcut targets and working directories. Shortcuts are machine-specific and excluded. Use [dev.cmd](../dev.cmd) in the public copy. No credential dialog, metadata probe or deployment job is needed.
## Original repository release boundary

This checkout preserves the original history, proxy files, container definitions and production workflow. Only the separate portfolio archive omits them. Keep local credentials, private logs, database dumps, review exports and machine settings out of Git.

- The offline workflow runs on pull requests with read-only contents permission. It runs a local PostgreSQL service and uses fixture settings. It does not deploy. Hosted execution and runner usage must be checked separately.
- Pushing a feature branch alone does not match the existing deployment trigger. A merge into main can rebuild the base image, execute migrations against the configured database and restart the remote application. The workflow uses a mutable base tag and its installation step does not enforce the development lock. An offline check does not validate that image.
- Before a production release, verify the provider configuration and request budget, back up and test a restore, drain scheduled work, coordinate the migration with the scheduler, and reconcile uncertain mail attempts. Review the [operations guide](OPERATIONS.md). The two new revisions add scheduled mail history and generation claims. Downgrade guards can refuse a destructive rollback.
- The old proxy configuration under nginx is retained for compatibility. The checked-in production Compose file uses Caddy. Use only the explicit local Compose files for development.
- The provider app reads settings from the process environment and the environment file matching APP_ENV outside the isolated profiles. See [configuration fields](../src/ai_newsletter/core/config.py). Keep OAuth callback URLs aligned with the application origin. The non-desktop default remains 12 candidate pages, while desktop defaults to 30. The number of upstream queries can still differ from the original pipeline.

## Attribution and owner decisions

No repository license or declared project license was found. No redistribution terms have been added on the owner's behalf. Before publication, confirm ownership and permissions for code, screenshots, fonts and embedded icons. Decide what reuse terms to grant. Preserve any applicable third-party notices.

[Project dependencies](../pyproject.toml) and the [lockfile](../uv.lock) identify Python packages and versions. The original templates reference Tailwind CSS, HTMX, Alpine.js and Google Fonts. The [model evaluation](EVALUATION.md) uses BAAI BGE models and FlashRank with MS MARCO TinyBERT. The demo uses PostgreSQL with pgvector and optional Redis. Optional monitoring uses Grafana, Prometheus and Jaeger. Package wheels, container images, vendor model weights and font files are not distributed here. These components have separate upstream terms. The Python lock does not pin CDN assets, model cache revisions or image digests.

- [ ] Confirm redistribution rights and license terms. Review hosted workflow permissions and deployment approvals before merging.
- [ ] Two independent reviewers complete the [blind evaluation](REVIEW.md) before any human-quality claims. No human scores are included. This does not block a clearly labelled synthetic demonstration.
