BEGIN IMMEDIATE;

-- Never infer a grant from its display name, the accounts it covers, or a
-- previously installed connector. An old grant has no delegation rights.
ALTER TABLE grants ADD COLUMN access TEXT NOT NULL DEFAULT '{}';

CREATE TABLE hitch_connections (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK(role IN ('agent','source')),
    label TEXT NOT NULL COLLATE NOCASE,
    public TEXT NOT NULL,
    config BLOB NOT NULL,
    UNIQUE(role, label)
);

CREATE TABLE hitch_previews (
    id TEXT PRIMARY KEY,
    grant_id TEXT NOT NULL REFERENCES grants(id),
    expires INTEGER NOT NULL,
    data BLOB NOT NULL
);

CREATE TABLE hitch_tasks (
    id TEXT PRIMARY KEY,
    grant_id TEXT NOT NULL REFERENCES grants(id),
    kind TEXT NOT NULL CHECK(kind IN ('tool','agent')),
    target TEXT NOT NULL,
    label TEXT NOT NULL,
    model TEXT NOT NULL,
    parent TEXT,
    state TEXT NOT NULL,
    created_at INTEGER NOT NULL DEFAULT (unixepoch()),
    updated_at INTEGER NOT NULL DEFAULT (unixepoch()),
    expires INTEGER NOT NULL,
    request_key TEXT,
    fingerprint TEXT NOT NULL,
    payload BLOB NOT NULL,
    output BLOB,
    events BLOB,
    UNIQUE(grant_id, request_key)
);
CREATE INDEX hitch_tasks_grant ON hitch_tasks(grant_id, created_at);
CREATE INDEX hitch_tasks_parent ON hitch_tasks(parent);

-- Receipts deliberately contain no message text, mail addresses or tokens.
-- They remain available to the originating grant after routine cleanup.
CREATE TABLE hitch_receipts (
    id TEXT PRIMARY KEY,
    grant_id TEXT NOT NULL REFERENCES grants(id),
    account_id TEXT NOT NULL,
    state TEXT NOT NULL,
    expires INTEGER NOT NULL
);
CREATE TRIGGER hitch_receipt AFTER UPDATE OF state ON pending
WHEN NEW.state NOT IN ('pending','processing') AND
     NEW.grant_id IN (SELECT id FROM active_grants)
BEGIN
    INSERT OR REPLACE INTO hitch_receipts VALUES
        (NEW.id, NEW.grant_id, NEW.account_id, NEW.state, unixepoch()+86400);
END;

-- Retire cached inputs, results and pending delegations on any change of
-- authority. Also covers OAuth replay revocation, expiry cleanup and restore.
CREATE TRIGGER hitch_access_changed AFTER UPDATE OF access,accounts,revoked ON grants
WHEN NEW.revoked=1 OR OLD.access!=NEW.access OR OLD.accounts!=NEW.accounts
BEGIN
    DELETE FROM hitch_previews WHERE grant_id=NEW.id;
    DELETE FROM hitch_tasks WHERE grant_id=NEW.id;
    DELETE FROM hitch_receipts WHERE grant_id=NEW.id AND
        (NEW.revoked=1 OR account_id NOT IN (SELECT value FROM json_each(NEW.accounts)));
END;

PRAGMA user_version=4;
COMMIT;
