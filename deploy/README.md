# Operator-managed hosting preview

One instance can run on a private server or a cloud VM behind a TLS proxy. The default desktop and CLI modes stay local. This repository provides an operator-run service, with no live hosted subscription, provisioning or billing.

## Team accounts

The service routes each exact HTTPS hostname to an isolated broker with a separate SQLite file, encryption key, owner token, grant set, provider credentials and OAuth state. The process and operator are shared trust boundaries. A server administrator with access to the service secrets can read workspace data. There is no enterprise SSO or tenant isolation at the OS level.

1. Copy [team.example.json](team.example.json) outside the checkout. Choose a unique member ID and HTTPS host for each workspace. Keep those bindings stable. Configure central connector allowlists and maximum grant durations between one hour and 30 days.
2. Provide independent random owner tokens of at least 32 characters and independent Fernet keys in a secret manager. For member alice, the process needs EMCP_ALICE_OWNER and EMCP_ALICE_KEY. Other IDs follow the same uppercase convention. Never reuse member IDs, keys, tokens or data paths for another person. Back up secrets separately from the data.
3. Install the package. Start `python -m everythingmcp.team --config /etc/everythingmcp/team.json --data /var/lib/everythingmcp`. A [systemd service example](everythingmcp.service) is included. Use one process per data directory. Keep the data on a persistent encrypted volume.
4. Configure approved HTTPS hosts on the same machine using the [Caddy](Caddyfile.example) or [nginx](nginx.conf.example) example. Forward only exact hosts to loopback, allow the 20-second owner change requests, suppress sensitive request logging, set edge rate limits and restrict administrative access. Register each provider callback for each approved origin. OAuth app registrations are shared by this service.
5. Check health and test each member in isolation. Use a private test network first. Never expose a demo or an unreviewed deployment publicly.

Team mode allows read-only connections to built-in providers. The same policy applies to manual grants, profiles and OAuth consent. Restart after changing the central config. Active grants outside the new limits are revoked on startup. Removing a member stops routing after restart and retains that person's database. Revoke and disconnect accounts before offboarding. Removing a connector from policy blocks access while leaving encrypted credentials available for explicit disconnection.

## Multi-device use

Open the same approved HTTPS workspace from each device. Each browser unlocks independently and receives authenticated change notifications, with periodic refresh and reconnection. Accounts, grants, profiles, approvals and audit events come from a single broker. Client tokens, open messages, drafts, filters and theme stay on the current device. Offline writes and database replication between desktop installations are unsupported. Never sync a live SQLite file through a shared drive.

The central owner token grants broad control. Limit who has it and issue individual scoped OAuth grants to clients instead. A second device cannot recall data already returned to another one.

## Private proxy verification

The default suite includes real HTTPS on loopback. To exercise the Caddy template too, point EMCP_TEST_CADDY at a trusted local Caddy executable and run the following from the repository root. The second check needs Codex CLI. Both tests generate disposable data and certificates, bind only loopback and leave the operating system trust store unchanged.

~~~powershell
python -m unittest discover -s tests -p test_https.py -v
python scripts/check_codex.py
~~~

The proxy fixture sets the exact host including its test port for active health checks. Replace every example hostname in [Caddyfile.example](Caddyfile.example) when configuring a real service, including the health check header. For [nginx](nginx.conf.example), the strict sign-in limit applies separately from routine authenticated dashboard requests. Test idle refresh, account changes and a revocation on each device before enabling access.
