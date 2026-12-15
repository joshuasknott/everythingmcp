# Add a server or agent from a public registry

1. Unlock the local Hitch owner window. Open **Tools → MCP registry** or **Agents → ACP registry**. Opening the window makes no external request.
2. Enter a public project name and choose **Search registry**. For the [MCP Registry](https://modelcontextprotocol.io/registry/about), Hitch sends the search term and, when you select **Show more**, the registry page cursor. For the [ACP Registry](https://agentclientprotocol.com/get-started/registry), Hitch fetches the stable public index and filters it locally. Keep secrets, customer names and private identifiers out of the search field.
3. Expand a listing. Check its ID, publisher, release, repository, endpoint or exact command and arguments against the publisher’s own instructions. These are publisher claims. A listing alone cannot establish trust. Hitch sends no account data, keys or local paths to the registry and fetches no icons or linked files.
4. Choose **Review server** or **Review package**. This opens an editable draft. Go back to the results to discard it. Complete required authentication and environment settings yourself. The draft includes no registry-supplied credentials, environment values, script snippets or working folder.
5. Choose **Review connection**. A confirmed MCP connection contacts the server or launches the package to discover tools. Saving an ACP profile alone does not start it. **Check agent**, **Check connection** or a delegated task can launch the agent after confirmation or within the access you granted.
6. All new connections start private. Review the available tools or model choices before sharing with an app.

## Supported setup paths

- **Streamable HTTP** requires a public HTTPS URL. Hitch checks public DNS resolution and keeps the TLS hostname when connecting. No embedded credentials, redirects, URL templates or query strings. If a server requires an unsupported custom header, use another integration.
- **npm** requires Node.js with npm. Hitch uses the local [npx](https://docs.npmjs.com/cli/v11/commands/npx/) launcher and an exact package version. On Windows it runs the Node executable with the installed npm launcher script. The command requests the public npm registry, skips install scripts and answers yes to npm’s own installation prompt. Approval in Hitch is the decision to trust the program.
- **PyPI** requires [uvx](https://docs.astral.sh/uv/guides/tools/) and a package exposing a command of the same name. The draft uses an exact version, the public index, no project configuration and no source builds.

The launcher can download code on any launch, particularly with temporary profile folders. Only the top-level version is pinned. Dependencies can change. Some packages need install hooks, source builds, a different command, runtime flags, templates or additional permissions. Inspect those separately. Binary archives, other runtimes, custom package indexes and unpinned releases require manual setup. Hitch never runs code merely to inspect a registry listing.

## Checking the integration

Run `python -m unittest discover -s tests -p "test_public_directories.py" -v` for isolated registry and trust tests and `python -m unittest discover -s tests -p "test_directory_setup.py" -v` for browser tests. Run `python -m scripts.check_public_catalogues --registries` separately for read-only public searches for **codex** and **filesystem**. This check contacts both registries and does not install any package or contact any listed server.
