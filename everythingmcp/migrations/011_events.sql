BEGIN IMMEDIATE;

-- The inbox belongs to one independently shared account. Keeping the
-- de-duplication digest separate permits clearing an event without replay.
CREATE TABLE hitch_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    id TEXT UNIQUE NOT NULL,
    dedupe TEXT NOT NULL,
    created INTEGER NOT NULL,
    expires INTEGER NOT NULL,
    pending INTEGER NOT NULL,
    payload BLOB,
    UNIQUE(account,dedupe)
);
CREATE INDEX hitch_event_expiry ON hitch_events(expires);
PRAGMA user_version=11;
COMMIT;
