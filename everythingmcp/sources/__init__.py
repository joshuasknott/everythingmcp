"""Owner-authorized local account connectors with independently encrypted profiles."""
from .core import Account
from .conversations import Mattermost, Matrix
from .databases import MongoDB, MySQL, Postgres, Redis
from .dav import CalDAV, CardDAV
from .learning import Brightspace, Canvas, Moodle
from .local import LocalFiles, SQLite
from .mail import IMAP, IMAPReply
from .research import ArXiv, Crossref, OpenAlex, Zotero
from .services import Airtable, Bitbucket, Discord, WhatsApp, Zendesk, Zoom
from .storage import Box, Dropbox, S3
from .work import Asana, Confluence, Jira, Todoist, Trello

_SOURCES = (IMAP(), IMAPReply(), CalDAV(), CardDAV(),
            LocalFiles(), Dropbox(), Box(), S3(), SQLite(), Postgres(), MySQL(), MongoDB(), Redis(),
            ArXiv(), Crossref(), OpenAlex(), Zotero(), Brightspace(), Canvas(), Moodle(),
            Todoist(), Asana(), Trello(), Jira(), Confluence(), Mattermost(), Matrix(),
            Airtable(), Bitbucket(), Discord(), WhatsApp(), Zendesk(), Zoom())
ADAPTERS = {source.id: Account(source) for source in _SOURCES}


def catalogue():
    return [source.definition() for source in _SOURCES]


def connect(store, request, admin):
    if (not store.local_extensions or store.demo or store.team_policy is not None or not isinstance(request, dict)
            or set(request) != {'provider', 'label', 'settings', 'confirm'} or request['confirm'] is not True):
        raise ValueError('Review and confirm the account on this local live installation.')
    provider, label = request['provider'], request['label']
    if not isinstance(provider, str) or provider not in ADAPTERS or not store.enabled(provider):
        raise ValueError('Choose a supported local connector.')
    if (not isinstance(label, str) or not label.isprintable() or not 1 <= len(label.strip()) <= 100
            or label.strip().startswith(('hitch_', 'emcp_', 'hbridge_'))
            or admin and (label.strip() == admin or len(admin) >= 8 and admin in label)):
        raise ValueError('Choose a short, recognizable account label.')
    adapter = ADAPTERS[provider]
    caps = ['search', 'read']
    if adapter.source.supports_write:
        if not store.live_writes:
            raise ValueError('This installation only allows read access.')
        caps.append('reply')
    identity, credential = adapter.authorize(request['settings'], admin, store, label=label)
    account = store._save_account(provider, label, identity, caps, {'access_token': credential})
    return {'id': account}
