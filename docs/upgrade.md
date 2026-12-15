# Upgrading Hitch 2.1.1 to 3.0

1. Finish or stop outstanding work and review pending sends. Quit Hitch from the tray or menu bar. Stop any CLI broker using the same database. Keep a private copy of the original database and any SQLite sidecars. Retain access to the original key. CLI users should [create and verify a separate backup](operations.md#cli-backup-and-restoration).
2. Install the new build and start it under the same OS account. Use the original [desktop data directory and credential store](../desktop/README.md#existing-installations) or the same CLI database and key paths. Keep each client’s original MCP URL.
3. Opening the database upgrades schema 8 to 11. Before migration the desktop writes and verifies a fresh `backups/upgrade-v8-to-v11-*.emcp-backup`, even if a daily backup already exists. Upgrade copies stay outside the daily rotation. Protect these copies and remove them when no longer needed.
4. Check **App access**, saved models and spending limits. Ask your existing client which accounts and tools it can use. New accounts, inboxes and tools require explicit sharing. Existing OAuth connections keep their original sign-in settings. Additional provider scopes may require separate consent.
5. Check **Activity**. Queued or running tasks interrupted by shutdown require a fresh request. Pending decisions can still expire. For a delivery marked `uncertain_or_failed`, check the original provider before retrying.

## Recovery

Keep the original database intact. Never open a migrated database with an older version. Use a matching pre-upgrade copy for rollback.

- **Desktop.** Choose **Recover a backup copy** or launch the desktop executable with `--recover`. Use the original OS credential store. Recovery writes a separate database and invalidates application grants, pending actions, client OAuth sessions and event signing keys. Follow the [recovery steps](../desktop/README.md#recovery) before reconnecting clients. Issue fresh keys only for senders you still trust.
- **CLI.** Restore to new paths. A full CLI backup includes historical client grants, authorizations and any event signing keys present at backup time. Keep the restored instance isolated while reviewing access. Retire old grants and rotate sender keys before reuse.

A restored copy can omit later spending, revocations and external actions. Reconcile provider usage, local caps and already-delivered messages before resuming paid work or enabling writes.
