"""Identity-bound, single-repository issue reads using an existing gh login."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from .provider import ProviderError, query


def executable():
    if os.name == 'nt':
        # Never search the active repository or accept a client-supplied executable.
        choices = [Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'GitHub CLI/gh.exe',
                   Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs/GitHub CLI/gh.exe']
    else:
        choices = [Path(p) for p in ('/usr/local/bin/gh', '/opt/homebrew/bin/gh', '/usr/bin/gh')]
    return next((p for p in choices if p.is_absolute() and p.is_file()), None)


def _get(path):
    binary = executable()
    if not binary:
        raise ProviderError('Install GitHub CLI and sign in with gh auth login.')
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        'SYSTEMROOT', 'WINDIR', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
        'XDG_CONFIG_HOME', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS', 'TMP', 'TEMP'}}
    env.update(GH_PROMPT_DISABLED='1', GH_NO_UPDATE_NOTIFIER='1', GH_NO_EXTENSION_UPDATE_NOTIFIER='1',
               GH_TELEMETRY='off', NO_COLOR='1')
    try:
        with tempfile.TemporaryDirectory(prefix='hitch-gh-') as work:
            result = subprocess.run([str(binary), 'api', '--hostname', 'github.com', '--method', 'GET', path],
                                    env=env, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=18,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if not result.returncode and len(result.stdout) <= 5_000_000:
            value = json.loads(result.stdout)
            if isinstance(value, dict):
                return value
    except (subprocess.SubprocessError, OSError, ValueError):
        pass
    raise ProviderError('GitHub CLI could not read the requested data. Check your login and repository.')


def _identity():
    who = _get('/user')
    if type(who.get('id')) is not int or not isinstance(who.get('login'), str) or not who['login']:
        raise ProviderError('Unable to verify the active GitHub identity.')
    return str(who['id']) + ' / ' + who['login']


@dataclass(frozen=True)
class Repository:
    repo: str
    identity: str

    def __post_init__(self):
        if (not isinstance(self.repo, str) or not re.fullmatch(r'[a-z0-9-]{1,100}/[a-z0-9_.-]{1,100}', self.repo)
                or self.repo.split('/')[1] in ('.', '..')):
            raise ValueError('Enter a repository in owner/repository format.')

    @classmethod
    def connect(cls, name):
        if not isinstance(name, str):
            raise ValueError('Choose a GitHub repository.')
        repo = cls(name.strip().lower(), '')
        result = cls(repo.repo, _identity())
        info = _get('/repos/' + repo.repo)
        if info.get('full_name', '').lower() != repo.repo:
            raise ProviderError('Repository identity changed. Check its current name.')
        result.check()
        return result

    def check(self):
        if self.identity != _identity():
            raise ProviderError('The active GitHub account changed. Switch back or reconnect.')
        return self.identity

    def search(self, q, page):
        # Always impose the repository restriction, even for unrestricted app grants.
        tokens = re.findall(r'(?i)(?:^|\s)repo:(\S+)', q)
        if any(t.strip('"').lower() != self.repo for t in tokens):
            raise ProviderError('This GitHub CLI connection is limited to one repository.')
        self.check()
        q = re.sub(r'(?i)(?:^|\s)repo:\S+', '', q).strip() or 'is:open'
        result = _get('/search/issues' + query(dict(q=q+' repo:'+self.repo, per_page=15, page=page,
                                                     sort='updated', order='desc')))
        self.check()
        expected = 'https://api.github.com/repos/' + self.repo
        if any(item['repository_url'].lower() != expected for item in result['items']):
            raise ProviderError('GitHub returned a result outside the selected repository.')
        return result

    def read(self, path):
        if not re.fullmatch('/repos/'+re.escape(self.repo)+r'/issues/[1-9][0-9]*', path.lower()):
            raise ProviderError('This issue is outside the selected repository.')
        self.check()
        item = _get(path)
        self.check()
        if item.get('url', '').lower() != 'https://api.github.com'+path.lower():
            raise ProviderError('GitHub returned an unexpected issue.')
        return item
