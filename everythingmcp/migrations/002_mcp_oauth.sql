CREATE TABLE IF NOT EXISTS mcp_clients (
  id TEXT PRIMARY KEY,
  encrypted_metadata BLOB NOT NULL,
  created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS mcp_consent (
  digest TEXT PRIMARY KEY,
  client_id TEXT NOT NULL REFERENCES mcp_clients(id),
  params TEXT NOT NULL,
  expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS mcp_codes (
  digest TEXT PRIMARY KEY,
  client_id TEXT NOT NULL REFERENCES mcp_clients(id),
  grant_id TEXT NOT NULL REFERENCES grants(id),
  params TEXT NOT NULL,
  expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS mcp_tokens (
  digest TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('access','refresh')),
  client_id TEXT NOT NULL REFERENCES mcp_clients(id),
  grant_id TEXT NOT NULL REFERENCES grants(id),
  resource TEXT NOT NULL,
  family TEXT NOT NULL,
  scopes TEXT NOT NULL,
  expires INTEGER NOT NULL,
  consumed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS mcp_tokens_family ON mcp_tokens(family);
PRAGMA user_version=2;
