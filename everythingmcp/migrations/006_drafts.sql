BEGIN IMMEDIATE;

-- A verifier also protects installations with no live provider secrets yet.
CREATE TABLE hitch_key (id INTEGER PRIMARY KEY CHECK(id=1), verifier BLOB NOT NULL);
INSERT INTO hitch_key VALUES (1,hitch_verifier());

-- Preserve outstanding reviews including the original destination. The
-- envelope is bound to the grant, account, native item, action and deadline.
UPDATE pending SET body=hitch_draft(id,grant_id,account_id,native_id,action,expires,body,preview),
                   preview='{}'
WHERE state IN ('pending','processing');
UPDATE pending SET body='',preview='{}' WHERE state NOT IN ('pending','processing');
CREATE TRIGGER hitch_draft_done AFTER UPDATE OF state ON pending
WHEN NEW.state NOT IN ('pending','processing') AND NEW.body!=''
BEGIN
    UPDATE pending SET body='',preview='{}' WHERE id=NEW.id;
END;

PRAGMA user_version=6;
COMMIT;
