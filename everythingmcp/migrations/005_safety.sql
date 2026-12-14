BEGIN IMMEDIATE;

-- A pre-Hitch grant retains its original tool surface. A newly approved
-- application can check and withdraw only its own write proposals.
ALTER TABLE grants ADD COLUMN receipts INTEGER NOT NULL DEFAULT 0;
UPDATE grants SET receipts=1 WHERE access!='{}';

ALTER TABLE hitch_tasks ADD COLUMN started_at INTEGER;
ALTER TABLE hitch_tasks ADD COLUMN review_until INTEGER;
UPDATE hitch_tasks SET review_until=MIN(expires,created_at+900);
UPDATE hitch_tasks SET request_key=hitch_digest(request_key) WHERE request_key IS NOT NULL;

-- A retired request ID cannot be replayed after an access change. Retain only
-- its digest and expiry. No content, target, result or credentials survive.
CREATE TABLE hitch_retired (
    grant_id TEXT NOT NULL REFERENCES grants(id),
    digest TEXT NOT NULL,
    expires INTEGER NOT NULL,
    PRIMARY KEY (grant_id,digest)
);
CREATE TRIGGER hitch_retire_request BEFORE DELETE ON hitch_tasks
WHEN OLD.request_key IS NOT NULL AND OLD.expires>unixepoch()
BEGIN
    INSERT OR IGNORE INTO hitch_retired VALUES(OLD.grant_id, OLD.request_key, OLD.expires);
END;

PRAGMA user_version=5;
COMMIT;
