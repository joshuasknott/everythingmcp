BEGIN IMMEDIATE;
ALTER TABLE grants ADD COLUMN ends_at INTEGER;
ALTER TABLE grants ADD COLUMN restrictions TEXT NOT NULL DEFAULT '{}';
ALTER TABLE grants ADD COLUMN origin TEXT NOT NULL DEFAULT 'legacy';
ALTER TABLE grants ADD COLUMN created_at INTEGER;
CREATE VIEW active_grants AS
  SELECT * FROM grants
  WHERE revoked=0 AND (ends_at IS NULL OR ends_at>unixepoch());
CREATE TABLE profiles (
  name TEXT PRIMARY KEY COLLATE NOCASE,
  settings TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pending_grant ON pending(grant_id, state);
CREATE INDEX IF NOT EXISTS audit_account ON audit(account_id, id);
CREATE TRIGGER grant_created AFTER INSERT ON grants BEGIN
  INSERT INTO audit(grant_id,event,outcome) VALUES(NEW.id,'grant','created');
END;
CREATE TRIGGER grant_revoked AFTER UPDATE OF revoked ON grants
WHEN OLD.revoked=0 AND NEW.revoked=1 BEGIN
  UPDATE pending SET state='cancelled', body='', preview='{}'
    WHERE grant_id=NEW.id AND state='pending';
  INSERT INTO audit(grant_id,event,outcome) VALUES(NEW.id,'grant','revoked');
END;
UPDATE pending SET state='cancelled',body='',preview='{}'
  WHERE grant_id IN (SELECT id FROM grants WHERE revoked=1) AND state='pending';
PRAGMA user_version=3;
COMMIT;
