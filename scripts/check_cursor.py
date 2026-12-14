"""Check the real Cursor CLI against a disposable broker without a model call."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from everythingmcp import clients
from everythingmcp.store import Store
from http_fixture import LiveServer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=shutil.which("cursor-agent"),
                        help="cursor-agent executable or the Windows dist-package directory")
    path = parser.parse_args().binary
    if path and path.is_dir() and (path / "node.exe").is_file() and (path / "index.js").is_file():
        command = [str(path.resolve() / "node.exe"), str(path.resolve() / "index.js")]
    elif path and path.is_file():
        command = [str(path.resolve())]
    else:
        parser.error("Pass --binary pointing to Cursor Agent or its Windows dist-package")

    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp) / "home"
        workspace = Path(tmp) / "workspace"
        home.mkdir()
        workspace.mkdir()
        env = {k: v for k, v in os.environ.items()
               if k.upper() in ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC")}
        env.update(HOME=str(home), USERPROFILE=str(home), APPDATA=str(home), LOCALAPPDATA=str(home),
                   XDG_CONFIG_HOME=str(home), TMP=tmp, TEMP=tmp, GIT_ALLOW_PROTOCOL="file",
                   NO_COLOR="1", CURSOR_DISABLE_AUTO_UPDATE="1")
        store = Store(str(Path(tmp) / "sample.sqlite"), Fernet.generate_key(), demo=True)
        store.seed()
        statuses = []

        def observe(method, route, status):
            if method == "POST" and route == "/mcp":
                statuses.append(status)

        def check(expected):
            statuses.clear()
            result = subprocess.run([*command, "mcp", "list-tools", "everythingmcp"],
                                    cwd=workspace, env=env, timeout=35, capture_output=True,
                                    encoding="utf-8", errors="replace")
            tools = set(re.findall(r"^- (\w+) \(", result.stdout, re.M))
            if expected:
                if result.returncode or tools != expected or 200 not in statuses:
                    raise RuntimeError("Cursor did not list exactly the permitted tools")
            elif not result.returncode or tools or 401 not in statuses or 200 in statuses:
                raise RuntimeError("Expected Cursor to be denied without an active grant")

        with closing(LiveServer(store, secrets.token_urlsafe(32), observer=observe)) as srv:
            clients.configure("cursor", srv.base + "/mcp", home=home)
            check(set())
            config_path = clients._path("cursor", home)
            config = json.loads(config_path.read_text(encoding="utf-8"))
            grant = store.create_grant("Cursor", ["demo-work-gmail"], ["search", "read"], duration=300)
            try:
                config["mcpServers"]["everythingmcp"]["headers"] = {"Authorization": "Bearer " + grant["token"]}
                config_path.write_text(json.dumps(config), encoding="utf-8")
                check({"accounts", "search", "read"})
            finally:
                store.revoke(grant["id"])
            check(set())
            print("Cursor listed the scoped tools and was denied before approval and after revocation.")


if __name__ == "__main__":
    main()
