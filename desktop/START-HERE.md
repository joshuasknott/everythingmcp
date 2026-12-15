# Start with Hitch

Hitch gives your current app one connection to the accounts, agents and tools you choose. These are **unsigned development builds**. Use the build for your platform and verify the source revision and hashes in `BUILD.txt` and `SHA256SUMS`. An accompanying checksum checks the download for changes. It does not establish publisher identity.

**Already using EverythingMCP?** Back up your original installation and encryption key before upgrading. Quit any running instance. Keep your existing client entry. See the [upgrade and recovery guide](https://github.com/joshuasknott/everythingmcp/blob/main/docs/operations.md).

## Try it with sample data

- **Windows.** Install the per-user MSI. In PowerShell run `& "$env:LOCALAPPDATA\Programs\EverythingMCP\Hitch.exe" --demo`.
- **macOS.** If your device permits unsigned software, move Hitch to Applications, then run `/Applications/Hitch.app/Contents/MacOS/Hitch --demo` in Terminal.
- **Python.** Use a private working directory and a Python 3.12 or 3.13 virtual environment. Run `python -m pip install ./everythingmcp-2.0.0-py3-none-any.whl` and `hitch --demo`. Choose a private owner token of 24 characters or more. Keep the terminal open. The CLI saves demo state separately from live data.

Open [local settings](http://127.0.0.1:8765/) and unlock. On desktop choose **Copy owner token** in the Hitch menu. Keep this token out of your AI app. The desktop demo is temporary.

1. In **Agents**, select **Set up checkout demo** and confirm. In **Connect app**, review the endpoint and connect your preferred MCP client.
2. When authorizing the app, select Work · Support, Work · Operations, University · Store and Work · Engineering. Allow search, read and reply proposals. Keep Personal private. Share the sample agents and browser tool.
3. Use **App access → Edit access** to give Antigravity the browser tool. Choose which connections need a review. Close the settings window and leave Hitch running.
4. Ask the connected app to try this.

> Find checkout failures across my work Gmail and both Outlook inboxes. Match them to work GitHub issues. Show me the excerpts before sharing. After I confirm, ask Devin to investigate, have Antigravity test checkout with the browser tool and ask Claude to compare. Draft a reply from the inbox that received each report. Wait for my review.

Expect three reports matching issue #418. Use **Review approvals** in the tray or open **Activity** if needed. Ask the original app to check the task or draft ID. These accounts, agents, browser results and deliveries are simulated. Your chosen app can still contact its own provider.

[Watch the walkthrough](https://github.com/joshuasknott/everythingmcp/blob/main/marketing/assets/demo.mp4) · [Sign in to real services](https://github.com/joshuasknott/everythingmcp#live-provider-setup) · [Check what was verified](https://github.com/joshuasknott/everythingmcp/blob/main/TEST-RESULTS.md)

For real connections, quit demo mode and start Hitch normally. Account writes are disabled by default. Agent programs and tools run with their own permissions and may incur costs. Review each executable, account, model and tool before sharing it.
