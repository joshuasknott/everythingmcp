BEGIN IMMEDIATE;

-- Defaults only route new requests. Active tasks already have their own
-- immutable target and model. Changing authority must still retire history,
-- including information derived from a removed account or connection.
DROP TRIGGER hitch_access_changed;
CREATE TRIGGER hitch_access_changed
AFTER UPDATE OF access,accounts,permissions,restrictions,revoked ON grants
WHEN NEW.revoked=1 OR OLD.accounts!=NEW.accounts
  OR OLD.permissions!=NEW.permissions OR OLD.restrictions!=NEW.restrictions
  OR json_remove(OLD.access,'$.default_agent','$.default_model')
     !=json_remove(NEW.access,'$.default_agent','$.default_model')
BEGIN
    DELETE FROM hitch_previews WHERE grant_id=NEW.id;
    DELETE FROM hitch_tasks WHERE grant_id=NEW.id;
    DELETE FROM hitch_receipts WHERE grant_id=NEW.id AND
        (NEW.revoked=1 OR account_id NOT IN (SELECT value FROM json_each(NEW.accounts)));
END;

PRAGMA user_version=7;
COMMIT;
