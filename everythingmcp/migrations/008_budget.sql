BEGIN IMMEDIATE;

-- Purely additive. A connection participates in routing only by owner choice.
CREATE TABLE hitch_limits (
    id TEXT PRIMARY KEY REFERENCES hitch_connections(id) ON DELETE CASCADE,
    revision TEXT NOT NULL,
    policy TEXT NOT NULL
);
CREATE TABLE hitch_provider_limits (
    provider TEXT PRIMARY KEY,
    revision TEXT NOT NULL,
    ceiling INTEGER
);

-- Only numeric usage and opaque IDs. Revocation, task expiry and connection
-- removal must not restore spent capacity within the current UTC month.
CREATE TABLE hitch_usage (
    task TEXT PRIMARY KEY,
    connection TEXT NOT NULL,
    provider TEXT NOT NULL,
    started INTEGER NOT NULL DEFAULT (unixepoch()),
    input_tokens INTEGER,
    output_tokens INTEGER,
    estimate INTEGER,
    settled INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX hitch_usage_profile ON hitch_usage(connection,started);
CREATE INDEX hitch_usage_provider ON hitch_usage(provider,started);
PRAGMA user_version=8;
COMMIT;
