# Future AWS redeployment

Production is deferred. Development and pull request tests use synthetic data and require no AWS credentials. The current production workflow is designed for an existing host. It does not provision infrastructure.

## Release boundary

The [deployment workflow](../.github/workflows/deploy.yml) accepts only workflow_dispatch. Select main and explicitly confirm the release. The first job checks both conditions and every later job depends on the preceding job succeeding. Production runs are serialized. Neither a push nor a pull request dispatches this workflow. This change takes effect on the default branch only after merge. Never dispatch it as a smoke test.

The [offline checks](../.github/workflows/offline.yml) run automatically on pull requests. They have read-only repository contents permission and use a temporary pgvector service. No production settings belong in the test job.

## Before authorizing a release

1. Reconfirm access, budget, region, account ownership and infrastructure availability. Verify the DNS name in the Caddyfile, domain ownership, TLS, firewall rules for web traffic and restricted SSH access. Check the target host fingerprint independently and configure host verification before use.
2. Prepare the existing EC2 layout with Docker, Compose, Git, sufficient disk and memory for Chromium and the models, and the expected checkout under the deployment user's home directory. Verify a clean main checkout, repository access, GHCR pull access and limited deployment privileges. Check the 1800M service memory limit under realistic load.
3. Review the workflow's package write permission and the EC2_HOST, EC2_USERNAME and EC2_SSH_KEY secrets. Replace stale credentials. Configure POSTGRES_HOST, POSTGRES_PORT, POSTGRES_USER, POSTGRES_PASSWORD and POSTGRES_DB for the approved target. Alembic uses those individual settings. Confirm network reachability and TLS requirements from the migration runner without exposing the database publicly.
4. Keep the host's .env.production outside Git. Check the [settings](../src/ai_newsletter/core/config.py), app origin, OAuth redirect, session secret, provider limits, tracing settings and verified sender. Confirm PostgreSQL supports pgvector. Test backup and restoration on an isolated copy and drain scheduled writers. Review [rollback and reconciliation](OPERATIONS.md).
5. Revalidate the base image and dependency resolution. The base Dockerfile installs from package indexes and fetches browser and model artifacts. A cache hit is not proof that the expected GHCR image still exists. Check the mutable latest tag, registry access and model caches before release. Keep main stable during release because the SSH step pulls main directly. Record the exact commit and image digests, and retain a known-good rollback image.
6. With separate release approval, verify the selected main revision and manual confirmation. The workflow may publish a base image before tests, then runs tests, migrates PostgreSQL and uses SSH to rebuild and restart the application. Verify health, TLS and scheduler ownership afterwards. Reconcile indeterminate mail before any retry.

## Unverified production behavior

Local configuration checks cannot verify AWS account access, host identity, registry publishing, image runtime compatibility, DNS, certificates, production secrets, database connectivity, migration duration, resource limits or live provider delivery. Rehearse those separately on approved infrastructure before relying on this workflow.
