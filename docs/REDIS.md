# Local Redis

See the [release handover](FINAL-HANDOVER.md) for current desktop integration, measurements and limitations.

Run `dev redis`, `dev redis-test` and `dev redis-stop` from the Windows launcher. Use `dev doctor` to inspect readiness. The loopback-only port is 56379. This disposable, unauthenticated service is for synthetic data on a trusted computer. Its 64 MiB limit rejects writes instead of evicting active locks.

The fixture renderer hashes owner, exact topic and corpus with an explicit version. A miss competes for a ten-second NX lease, checks again, and caches successful text for five minutes. Lua verifies ownership before publish and release. Invalidation deletes value and lease together. Followers wait at most two seconds then return control to the durable retry policy. A refused connection falls back to local computation. PostgreSQL controls job identity and publication even if computation repeats. The POST limiter combines an atomic 240-per-minute Redis counter with the existing local sliding window. Outages lose the shared limit.

The test uses isolated random prefixes, expiry and an expired owner's attempted overwrite. A simulated 50 ms renderer ran 50 times without caching and once with Redis in a ten-thread, 50-request run. This is separate from the HTTP benchmark. Provider content remains in the owner-scoped PostgreSQL cache.


## Desktop
The original route uses the same local Redis client, atomic counter and token-checked release script. An owner and topic hash groups concurrent requests. Followers briefly check for committed work then fall back to SQL serialization. Recovery workers compete on a job key before acquiring the authoritative PostgreSQL lock. The 20-second Redis lease can expire during generation. Its expiry alone never permits publication.

Deletion locks out concurrent cache saves through the digest row, removes every indexed version of that owner's topic in SQL and clears associated Redis UUID hints after commit. Previously unprefixed entries are unreachable under the new key format. Hints expire after five minutes and every read rechecks scope and age in SQL. Redis failure leaves the five-per-minute local limiter and database protections active. Distributed quotas degrade to process-local quotas.
