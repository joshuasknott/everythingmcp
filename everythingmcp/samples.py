"""Opt-in demo data. No subprocesses, network or live credentials are used."""
import json

from .provider import item
from . import registry

ACCOUNTS = [
    ('checkout-gmail', 'gmail', 'Work · Support', 'help@shop.example.test'),
    ('checkout-outlook', 'outlook', 'Work · Operations', 'ops@shop.example.test'),
    ('checkout-university', 'outlook', 'University · Store', 'store@uni.example.test'),
    ('checkout-github', 'github', 'Work · Engineering', 'work-dev'),
    ('private-github', 'github', 'Personal · Projects', 'private-dev'),
]
ITEMS = {
    'checkout-gmail': ('Checkout failure on mobile', 'My saved card gives an expired session at checkout.',
                       'jules@example.test'),
    'checkout-outlook': ('Checkout failure since Monday', 'Paying with a saved card failed twice. A new card worked.',
                         'finn@example.test'),
    'checkout-university': ('Checkout failure at the bookshop', 'At checkout I get a 409 with my saved card.',
                            'aria@example.test'),
}
FIXTURES = {
    account: [item('report-7', title, body, f'2026-12-10T10:{i}3:00Z', 'email', sender=sender,
                   reply_to=sender, _containers=['INBOX'], _snippet=body,
                   url=f'https://mail.example.test/{account}/report-7')]
    for i, (account, (title, body, sender)) in enumerate(ITEMS.items())
}
FIXTURES.update({
    'checkout-github': [item('shop/web#418', 'Saved-card checkout returns 409',
                             'Checkout reuses a stale payment session after a card is selected.',
                             '2026-12-10T10:35:00Z', 'issue', sender='riley',
                             url='https://code.example.test/shop/web/issues/418')],
    'private-github': [item('home/site#418', 'Private checkout experiment', 'Excluded from the shared grant.',
                           '2026-12-10T11:00:00Z', 'issue', url='https://code.example.test/home/site/issues/418')],
})
AGENTS = {
    'Devin (demo)': 'Issue shop/web#418 points to a stale payment session on the saved-card path.',
    'Antigravity (demo)': 'The checkout test compares a saved card with a newly entered card.',
    'Claude (demo)': 'The reports match #418. Refresh the session before confirming a saved card. '
                     'Draft reply – Thanks for the report. We identified a problem with saved cards. '
                     'Entering the card again worked in our test. We’ll let you know when a fix is ready.',
}
TOOL = dict(name='test_checkout', description='Simulate a saved-card checkout on a test site.',
            input_schema={'type':'object','properties':{'saved_card':{'type':'boolean'}},
                          'additionalProperties':False})


def setup(store):
    from .adapters import CAPABILITIES
    if not store.demo:
        raise ValueError('Demo mode required')
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        for i, provider, label, identity in ACCOUNTS:
            db.execute('INSERT OR IGNORE INTO accounts VALUES(?,?,?,?,?,?,NULL)',
                       (i, provider, label, identity, 'demo', json.dumps(CAPABILITIES[provider])))
        previous = {r['label'] for r in db.execute('SELECT label FROM hitch_connections')}
    for label in AGENTS.keys() - previous:
        settings = dict(kind='demo', model='sample', models=['sample'], timeout=30, supports_tools=True)
        registry.install(store, 'agent', label, dict(settings, answer=AGENTS[label]), settings)
    if 'Browser (demo)' not in previous:
        registry.install(store, 'source', 'Browser (demo)', dict(kind='demo'), dict(kind='demo', tools=[TOOL]))
    return {'ok':True}


def tool(arguments):
    saved = arguments.get('saved_card', True)
    return dict(text='Simulated checkout – ' + ('409, session expired' if saved else '201, order placed'),
                url='https://shop.example.test/checkout')
