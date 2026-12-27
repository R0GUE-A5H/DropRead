# Local operations

Use [the runbook](LOCAL.md). Start Docker Desktop and run `dev setup`, `dev redis`, `dev up`, `dev doctor`. Use `dev verify` for offline checks, disposable PostgreSQL integration, Redis, fixture startup and Edge. It leaves local services available. Run `dev benchmark` separately after the write limit resets. `dev monitoring` is optional. Stop monitoring and Redis separately before `dev down` if desired.

Inspect /ready and /metrics on port 8000, then check worker heartbeat and `dev logs`. Retry failed fixture jobs through the UI. Do not clear database volumes or manually reset in-flight tokens. Backups and restore drills run against a disposable cluster only. No migration of provider tables is required for the optional trace column. Rolling back the local code can leave that nullable column in place.
