# Verified on the isolated cloud build

- Python 3.12; MCP Python SDK 1.29.0; Uvicorn 0.52.1; Starlette 1.6.0.
- `python -m unittest discover -s tests -v`: 16 tests discovered, 15 passed, 1 skipped.
- `node --check static/app.js`: passed.
- MCP Python SDK OAuth client registered, discovered the authorization server, completed owner-selective consent and S256 PKCE, exchanged its code, initialized the 2025-11-25 protocol and called search over the actual HTTP MCP endpoint.
- Raw HTTP tests verified 2026-07-28 stateless discovery and tools/list/tools/call, modern metadata and required header matching, unsupported version responses, origin rejection, partial account outages, independent work/personal grants and duplicate native ID isolation.
- OAuth tests verified resource/audience mismatches, wrong redirect and PKCE verifier, wrong client, code reuse, confidential Basic auth, refresh rotation/replay, RFC 7009 revocation, owner revocation, explicit denial, pre-login account identity non-disclosure, simulated HTTPS configuration with Secure and HttpOnly consent cookies, and database migration.
- UI-facing HTTP API tests verified work/personal isolation, partial availability and action approval gating. Browser test source is included. No actual browser execution: no installed Chromium binary, the earlier approved browser installation returned HTTP 403, and the managed Chrome surface could not reach the isolated loopback server (connection refused).
- No upstream provider logins, registered provider applications, real message sends, public deployment, or commercial third-party MCP host tests were attempted. All exercised data was synthetic.

A successful suite is evidence for the specific tested behaviors, not a security certification or claim of full protocol-extension conformance.
