BEGIN IMMEDIATE;

-- Existing accounts keep the installation default. A named application
-- becomes pinned during the original provider consent, before any sharing.
CREATE TABLE hitch_oauth_apps (
    id TEXT PRIMARY KEY,
    family TEXT NOT NULL,
    label TEXT NOT NULL COLLATE NOCASE,
    credentials BLOB NOT NULL,
    UNIQUE(family, label)
);
CREATE TABLE hitch_oauth_links (
    account TEXT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    application TEXT NOT NULL REFERENCES hitch_oauth_apps(id) ON DELETE RESTRICT
);
CREATE INDEX hitch_oauth_by_app ON hitch_oauth_links(application);
PRAGMA user_version=9;
COMMIT;
