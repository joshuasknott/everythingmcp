"""Real IMAP and SMTP wire protocols against disposable loopback TLS servers."""
from datetime import datetime, timedelta, timezone
import asyncio
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from ipaddress import ip_address
from pathlib import Path
import re
from socketserver import StreamRequestHandler, ThreadingTCPServer
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
import httpx

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from everythingmcp import sources
from everythingmcp.sources import mail
from everythingmcp.store import Store, Denied, ProviderError
from checkout_lab import sdk
from http_fixture import LiveServer

HOST = '127.0.0.1'


def _tls(folder):
    now = datetime.now(timezone.utc)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, 'localhost')])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address(HOST))]), False)
            .sign(key, hashes.SHA256()))
    path = folder / 'test.pem'
    pem = cert.public_bytes(serialization.Encoding.PEM)
    path.write_bytes(pem + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(path)
    client = ssl.create_default_context(cadata=pem.decode())
    return server, client


def incoming(user='user@example.test', recipient='support@example.test', body='Card rejected', title='Checkout failure'):
    msg = EmailMessage(policy=policy.SMTP)
    msg['To'] = user
    msg['From'] = 'Original <original@example.test>'
    msg['Reply-To'] = recipient
    msg['Subject'] = title
    msg['Message-ID'] = '<issue-1@example.test>'
    msg.set_content(body)
    msg.add_attachment(b'private attachment', maintype='text',subtype='plain',filename='context.txt')
    return msg.as_bytes()


class _TLSHandler(StreamRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        self.request = self.server.context.wrap_socket(self.request, server_side=True)
        super().setup()

    def finish(self):
        try:
            super().finish()
        finally:
            self.request.close()


class _IMAP(_TLSHandler):
    def handle(self):
        server = self.server
        send = self.wfile.write
        send(b'* OK Mail ready\r\n')
        while line := self.rfile.readline():
            tag, command = line.rstrip().split(b' ', 1)
            server.commands.append(command)
            if command == b'CAPABILITY':
                send(b'* CAPABILITY IMAP4rev1 AUTH=PLAIN\r\n')
            elif command.startswith(b'LOGIN '):
                if not command.endswith(b'"test-mail-password"'):
                    send(tag+b' NO invalid login\r\n')
                    continue
            elif command.startswith(b'EXAMINE '):
                send(b'* FLAGS (\\Seen)\r\n* 1 EXISTS\r\n* 0 RECENT\r\n* OK [UIDVALIDITY '+server.epoch+b'] current\r\n')
            elif command.startswith(b'UID SEARCH '):
                literal = re.search(rb'\{([0-9]+)\}$', command)
                if literal:
                    send(b'+ OK\r\n')
                    server.literal = self.rfile.read(int(literal[1]))
                    self.rfile.readline()
                send(b'* SEARCH '+server.matches+b'\r\n')
            elif command.startswith(b'UID FETCH '):
                uids = command.split(b' ')[2].split(b',')
                for index, uid in enumerate(uids, 1):
                    raw = server.message[:mail._MAX_MESSAGE]
                    send(b'* %d FETCH (RFC822.SIZE %d BODY[]<0> {%d}\r\n' % (
                        index,len(server.message),len(raw)) + raw + b' UID '+uid+b')\r\n')
            elif command == b'LOGOUT':
                send(b'* BYE Goodbye\r\n'+tag+b' OK closed\r\n')
                return
            else:
                send(tag+b' BAD unknown command\r\n')
                continue
            send(tag+b' OK done\r\n')


class _SMTP(_TLSHandler):
    def handle(self):
        send = self.wfile.write
        send(b'220 localhost ESMTP\r\n')
        authenticated = False
        recipients = []
        while line := self.rfile.readline():
            verb = line.split(b' ')[0].strip().lower()
            if verb == b'ehlo':
                send(b'250-localhost\r\n250 AUTH PLAIN\r\n')
            elif verb == b'auth':
                import base64
                value = base64.b64decode(line.strip().split()[-1])
                authenticated = value == b'\0user@example.test\0test-smtp-password'
                send(b'235 OK\r\n' if authenticated else b'535 Login failed\r\n')
            elif verb == b'quit':
                send(b'221 Bye\r\n')
                return
            elif not authenticated:
                send(b'530 Authenticate first\r\n')
            elif verb in (b'mail',b'rcpt'):
                recipients.append(line.strip())
                send(b'250 OK\r\n')
            elif verb == b'data':
                send(b'354 Continue\r\n')
                content = bytearray()
                while row := self.rfile.readline():
                    if row == b'.\r\n':
                        break
                    content.extend(row[1:] if row.startswith(b'..') else row)
                self.server.messages.append((recipients, BytesParser(policy=policy.default).parsebytes(bytes(content))))
                send(b'250 OK\r\n')
            else:
                send(b'502 Unexpected command\r\n')


class MailAccounts(unittest.TestCase):
    def listen(self, handler):
        server = ThreadingTCPServer((HOST, 0), handler)
        server.context = self.context
        server.commands = []
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval':.02}, daemon=True)
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        thread.start()
        return server

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.context, client = _tls(root)
        self.enterContext(patch.object(mail, '_tls', return_value=client))
        self.inbox = self.listen(_IMAP)
        self.inbox.message = incoming()
        self.inbox.matches = b'9'
        self.inbox.epoch = b'77'
        self.enterContext(patch.object(mail, '_IMAP_PORT', self.inbox.server_address[1]))
        self.store = Store(root/'test.db', Fernet.generate_key(), live_writes=True)
        self.profile = dict(host=HOST, username='user@example.test',password='test-mail-password')

    def connect(self, provider='imap', **settings):
        request = dict(provider=provider,label='Support',settings={**self.profile,**settings},confirm=True)
        return sources.connect(self.store, request, 'owner-secret')['id']

    def grant(self, *ids, permissions=('search','read')):
        return self.store.auth(self.store.create_grant('App', list(ids), list(permissions))['token'])

    def test_tls_read_only_peek_uid_fingerprint_and_no_write_grant(self):
        account = self.connect()
        grant = self.grant(account)
        with self.assertRaises(ValueError):
            self.store.create_grant('Writer', [account], ['read','reply'])
        result = self.store.search(grant, 'checkout "failure"')
        self.assertEqual(len(result['items']), 1, result['accounts'])
        native = result['items'][0]['native_id']
        self.assertTrue(native.startswith('77:9:'))
        row = self.store.read(grant, account, native)
        self.assertEqual(row['title'], 'Checkout failure')
        self.assertEqual(row['summary'].strip(), 'Card rejected')
        self.assertNotIn('reply_to', row)
        commands = self.inbox.commands
        self.assertIn(b'UID SEARCH TEXT "checkout \\"failure\\""', commands)
        self.assertTrue(any(c.startswith(b'EXAMINE ') for c in commands))
        self.assertTrue(all(b'BODY.PEEK[]' in c for c in commands if c.startswith(b'UID FETCH ')))
        self.inbox.message = incoming(body='Different content')
        with self.assertRaises(ProviderError):
            self.store.read(grant, account, native)
        self.inbox.epoch = b'99'
        self.assertEqual(self.store.search(grant)['accounts'][0]['status'], 'unavailable')
        self.assertTrue(all(c.split()[0] in (b'LOGIN',b'CAPABILITY',b'UID',b'EXAMINE',b'LOGOUT') for c in commands))

    def test_text_search_literal_and_per_account_cursor(self):
        self.inbox.matches = b' '.join(str(i).encode() for i in range(1, 18))
        first, second = self.connect(), self.connect(folder='Archive')
        grant = self.grant(first, second)
        page = self.store.search(grant,'Résumé',accounts=[first])
        self.assertEqual(len(page['items']), 15, page['accounts'])
        self.assertEqual(self.inbox.literal,'Résumé'.encode())
        cursor = page['accounts'][0]['cursor']
        self.inbox.matches = b'1 2'
        page = self.store.search(grant,'Résumé',cursors={first:cursor,second:cursor})
        self.assertEqual([a['status'] for a in page['accounts']], ['ok','unavailable'])
        self.assertEqual(len(page['items']), 2)
        self.assertTrue(any(b'UID 1:2 TEXT' in c for c in self.inbox.commands))
        self.assertEqual(self.store.search(grant,'line\r\nbreak')['accounts'][0]['status'], 'unavailable')

    def test_invalid_mailboxes_and_authentication_fail_closed(self):
        for data in (dict(username='user@example.test, second@example.test'),dict(host='imap://example.test'),
                     dict(folder='*'),dict(folder='foo\r\nEXAMINE INBOX'),dict(password='private-wrong')):
            with self.assertRaises((ValueError, ProviderError)) as caught:
                self.connect(**data)
            self.assertNotIn('private-wrong',str(caught.exception))
        self.assertFalse(self.store.accounts())

    def writable(self):
        self.outbox = self.listen(_SMTP)
        self.outbox.messages = []
        self.enterContext(patch.object(mail, '_SMTP_PORT', self.outbox.server_address[1]))
        account = self.connect('imap_smtp', smtp_host=HOST, smtp_password='test-smtp-password')
        return account,self.grant(account,permissions=('search','read','reply'))

    def test_every_smtp_reply_needs_the_exact_approved_target(self):
        account, grant = self.writable()
        result = self.store.search(grant)
        native = result['items'][0]['native_id']
        text = 'Thank you for the report.\n.Bcc: plain body content'
        draft = self.store.propose(grant,account,native,'reply',text)
        proposal = draft['proposal_id']
        self.assertEqual(draft['recipient'],'support@example.test')
        self.assertNotIn('_message_id', draft['item'])
        self.assertEqual(self.outbox.messages, [])
        self.assertEqual(self.store.approve(proposal)['status'],'sent')
        self.assertEqual(len(self.outbox.messages),1)
        envelope, message = self.outbox.messages[0]
        self.assertEqual([value.lower() for value in envelope],
                         [b'mail from:<user@example.test>',b'rcpt to:<support@example.test>'])
        self.assertEqual(message['From'], 'user@example.test')
        self.assertEqual(message['To'], 'support@example.test')
        self.assertEqual(message['In-Reply-To'], '<issue-1@example.test>')
        self.assertEqual(message['Subject'], 'Re: Checkout failure')
        self.assertEqual(message.get_content().strip().replace('\r\n','\n'),text)
        self.assertIsNone(message['Bcc'])
        with self.assertRaises(ValueError):
            self.store.approve(proposal)
        self.assertEqual(len(self.outbox.messages),1)

    def test_changed_content_recipients_unaddressed_headers_and_revocation(self):
        account, grant = self.writable()
        native = self.store.search(grant)['items'][0]['native_id']
        draft = self.store.propose(grant,account,native,'reply','Thanks')
        self.inbox.message = incoming(recipient='other@example.test')
        self.assertNotEqual(self.store.approve(draft['proposal_id'])['status'],'sent')
        for data in [dict(user='different@example.test'),dict(recipient='a@example.test,b@example.test'),
                     dict(recipient='user@example.test'), dict(body='x'*300000)]:
            self.inbox.message = incoming(**data)
            native = self.store.search(grant)['items'][0]['native_id']
            with self.assertRaises(ProviderError):
                self.store.propose(grant,account,native,'reply','Thanks')
        self.inbox.message = incoming()
        native = self.store.search(grant)['items'][0]['native_id']
        draft = self.store.propose(grant,account,native,'reply','Held')
        self.store.revoke(grant['id'])
        with self.assertRaises(Denied):
            self.store.approve(draft['proposal_id'])
        self.assertFalse(self.outbox.messages)

    def test_no_smtp_profile_in_read_only_mode(self):
        self.store.live_writes = False
        with self.assertRaises(ValueError):
            self.connect('imap_smtp', smtp_host=HOST, smtp_password='test-smtp-password')
        self.assertFalse(self.inbox.commands)

    def test_original_mcp_client_gets_the_smtp_receipt(self):
        account, _ = self.writable()
        folder = Path(self.store.path).resolve().parent / 'Help'
        folder.mkdir()
        (folder/'notes.md').write_text('Checkout investigation')
        second = sources.connect(self.store, dict(provider='local_files', label='Help',
            settings={'path':str(folder)}, confirm=True), 'owner-secret')['id']
        first = self.store.create_grant('Main app', [account, second], ['search','read','reply'])
        smaller = self.store.create_grant('Second app', [second], ['search','read'])
        server = LiveServer(self.store, 'owner-secret')
        self.addCleanup(server.close)

        async def run():
            async with sdk(server.base,first['token']) as app, sdk(server.base,smaller['token']) as limited:
                items = (await app('search',query='Checkout'))['items']
                self.assertEqual({i['provider'] for i in items}, {'imap_smtp','local_files'})
                native = next(i['native_id'] for i in items if i['account_id']==account)
                self.assertEqual([a['id'] for a in await limited('accounts')],[second])
                await limited('read', account_id=account, native_id=native, denied=True)
                self.assertNotIn('propose_action', await limited('tools/list'))
                draft = await app('propose_action', account_id=account, native_id=native,
                                  action='reply', body='We are checking the report.')
                proposal = draft['proposal_id']
                held = await app('action_status',proposal_id=proposal)
                self.assertEqual(held['state'],'pending')
                self.assertFalse(self.outbox.messages)
                async with httpx.AsyncClient(base_url=server.base,trust_env=False,
                        headers={'Origin':server.base,'Authorization':'Bearer owner-secret'}) as owner:
                    review = (await owner.post('/api/owner/pending',json={})).raise_for_status().json()
                    self.assertEqual(review[0]['body'],'We are checking the report.')
                    response = await owner.post('/api/owner/approve',json={'id':proposal})
                    self.assertEqual(response.raise_for_status().json()['status'],'sent')
                receipt = await app('action_status',proposal_id=proposal)
                self.assertEqual(receipt['state'],'sent')
                self.assertEqual(receipt['account_id'],account)
                self.assertEqual(len(self.outbox.messages),1)

        asyncio.run(run())
