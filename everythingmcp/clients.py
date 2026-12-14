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
}
_write_lock = threading.Lock()


def _path(client, home):
    if client not in CLIENTS:
        raise ValueError("Unsupported AI client")
    if home is None and client == "codex" and os.getenv("CODEX_HOME"):
        return Path(os.environ["CODEX_HOME"]).resolve() / "config.toml"
    return (home or Path.home()) / CLIENTS[client][1]


def discover(home=None):
    results = []
    for key, (title, relative, command) in CLIENTS.items():
        path = _path(key, home)
        installed = path.is_file() or shutil.which(command) is not None
        if key == "antigravity" and home is None and os.getenv("LOCALAPPDATA"):
            installed |= (Path(os.environ["LOCALAPPDATA"])/"agy/bin/agy.exe").is_file()
        if key in ("cursor", "antigravity"):
            installed |= any(p.is_file() for p in (
                Path(os.getenv("LOCALAPPDATA") or Path.home())/"Programs"/key/(title + ".exe"),
                Path("/Applications")/(title + ".app")/"Contents"/"Info.plist",
            ))
        results.append({"id":key, "name":title, "detected":installed, "file":relative})
    return results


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
    found = False
    for name in ('hitch', 'everythingmcp'):
        if name not in servers:
            continue
        saved = servers[name]
        if (not isinstance(saved, dict) or 'command' in saved or
                any(saved.get(k) != v for k, v in entry.items())):
            raise ValueError("A Hitch or EverythingMCP entry already exists. Review the client settings first.")
        found = True
    if found:
        return None
    servers["hitch"] = entry
    if is_toml:
        candidate = original + '\n[mcp_servers.hitch]\nurl = ' + json.dumps(endpoint) + '\n'
        if tomllib.loads(candidate) != data:
            raise ValueError("Cannot safely merge the existing client settings")
        return candidate
    return json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def configure(client, endpoint, *, home=None):
    url = urlsplit(endpoint)
    if url.hostname != "127.0.0.1" or endpoint != f"http://127.0.0.1:{url.port}/mcp" or not url.port:
        raise ValueError("Automatic configuration is only available on loopback")
    path = _path(client, home)
    with _write_lock:
        if path.is_symlink() or any(p.is_symlink() or p.is_junction() for p in path.parents):
            raise ValueError("Use manual setup for a linked configuration")
        if path.exists() and (not stat.S_ISREG(path.stat().st_mode) or path.stat().st_size > 4_000_000):
            raise ValueError("Unexpected client configuration. Use manual setup.")
        original = path.read_bytes() if path.exists() else None
        updated = _edit(client, (original or b'').decode("utf-8-sig"), endpoint)
        if updated is None:
            return {"result":"already configured"}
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
        return {"result":"configured"}
