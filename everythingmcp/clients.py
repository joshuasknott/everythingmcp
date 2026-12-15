"""Install only this broker's endpoint in a supported local MCP client."""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import threading
import tomllib
from urllib.parse import urlsplit

from .programs import Programs


CLIENTS = {
    "codex": ("Codex CLI", ".codex/config.toml", "codex"),
    "claude": ("Claude Code", ".claude.json", "claude"),
    "cursor": ("Cursor", ".cursor/mcp.json", "cursor"),
    "antigravity": ("Antigravity", ".gemini/config/mcp_config.json", "agy"),
    "devin": ("Devin CLI", ".config/devin/mcp_config.json", "devin"),
}
_write_lock = threading.Lock()
_login_lock = threading.Lock()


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


def discover(home=None, *, find=shutil.which):
    results = []
    programs = Programs(home, find)
    for key, (title, relative, command) in CLIENTS.items():
        path = _path(key, home)
        settings = path.is_file()
        installed = programs.native(command) is not None or find(command) is not None
        if key in ('codex', 'claude'):
            package = '@openai/codex' if key == 'codex' else '@anthropic-ai/claude-code'
            installed |= any((directory / package / 'package.json').is_file() for directory in programs.modules)
        if key == "devin" and home is None:
            if os.name == "nt":
                relative = r"%APPDATA%\devin\mcp_config.json"
            elif os.getenv("XDG_CONFIG_HOME"):
                relative = "$XDG_CONFIG_HOME/devin/mcp_config.json"
        if key == "codex" and home is None and os.getenv("CODEX_HOME"):
            relative = ("%CODEX_HOME%" if os.name == "nt" else "$CODEX_HOME") + "/config.toml"
        if key in ("cursor", "antigravity") and home is None:
            installed |= any(p.is_file() for p in (
                Path(os.getenv("LOCALAPPDATA") or Path.home())/"Programs"/key/(title + ".exe"),
                Path("/Applications")/(title + ".app")/"Contents"/"Info.plist",
            ))
        results.append({"id":key, "name":title, "detected":installed or settings,
                        "installed":installed, "settings":settings, "file":relative})
    return results


def installed_agents(*, home=None, find=shutil.which):
    """Suggest executable paths without running programs or reading login data."""
    result = {}
    programs = Programs(home, find)
    for key, command in [('codex','codex-acp'),('claude','claude-agent-acp'),
                         ('antigravity','agy'),('devin','devin')]:
        path = programs.native(command)
        if path:
            # Keep symlink names for installers that select their program by argv[0].
            args = {'antigravity':['acp','--process-per-session','--disable-telemetry'],
                    'devin':['acp','--process-model','in-process']}.get(key, [])
            result[key] = dict(command=str(path), args=args)
        elif key in ('codex','claude') and (adapter := programs.adapter(command)):
            result[key] = adapter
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


def _prepare(client, endpoint, home):
    url = urlsplit(endpoint)
    if url.hostname != "127.0.0.1" or endpoint != f"http://127.0.0.1:{url.port}/mcp" or not url.port:
        raise ValueError("Automatic configuration is only available on loopback")
    path = _path(client, home)
    try:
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
    except (OSError, UnicodeError, RecursionError):
        raise ValueError('Cannot read these client settings. Check the file or use manual setup.') from None
    return path, original, updated, result


def check(client, endpoint, *, home=None):
    """The app file never leaves the broker. Installation and login are separate."""
    _, original, updated, result = _prepare(client, endpoint, home)
    if updated is not None:
        return dict(result='missing', server=None, disabled=False)
    if client != 'codex' or result['disabled'] or not result['server']:
        return result
    data = tomllib.loads(original.decode('utf-8-sig'))
    servers = data['mcp_servers']
    name = result['server']
    # Prior auth overrides, private aliases, remote executor settings or a
    # second registration should stay under the control of the Codex user.
    safe = {'url','enabled','disabled','enabled_tools','disabled_tools',
            'startup_timeout_sec','tool_timeout_sec','default_tools_approval_mode','tools'}
    if (set(servers[name]) - safe or 'mcp_oauth_callback_url' in data or
            'mcp_oauth_callback_port' in data or data.get('profile') or
            any(isinstance(entry, dict) and entry.get('url') == endpoint
                for key, entry in servers.items() if key != name)):
        return dict(result, manual=True)
    binary = Programs(home).native('codex')
    if binary and os.access(binary, os.X_OK):
        result['login'] = [binary, 'mcp', 'login', name, '--oauth-client-registration', 'dcr']
    return result


def login(client, endpoint, reviewed):
    """Start one fixed, separately confirmed browser login. Never forward CLI output."""
    if client != 'codex' or not reviewed:
        raise ValueError('Check the Codex endpoint first.')
    if not _login_lock.acquire(blocking=False):
        raise ValueError('A Codex sign-in is already open. Finish it in your browser.')
    try:
        command = check(client, endpoint).get('login')
        if not command or command != reviewed:
            raise ValueError('The Codex setup changed. Check the endpoint again.')
        # The CLI needs its own account home and the desktop browser session.
        # Exclude provider keys, owner credentials, project settings and the
        # broker's working directory. Do not log an authorization URL or code.
        allowed = {'HOME','USERPROFILE','APPDATA','LOCALAPPDATA','CODEX_HOME',
                   'PATH','PATHEXT','SYSTEMROOT','SYSTEMDRIVE','COMSPEC','WINDIR',
                   'TEMP','TMP','TMPDIR','LANG','LC_ALL','DISPLAY','WAYLAND_DISPLAY',
                   'XDG_RUNTIME_DIR','XDG_CONFIG_HOME','XDG_DATA_HOME','DBUS_SESSION_BUS_ADDRESS'}
        env = {k:v for k,v in os.environ.items() if k.upper() in allowed}
        with tempfile.TemporaryDirectory(prefix='hitch-signin-') as cwd:
            result = subprocess.run(command, cwd=cwd, env=env, shell=False, timeout=180,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=(
                                        subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0))
        if result.returncode:
            raise ValueError('Codex did not complete sign-in. Retry or run the command in your terminal.')
        return {'ok':True}
    except subprocess.TimeoutExpired:
        raise ValueError('Sign-in timed out. Start again and confirm the requested access in your browser.') from None
    except OSError:
        raise ValueError('Could not start Codex. Use the command in your terminal.') from None
    finally:
        _login_lock.release()


def configure(client, endpoint, *, home=None):
    with _write_lock:
        path, original, updated, result = _prepare(client, endpoint, home)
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
