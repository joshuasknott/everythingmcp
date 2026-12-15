"""Local named OAuth applications. Never disclose their keys to management clients."""
import re
import sqlite3

from cryptography.fernet import InvalidToken

from . import registry
from .provider import ProviderError

OPERATIONS = {'oauth_app_add', 'oauth_app_delete'}
FAMILIES = ('GOOGLE', 'MICROSOFT', 'GITHUB')


def _available(store):
    if not store.local_extensions or store.demo or store.team_policy is not None:
        raise ProviderError('Manage named sign-ins on your local live installation.')


def listing(store):
    _available(store)
    with store.db() as db:
        return [dict(row) for row in db.execute(
            """SELECT a.id,a.family,a.label,count(l.account) AS accounts
                 FROM hitch_oauth_apps a LEFT JOIN hitch_oauth_links l ON l.application=a.id
               GROUP BY a.id ORDER BY a.family,a.label""")]


def lookup(store, app, family):
    _available(store)
    if not isinstance(app, str) or not app or family not in FAMILIES:
        raise ProviderError('Select an OAuth application for this provider.')
    with store.db() as db:
        row = db.execute('SELECT credentials FROM hitch_oauth_apps WHERE id=? AND family=?',
                         (app, family)).fetchone()
    if not row:
        raise ProviderError('The selected OAuth application is unavailable. Choose it again.')
    try:
        saved = registry.open_data(store, 'oauth:' + app, row[0])
        if saved['family'] != family:
            raise ValueError()
        return saved['client_id'], saved['client_secret']
    except (InvalidToken, ValueError, KeyError, TypeError):
        raise ProviderError('Cannot open these sign-in settings. Check your installation key.') from None


def manage(store, operation, data):
    _available(store)
    if data.get('confirm') is not True:
        raise ValueError('Confirm this sign-in change')
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        if operation == 'oauth_app_delete':
            if set(data) != {'confirm', 'id'} or not isinstance(data.get('id'), str):
                raise ValueError('Choose an unused sign-in')
            try:
                changed = db.execute('DELETE FROM hitch_oauth_apps WHERE id=?', (data['id'],)).rowcount
            except sqlite3.IntegrityError:
                raise ValueError('An account still uses this sign-in. Disconnect it first.') from None
            if not changed:
                raise ValueError('Sign-in unavailable')
            return {'ok': True}
        if operation != 'oauth_app_add' or set(data) != {'confirm', 'family', 'label', 'client_id', 'client_secret'}:
            raise ValueError('Enter the sign-in name, client ID and secret')
        family = data['family']
        label = registry.check_label(data['label'])
        if family not in FAMILIES:
            raise ValueError('Select a supported OAuth provider')
        for field in ['client_id', 'client_secret']:
            value = data[field]
            if (not isinstance(value, str) or not re.fullmatch(r'[!-~]{1,4096}', value)
                    or value.startswith(('emcp_', 'hitch_', 'hbridge_'))):
                raise ValueError('Use the application credentials provided by the service')
        if db.execute('SELECT COUNT(*) FROM hitch_oauth_apps').fetchone()[0] >= 128:
            raise ValueError('Remove an unused OAuth application first')
        app = registry.key()
        secret = registry.seal(store, 'oauth:' + app, {k: data[k] for k in ('family','client_id','client_secret')})
        try:
            db.execute('INSERT INTO hitch_oauth_apps VALUES(?,?,?,?)', (app, family, label, secret))
        except sqlite3.IntegrityError:
            raise ValueError('Give this OAuth application a different name') from None
    return {'id': app, 'family': family, 'label': label, 'accounts': 0}
