"""Install only this broker's endpoint in a supported local MCP client."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import tomllib
from urllib.parse import urlsplit

from . import client_files, stdio_client
from .programs import Programs


CLIENTS = {
    "codex": ("Codex CLI", ".codex/config.toml", "codex"),
    "claude": ("Claude Code", ".claude.json", "claude"),
    "cursor": ("Cursor", ".cursor/mcp.json", "cursor"),
    "antigravity": ("Antigravity", ".gemini/config/mcp_config.json", "agy"),
    "devin": ("Devin CLI", ".config/devin/mcp_config.json", "devin"),
}
ALL_CLIENTS = {**CLIENTS, **client_files.EXTRA_CLIENTS}
STDIO_HOSTS = {'claude_desktop', 'windsurf'}
_write_lock = threading.Lock()
_login_lock = threading.Lock()


def _path(client, home):
    if client in client_files.EXTRA_CLIENTS:
        return client_files.extra_path(client, home)
    if client not in CLIENTS:
        raise ValueError("Unsupported AI client")
    if home is None and client == "codex" and os.getenv("CODEX_HOME"):
        return client_files._directory("CODEX_HOME", Path.home()/".codex", home) / "config.toml"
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
    for key, (title, relative, command) in ALL_CLIENTS.items():
        try:
            path = _path(key, home)
            if str(path).startswith(('\\\\', '//')):
                continue
            settings = path.is_file()
            if key in client_files.EXTRA_CLIENTS:
                relative = client_files.display_path(key, path, home)
        except (OSError, ValueError):
            continue
        installed = bool(command and (programs.native(command) is not None or find(command) is not None))
        if key == 'copilot':
            installed |= bool(programs.native('code') or find('code'))
        if key == 'claude_desktop':
            if sys.platform not in ('win32', 'darwin'):
                continue
            installed |= path.parent.is_dir()
        if key in ('copilot', 'vscode', 'windsurf', 'zed', 'claude_desktop') and home is None:
            local = Path(os.getenv('LOCALAPPDATA') or Path.home())
            app = {'copilot': 'Microsoft VS Code', 'vscode': 'Microsoft VS Code',
                   'windsurf': 'Windsurf', 'zed': 'Zed', 'claude_desktop': 'Claude'}[key]
            binary = 'Code' if key in ('copilot', 'vscode') else app
            if sys.platform == 'win32':
                installed |= (local / 'Programs' / app / (binary + '.exe')).is_file()
            elif sys.platform == 'darwin':
                mac_name = 'Visual Studio Code' if binary == 'Code' else app
                installed |= (Path('/Applications') / (mac_name + '.app')).is_dir()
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
                        "installed":installed, "settings":settings, "file":relative,
                        "automatic":key in client_files.EXTRA_CLIENTS,
                        "stdio":key in STDIO_HOSTS and sys.platform in ('win32', 'darwin')})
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


def _stdio(client):
    return client in STDIO_HOSTS and sys.platform in ('win32', 'darwin')


def _http_entry(client, endpoint):
    field = {'antigravity': 'serverUrl', 'windsurf': 'serverUrl', 'gemini': 'httpUrl'}.get(client, 'url')
    entry = {field: endpoint}
    if client in ('claude', 'vscode', 'copilot'):
        entry['type'] = 'http'
    if client == 'opencode':
        entry['type'] = 'remote'
    return entry


def _profile_prefix(client):
    return client.replace('_', '-') + '-'


def _saved_profile(client, endpoint, entry):
    """Only exact Hitch-generated launchers can request the one-click login."""
    if not _stdio(client) or not isinstance(entry, dict):
        return None
    args = entry.get('args')
    if not isinstance(args, list) or not args or not isinstance(args[-1], str):
        return None
    profile = args[-1]
    if (re.fullmatch(_profile_prefix(client) + r'[0-9a-f]{16}', profile)
            and stdio_client.command(endpoint, profile) == entry):
        return profile
    return None


def _edit(client, original, endpoint):
    is_toml = client == 'codex'
    comments = client in client_files.JSONC
    try:
        if is_toml:
            data = tomllib.loads(original)
        else:
            original = original if original.strip() else '{}\n'
            data, view = client_files.parse(original, comments=comments)
    except (json.JSONDecodeError, tomllib.TOMLDecodeError):
        raise ValueError('Existing configuration could not be parsed. Use the manual setup instructions.') from None
    groups = client_files.groups(client, data)
    servers = data
    for key in groups:
        servers = servers.get(key, {})
        if not isinstance(servers, dict):
            raise ValueError('Unsupported configuration format')
    entry = _http_entry(client, endpoint)
    # Keep names that may key the app's OAuth cache, including the old name.
    # Never copy unknown aliases, headers or tool lists into the browser.
    found = []
    for name in ('hitch', 'everythingmcp'):
        if name not in servers:
            continue
        saved = servers[name]
        if _saved_profile(client, endpoint, saved):
            found.append((name, saved))
            continue
        if (not isinstance(saved, dict) or 'command' in saved or
                any(saved.get(k) != v for k, v in entry.items())):
            raise ValueError('A Hitch or EverythingMCP entry already exists. Review the client settings first.')
        found.append((name, saved))
    for name, saved in servers.items():
        if name in ('hitch', 'everythingmcp') or not isinstance(saved, dict):
            continue
        if (endpoint in (saved.get('url'), saved.get('serverUrl'), saved.get('httpUrl'))
                or _saved_profile(client, endpoint, saved)):
            found.append((None, saved))
    if len(found) > 1:
        # Different entries can have different grants. Never pick one for login.
        return None, dict(result='already configured', duplicate=True, server=None, disabled=False)
    if found:
        name, saved = found[0]
        result = dict(result='already configured', server=name,
                      disabled=saved.get('disabled') is True or saved.get('enabled') is False)
        if name and _saved_profile(client, endpoint, saved):
            result['stdio'] = True
        return None, result
    result = dict(result='configured', server='hitch', disabled=False)
    if _stdio(client):
        # Recreating an entry must never inherit a deleted client's old grant.
        entry = stdio_client.command(endpoint, _profile_prefix(client) + secrets.token_hex(8))
        result['stdio'] = True
    if is_toml:
        data.setdefault('mcp_servers', {})['hitch'] = entry
        candidate = original + '\n[mcp_servers.hitch]\nurl = ' + json.dumps(endpoint) + '\n'
        if tomllib.loads(candidate) != data:
            raise ValueError('Cannot safely merge the existing client settings')
    else:
        candidate = client_files.insert(original, view, data, groups, entry, comments=comments)
    return candidate, result


def read_settings(client, home):
    """Read a regular local file, never linked directories or special devices."""
    path = _path(client, home)
    if (not path.is_absolute() or '..' in path.parts or str(path).startswith(('\\\\', '//')) or
            any(p.is_symlink() or p.is_junction() for p in (*reversed(path.parents), path))):
        raise ValueError('Use manual setup for a linked configuration')
    if client == 'opencode' and path.with_suffix('.json').exists() and path.with_suffix('.jsonc').exists():
        raise ValueError('Two OpenCode settings files found. Choose one using manual setup.')
    if not path.exists():
        return path, None
    meta = path.stat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_size > 4_000_000 or meta.st_nlink > 1:
        raise ValueError('Unexpected client configuration. Use manual setup.')
    with path.open('rb') as file:
        content = file.read(4_000_001)
        if len(content) > 4_000_000 or not os.path.samestat(meta, os.fstat(file.fileno())):
            raise ValueError('Client settings changed. Try again.')
    return path, content


def stdio_login(client, endpoint, *, home=None):
    if not _stdio(client):
        raise ValueError('Check this app in Hitch first.')
    if not _login_lock.acquire(blocking=False):
        raise ValueError('A sign-in is already open. Finish it in your browser.')
    try:
        _, content, _, info = _prepare(client, endpoint, home)
        if not info.get('stdio') or not content:
            raise ValueError('Configure this app in Hitch first.')
        data, _ = client_files.parse(content.decode('utf-8-sig'))
        profile = _saved_profile(client, endpoint, data.get('mcpServers', {}).get(info['server']))
        if not profile:
            raise ValueError('Check the stored launcher before signing in.')
        return stdio_client.stdio_auth.sign_in(endpoint, profile)
    finally:
        _login_lock.release()


def _prepare(client, endpoint, home):
    url = urlsplit(endpoint)
    if url.hostname != "127.0.0.1" or endpoint != f"http://127.0.0.1:{url.port}/mcp" or not url.port:
        raise ValueError("Automatic configuration is only available on loopback")
    try:
        if client == 'claude_desktop' and not _stdio(client):
            raise ValueError('Claude Desktop setup is available on Windows and macOS.')
        path, original = read_settings(client, home)
        if client == "devin":
            # Older versions keep MCP entries in config.json. Let the CLI
            # migrate those first so the dedicated file cannot shadow them.
            previous = path.with_name("config.json")
            if previous.is_symlink() or (previous.exists() and (not previous.is_file()
                    or previous.stat().st_size > 4_000_000
                    or '"mcpServers"' in previous.read_text(encoding="utf-8-sig"))):
                raise ValueError("Open Devin CLI to migrate its existing MCP entries, then retry or use manual setup.")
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
            'mcp_oauth_callback_port' in data or data.get('profile')):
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
            encoding = 'utf-8-sig' if (original or b'').startswith(b'\xef\xbb\xbf') else 'utf-8'
            tmp.write(updated.encode(encoding))
        try:
            if original is None:
                os.link(stage, path)
            else:
                if read_settings(client, home) != (path, original):
                    raise ValueError("Client configuration changed. Close the client and retry.")
                os.replace(stage, path)
        finally:
            stage.unlink(missing_ok=True)
        return result
