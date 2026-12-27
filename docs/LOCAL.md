# Local Windows runbook

Run commands from the checkout in PowerShell. Run `.\dev.cmd --help` after the first setup. The user-level Docker Desktop CLI is detected even if the shell has an old PATH. Development uses desktop-linux and the explicit compose.dev.yaml file. Never start the default Compose stack here.

| Command after .\dev.cmd | Purpose |
| --- | --- |
| setup | Sync the locked Python 3.11 environment, wait for PostgreSQL, check database identity and vector availability, migrate, seed fixture tables |
| up / demo | Start the API and the worker, wait for /ready, optionally open the browser |
| doctor | Check interpreter, dependencies, migration heads, Compose status, vector version, worker lock and API |
| logs | Show recent service log lines |
| down / restart | Signal the two local processes and stop only the development database. Preserve its named volume |
| check / test | Run the full local checks or offline pytest alone |
| integration | Create a disposable PostgreSQL cluster on 55432, exercise migrations and concurrency, dump and restore fixtures, test checkpoint replay and stop the cluster |
| browser | Verify localhost using a temporary, headless Edge profile with external requests blocked. Refresh the screenshots |
| eval / models | Evaluate fixture search using lightweight features or the two cached BGE models on CPU |
| bench | Submit 184 synthetic requests including warm-up. Wait a minute before repeating to avoid the local rate limit |

The launcher uses %LOCALAPPDATA%\DropRead (set DROPREAD_VENV to a dedicated absolute environment path to override the venv, keeping its parent private) for the environment, random development password, locks and logs. Keep those files private. The API listens on 127.0.0.1:8000 and Compose publishes only 127.0.0.1:55433. Example settings are in [local.example](local.example). No environment file is required. The API and worker use separate locks. Restart after code edits. Shortcuts are optional.

## Reproduction prerequisites

Use Python 3.11, uv and Docker Desktop in Linux container mode. The offline fixture server needs only the Compose database. Integration uses a disposable pgvector/pgvector:pg18 container on desktop-linux when any of initdb, pg_ctl, pg_dump, createdb or pg_restore is missing. With all five on PATH, use PostgreSQL 18 with matching pgvector. Leave 55432 free. The browser check uses Edge.

|Command|Scope|
|---|---|
|release-drill|Requires cached pgvector/pgvector:pg18 and redis:7.4-alpine images and free loopback ports 55432 and 56380. Uses temporary containers for restart, lease, process, workload and restore checks. Run separately from integration.|
|coverage-all|Offline tests plus disposable database and child-process measurements|
|app-bench|Original FastAPI route with in-process HTTP, Redis and a temporary SQL database|
|retrieval|200 synthetic documents, 125 prompts and five ranking methods with cached models|
|answers|Replay saved desktop and dense candidates through synthesis and publication using cached BGE and disposable PostgreSQL|
|calibrate / rank-study|Reproduce the separate development calibration and ranking comparison with cached models|
|review|Open the [independent review](ANSWER-QUALITY.md) locally. Saves progress in browser storage and exports CSV|

## Three-minute demonstration

1. In the first minute open the reader on port 8000. Check the sample-data label, select simulated failure and submit Python with Enter. Watch Retry scheduled and Attempt 2.
2. Compare the two excerpts with briefing/sources.py. Subscribe, simulate a due run and show reader@example.invalid in the captured message. No provider participates.
3. Submit Python snakes to demonstrate abstention. Show /metrics, the zero outstanding failure count if present, and the benchmark report. Explain how replaying an ambiguous provider call could duplicate mail.

## Recovery, rollback and isolation

If startup fails, check Docker Desktop, then run doctor and logs. Resolve port conflicts without killing unrelated processes. The database password belongs to its existing named volume. Do not delete or regenerate it on authentication failure. Use down then up to recover the local stack. Run the integration test only when 55432 is free.

The integration harness demonstrates pg_dump -Fc, restore with pg_restore --exit-on-error into a fresh database, and a captured-row check. Its temporary backup is discarded after verification. It is not a backup of the running Docker volume. For a release rehearsal, stop local writers, retain a protected backup outside OneDrive, restore to an isolated database, check migration heads and schema, and validate record counts before changing the running version. Roll back application code against the additive schema first. The new migration refuses to drop nonempty mail history. Reconcile indeterminate mail against provider records before any manual retry. Do not requeue an uncertain send based on time alone.

## Incident review

A provider exception previously returned normally and the scheduler recorded Emailed. The adapter now classifies rejection, uncertain outcomes and acceptance. The synchronized scheduler test exposed a second problem. Two readers could both advance one schedule and send twice. A conditional update now claims the observed slot and creates its digest in one transaction. The integration check holds two readers at a barrier and asserts one provider call. The provider is mocked. The post-acceptance fault test confirms a later dispatcher skips the uncertain row.

A PostgreSQL queue keeps slot uniqueness and content publication in the same database. The cost is contention. Fifty clients initially exhausted the pool. Bounded connection admission allowed three 50-client batches with one job per batch. See BENCHMARKS.md for timings and scope.

## Original application on Windows

The [local desktop app](http://localhost:8080/) runs on your computer using the separate dropread_app database on the same loopback PostgreSQL instance. Use the same hostname throughout OAuth. For OAuth, register the local callback URI `http://localhost:8080/auth/google/callback`. The synthetic page stays on 8000.

- Run `.\dev.cmd original` to migrate the application database and start the original server. Run `.\dev.cmd original-stop` to stop it independently.
- Run `.\dev.cmd keys` to replace the provider bundle through a Windows dialog. Enter all seven fields or paste the labelled block using the button. This writes a Windows current-user encrypted file outside the checkout, checks provider metadata and restarts the original app. Clear the clipboard after pasting. Do not put credentials in source code, command arguments or a synced .env file.
- Run `.\dev.cmd providers` to repeat metadata requests. [Local provider status](http://localhost:8080/local/providers) shows the last results. Access to model listings, domains, sources and projects does not establish delivery, generation, sign-in or available billing quota. Google requires browser consent.
- Use [local readiness](http://localhost:8080/local/ready) to check database availability and configuration. The app uses a separate random session signing key. When keys are saved, original process output is discarded to prevent credential logging.
- Desktop mode disables the scheduler, email sends and remote tracing. Manual generation can use provider quota. Confirm free-tier availability first. No Serper credential is needed by the current NewsAPI search path.
- The default down command stops both applications and preserves the database volume. Restart reopens the original app if it was running. Never use the production Compose stack for this profile.

## Interrupted generation

The application scheduler uses revision c1037bd9ee41. Upgrade before starting the new code. A downgrade refuses to discard active claims. Stop new scheduling, allow existing work to drain and reconcile any indeterminate sends before rollback. The integration test exits a child at generation entry and expires its lease in the disposable database. It then races two schedulers and checks the original ID, one call to the simulated model and one mocked send.

For an original desktop digest labelled Source excerpts only, the generated summary was rejected. Inspect the cited articles directly. The short extracts are a reading aid and are excluded from caching and scheduled mail.

### Fixture API reload

The API supervisor started by `dev up` watches Python files directly under `briefing/`. Changing a file starts a fresh API process on loopback. A syntax error keeps the previous process running until corrected. Refresh the browser after reload to establish a fresh fixture session. Worker code and the separate provider application do not reload automatically. Use `dev logs` for startup errors.
