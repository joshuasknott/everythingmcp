# Local skills and desktop extensions

Open **Tools → Add from file** and select the type. Paste an absolute local file path. Hitch reads the requested file on the computer running the broker. Inspection never starts the server. Check the displayed content or publisher, file digest and launch settings. Give the connection a name, then review and confirm. App and agent permissions start empty.

### Skill instructions

Hitch reads the YAML header and Markdown body of an [Agent Skills file](https://agentskills.io/specification). It stores an encrypted copy of the instructions at review time. A shared app can request the exact text through the read_skill tool. Updating the original file does not update the saved copy. To replace a skill, review the new file and grant access again. Only SKILL.md is included. Scripts, adjacent references, embedded permission declarations and local files are never executed or followed.

### MCP desktop extensions

Hitch accepts the direct launch subset of the [MCPB manifest](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md). Use a complete .mcpb or .dxt zip with a root manifest.json, a Node or Python entry script or a bundled executable for this platform. Supply a trusted absolute runtime path when prompted and have dependencies in place. Only single text values in simple user configuration to environment mappings are supported. Platform overrides, shell wrappers, dependency installation, special environment expansion and custom working directories require manual MCP setup.

The publisher field comes from the archive and can be forged. A matching digest verifies the file contents only. Check the source independently. Confirming **Launch and inspect** runs third-party code with the operating system rights of the signed-in user. Granting access later permits tools from that code to run again.

Each launch checks the original file against the saved SHA-256, then extracts it to a fresh working directory. Keep it at the same path. Symlinks, duplicate file names and paths outside the bundle are blocked. Archives are limited to 48 MiB compressed, 96 MiB expanded and 6,500 entries. An update requires fresh review and fresh grants.
