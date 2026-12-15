BEGIN IMMEDIATE;

-- Inert, owner-reviewed portable setup entries. Never join them into active
-- accounts, grants or executable connections.
CREATE TABLE hitch_portable (
    id TEXT PRIMARY KEY,
    payload BLOB NOT NULL
);
PRAGMA user_version=10;
COMMIT;
