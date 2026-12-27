CREATE SCHEMA IF NOT EXISTS demo;
CREATE TABLE IF NOT EXISTS demo.jobs(
 id uuid PRIMARY KEY REFERENCES digests ON DELETE CASCADE,
 owner uuid NOT NULL REFERENCES users ON DELETE CASCADE,
 topic text NOT NULL, state text NOT NULL DEFAULT 'queued',
 tries int NOT NULL DEFAULT 0, token uuid,
 available timestamptz NOT NULL DEFAULT now(), fail_once boolean NOT NULL,
 subscription uuid, slot timestamptz, unique(subscription,slot)
);
CREATE INDEX IF NOT EXISTS due_jobs ON demo.jobs(available) WHERE state IN ('queued','running');
ALTER TABLE demo.jobs ADD COLUMN IF NOT EXISTS traceparent text;
CREATE TABLE IF NOT EXISTS demo.requests(
 owner uuid, key uuid, payload text NOT NULL, job uuid REFERENCES demo.jobs ON DELETE CASCADE, PRIMARY KEY(owner,key)
);
CREATE TABLE IF NOT EXISTS demo.subscriptions(
 job uuid PRIMARY KEY REFERENCES demo.jobs ON DELETE CASCADE, due timestamptz NOT NULL, zone text NOT NULL
);
CREATE TABLE IF NOT EXISTS demo.outbox(
 job uuid PRIMARY KEY REFERENCES demo.jobs ON DELETE CASCADE, recipient text NOT NULL, body text NOT NULL, captured timestamptz
);
CREATE TABLE IF NOT EXISTS demo.heartbeat(id int PRIMARY KEY, seen timestamptz NOT NULL);
