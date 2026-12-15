"""Locate supported launchers without starting them or reading their settings."""
import os
from pathlib import Path
import re
import shutil
import sys


def _file(path):
    # The Windows tray can start in an unrelated working directory. Never
    # suggest relative matches, network shares or shell wrappers for launch.
    if not path:
        return False
    path = Path(path)
    try:
        return (path.is_absolute() and not str(path).startswith(('\\\\', '//'))
                and path.is_file())
    except OSError:
        return False


def _windows_nodes(programs):
    """Include unpacked Node installs when Explorer has a stale PATH."""
    yield programs / 'nodejs' / 'node.exe'
    try:
        matches = []
        for directory in programs.glob('node-v*-win-*'):
            version = re.fullmatch(r'node-v(\d{1,4})\.(\d{1,4})\.(\d{1,4})-win-(?:x64|arm64|x86)', directory.name)
            if version:
                matches.append((tuple(map(int, version.groups())), directory / 'node.exe'))
        for _, path in sorted(matches, reverse=True):
            yield path
    except OSError:
        return


class Programs:
    def __init__(self, home=None, find=shutil.which):
        self.find = find
        self.windows = os.name == 'nt'
        self.root = home or Path.home()
        self.bins = [self.root / '.local/bin']
        self.specific = {}
        self.modules = []
        nodes = [find('node')]
        if self.windows:
            local = self.root / 'AppData/Local'
            roaming = self.root / 'AppData/Roaming'
            if home is None:
                local = Path(os.getenv('LOCALAPPDATA') or local)
                roaming = Path(os.getenv('APPDATA') or roaming)
                if os.getenv('ProgramFiles'):
                    nodes.append(Path(os.environ['ProgramFiles']) / 'nodejs/node.exe')
            self.specific = {'agy':[local / 'agy/bin'],
                             'devin':[local / 'devin/cli/bin', local / 'EverythingMCP/agents/devin/bin']}
            self.bins.append(roaming / 'npm')
            self.modules.extend([local / 'EverythingMCP/agents/node_modules', roaming / 'npm/node_modules'])
            nodes.extend(_windows_nodes(local / 'Programs'))
        else:
            self.modules.append(self.root / 'Library/Application Support/EverythingMCP/agents/node_modules'
                                if sys.platform == 'darwin' else self.root / '.local/share/EverythingMCP/agents/node_modules')
            if home is None:
                self.bins.extend([Path('/opt/homebrew/bin'), Path('/usr/local/bin'), Path('/usr/bin')])
            nodes.extend(directory / 'node' for directory in self.bins)
        self.node = None
        for path in nodes:
            if _file(path) and (not self.windows or Path(path).suffix.lower() in ('', '.exe')):
                if self.node is None:
                    self.node = str(path)
                folder = Path(path).parent
                self.modules.extend([folder / 'node_modules', folder.parent / 'lib/node_modules'])
        self.modules = list(dict.fromkeys(self.modules))

    def native(self, name):
        filename = name + ('.exe' if self.windows else '')
        candidates = [self.find(filename), *(folder / filename for folder in self.bins)]
        candidates.extend(folder / filename for folder in self.specific.get(name, ()))
        if name == 'codex' and self.windows:
            # npm launchers can be .cmd files. Use the corresponding packaged
            # native binary only. Never hand a batch file to a shell.
            for modules in self.modules:
                package = modules / '@openai/codex'
                for arch, target in (('x64','x86_64'), ('arm64','aarch64')):
                    native = package / f'node_modules/@openai/codex-win32-{arch}'
                    for parent in (native, package):
                        candidates.append(parent / f'vendor/{target}-pc-windows-msvc/bin/codex.exe')
        for path in candidates:
            if not _file(path):
                continue
            if self.windows:
                if Path(path).suffix.lower() == '.exe':
                    return str(path)
            else:
                return str(path)
        return None

    def adapter(self, name):
        if self.node:
            for modules in self.modules:
                script = modules / '@agentclientprotocol' / name / 'dist/index.js'
                if _file(script):
                    return dict(command=self.node, args=[str(script)])
        return None
