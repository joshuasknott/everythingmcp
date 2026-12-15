"""Install only this broker's endpoint in a supported local MCP client."""
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import threading
import tomllib
from urllib.parse import urlsplit


CLIENTS = {
    "codex": ("Codex CLI", ".codex/config.toml", "codex"),
    "claude": ("Claude Code", ".claude.json", "claude"),
    "cursor": ("Cursor", ".cursor/mcp.json", "cursor"),
    "antigravity": ("Antigravity", ".gemini/config/mcp_config.json", "agy"),
    "devin": ("Devin CLI", ".config/devin/mcp_config.json", "devin"),
}
_write_lock = threading.Lock()


def _path(client, home):
    if client not in CLIENTS:
        raise ValueError("Unsupported AI client")
    if home is None and client == "codex" and os.getenv("CODEX_HOME"):
        return Path(os.environ["CODEX_HOME"]).resolve() / "config.toml"
    if home is None and client == "devin":
        key = "APPDATA" if os.name == "nt" else "XDG_CONFIG_HOME"
        if os.getenv(key) and Path(os.environ[key]).is_absolute():
            return Path(os.environ[key]) / "devin" / "mcp_config.json"
        if os.name == "nt":
            return Path.home() / "AppData/Roaming/devin/mcp_config.json"
    return (home or Path.home()) / CLIENTS[client][1]


def discover(home=None):
    results = []
    for key, (title, relative, command) in CLIENTS.items():
        path = _path(key, home)
        installed = path.is_file() or shutil.which(command) is not None
        if key == "antigravity" and home is None and os.getenv("LOCALAPPDATA"):
            installed |= (Path(os.environ["LOCALAPPDATA"])/"agy/bin/agy.exe").is_file()
        if key == "devin" and home is None:
            if os.name == "nt":
                relative = r"%APPDATA%\devin\mcp_config.json"
                if os.getenv("LOCALAPPDATA"):
                    installed |= (Path(os.environ["LOCALAPPDATA"])/"devin/cli/bin/devin.exe").is_file()
            elif os.getenv("XDG_CONFIG_HOME"):
                relative = "$XDG_CONFIG_HOME/devin/mcp_config.json"
        if key == "codex" and home is None and os.getenv("CODEX_HOME"):
            relative = ("%CODEX_HOME%" if os.name == "nt" else "$CODEX_HOME") + "/config.toml"
        if key in ("cursor", "antigravity"):
            installed |= any(p.is_file() for p in (
                Path(os.getenv("LOCALAPPDATA") or Path.home())/"Programs"/key/(title + ".exe"),
                Path("/Applications")/(title + ".app")/"Contents"/"Info.plist",
            ))
        results.append({"id":key, "name":title, "detected":installed, "file":relative})
    return results


def installed_agents(*, home=None, find=shutil.which):
    """Suggest executable paths without running programs or reading login data."""
    result = {}
    root = home or Path.home()
    node = find('node')
    windows = os.name == 'nt'
    suffix = '.exe' if windows else ''
    for key, command in [('codex','codex-acp'),('claude','claude-agent-acp'),
                         ('antigravity','agy'),('devin','devin')]:
        paths = [root/'.local'/'bin'/(command+suffix)]
        if key == 'antigravity' and windows and home is None and os.getenv('LOCALAPPDATA'):
            paths.append(Path(os.environ['LOCALAPPDATA'])/'agy/bin/agy.exe')
        if key == 'devin' and windows and home is None and os.getenv('LOCALAPPDATA'):
            paths.append(Path(os.environ['LOCALAPPDATA'])/'devin/cli/bin/devin.exe')
        found = find(command + suffix)
        if found:
            paths.insert(0, Path(found))
        path = next((p for p in paths if p.is_absolute() and p.is_file()), None)
        if path:
            # Keep symlink names for installers that select their program by argv[0].
            args = {'antigravity':['acp','--process-per-session','--disable-telemetry'],
                    'devin':['acp','--process-model','in-process']}.get(key, [])
            result[key] = dict(command=str(path), args=args)
        elif key in ('codex','claude') and node and Path(node).is_absolute() and Path(node).is_file():
            folder = Path(node).parent
            roots = [folder/'node_modules', folder.parent/'lib/node_modules']
            if windows and home is None and os.getenv('APPDATA'):
                roots.append(Path(os.environ['APPDATA'])/'npm/node_modules')
            for modules in roots:
                script = modules/'@agentclientprotocol'/command/'dist/index.js'
                if script.is_file():
                    result[key] = dict(command=node, args=[str(script)])
                    break
    return result


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate configuration keys. Resolve them before adding a server.")
    return obj


def _edit(client, original, endpoint):
    is_toml = client == "codex"
    try:
        data = tomllib.loads(original) if is_toml else json.loads(original or "{}", object_pairs_hook=_unique)
    except (json.JSONDecodeError, tomllib.TOMLDecodeError):
        raise ValueError("Existing configuration could not be parsed. Use the manual setup instructions.") from None
    key = "mcp_servers" if is_toml else "mcpServers"
    if not isinstance(data, dict) or not isinstance(data.setdefault(key, {}), dict):
        raise ValueError("Unsupported configuration format")
    servers = data[key]
    entry = {"serverUrl" if client == "antigravity" else "url":endpoint}
    if client == "claude":
        entry["type"] = "http"
    # Reuse the old server key, which can also key the client's OAuth cache.
    # Keep app-specific headers, tool allowlists and disabled flags untouched.
    found = []
    for name in ('hitch', 'everythingmcp'):
        if name not in servers:
            continue
        saved = servers[name]
        if (not isinstance(saved, dict) or 'command' in saved or
                any(saved.get(k) != v for k, v in entry.items())):
            raise ValueError("A Hitch or EverythingMCP entry already exists. Review the client settings first.")
        found.append((name, saved))
    # Avoid duplicating a custom-named entry or copying its private settings
    # into the browser. Only known fixed server names can enter CLI snippets.
    if not found:
        found = [(None, saved) for saved in servers.values()
                 if isinstance(saved, dict) and endpoint in (saved.get('url'), saved.get('serverUrl'))]
    if found:
        name, saved = found[0]
        return None, dict(result='already configured', server=name,
                          disabled=saved.get('disabled') is True or saved.get('enabled') is False)
    servers["hitch"] = entry
    if is_toml:
        candidate = original + '\n[mcp_servers.hitch]\nurl = ' + json.dumps(endpoint) + '\n'
        if tomllib.loads(candidate) != data:
            raise ValueError("Cannot safely merge the existing client settings")
    else:
        candidate = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    return candidate, dict(result='configured', server='hitch', disabled=False)


def configure(client, endpoint, *, home=None):
    url = urlsplit(endpoint)
    if url.hostname != "127.0.0.1" or endpoint != f"http://127.0.0.1:{url.port}/mcp" or not url.port:
        raise ValueError("Automatic configuration is only available on loopback")
    path = _path(client, home)
    with _write_lock:
        if path.is_symlink() or any(p.is_symlink() or p.is_junction() for p in path.parents):
            raise ValueError("Use manual setup for a linked configuration")
        if client == "devin":
            # Older versions keep MCP entries in config.json. Let the CLI
            # migrate those first so the dedicated file cannot shadow them.
            previous = path.with_name("config.json")
            if previous.is_symlink() or (previous.exists() and (not previous.is_file()
                    or previous.stat().st_size > 4_000_000
                    or '"mcpServers"' in previous.read_text(encoding="utf-8-sig"))):
                raise ValueError("Open Devin CLI to migrate its existing MCP entries, then retry or use manual setup.")
        if path.exists() and (not stat.S_ISREG(path.stat().st_mode) or path.stat().st_size > 4_000_000):
            raise ValueError("Unexpected client configuration. Use manual setup.")
        original = path.read_bytes() if path.exists() else None
        updated, result = _edit(client, (original or b'').decode("utf-8-sig"), endpoint)
        if updated is None:
            return result
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            stage = Path(tmp.name)
            tmp.write(updated.encode("utf-8"))
        try:
            if original is None:
                os.link(stage, path)
            else:
                if path.read_bytes() != original:
                    raise ValueError("Client configuration changed. Close the client and retry.")
                os.replace(stage, path)
        finally:
            stage.unlink(missing_ok=True)
        return result
