# Failure investigation

See the [release handover](FINAL-HANDOVER.md) for current desktop integration, measurements and limitations.

The former 12-slot pool retained four warm connections. A burst caused repeated connection opens under pool synchronization. Acquisition dominated measured spans. Retaining four and admitting four reduced churn for identical submissions. Revisit on mixed workloads.

In `briefing/jobs.py` a unique owner and key identify the request. A transaction serializes the owner and either reuses a matching job, rejects different input or creates work. Workers claim with SKIP LOCKED, refresh the lease and must still own an unexpired token at finish. Final content and captured mail intent commit together. Failed rows after three attempts are the dead-letter set. The owner can retry through the existing retry button. Only failed rows transition to queued. Never replay an ambiguous real email acceptance automatically.

`dev integration` kills two local processes, forces lease expiry and checks that repeated finish fails. It interrupts a disposable PostgreSQL backend and checks pool recovery. Separate tests exercise scheduler claims, manual checkpoints and restore. This is a single-host fault simulation. Before a manual digest write, the worker locks the running row and probes the dedicated lock session. A lost session rejects the write. The configured desktop launcher rescans unfinished work every 30 seconds after each pass. A failed connection can delay progress until the server releases its lock. Do not infer exactly-once provider side effects.
