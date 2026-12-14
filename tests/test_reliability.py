"""Real local sockets, disconnected providers and concurrent refresh handling."""
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
from everythingmcp.adapters import ADAPTERS
from everythingmcp.provider import api, ProviderError
from everythingmcp.store import Store


class Reliability(unittest.TestCase):
    def test_real_pool_reuses_socket_without_cookies_and_never_retries_dispatched_post(self):
        calls=[]

        class Endpoint(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'

            def log_message(self,*args):
                pass

            def do_GET(self):
                calls.append((self.client_address,self.headers.get('Authorization'),self.headers.get('Cookie')))
                self.send_response(200)
                self.send_header('Content-Length','2')
                self.send_header('Set-Cookie','from-provider=secret')
                self.end_headers()
                self.wfile.write(b'{}')

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                calls.append(('POST',self.path))
                self.close_connection=True
                self.connection.shutdown(socket.SHUT_RDWR)

        with ThreadingHTTPServer(('127.0.0.1',0),Endpoint) as provider:
            worker=threading.Thread(target=provider.serve_forever,daemon=True)
            worker.start()
            try:
                base=f'http://127.0.0.1:{provider.server_port}'
                self.assertEqual(api(base,'/items','account-a'),{})
                self.assertEqual(api(base,'/items','account-b'),{})
                self.assertEqual(calls[0][0],calls[1][0])
                self.assertEqual([c[1:] for c in calls],[('Bearer account-a',None),('Bearer account-b',None)])
                with self.assertRaises(ProviderError):
                    api(base,'/approval','account-b',method='POST',data={'example':True})
                self.assertEqual(calls.count(('POST','/approval')),1)
                self.assertEqual(api(base,'/items','account-b'),{})
                self.assertNotEqual(calls[0][0],calls[-1][0])
            finally:
                provider.shutdown()
                worker.join(3)

    def test_concurrent_calls_share_one_refresh_and_drop_results_on_revocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(str(Path(tmp)/'sample.sqlite'),Fernet.generate_key())
            adapter=ADAPTERS['github']
            with patch.object(adapter,'identity',return_value='demo-user'):
                ident=store.connect('github','test','old',oauth={'access_token':'old','refresh_token':'demo','expires':1})
                row={'provider':'github','identity':'demo-user','id':ident}
                with patch('everythingmcp.oauth.exchange',return_value={'access_token':'fresh',
                          'expires_in':3600,'refresh_token':'new-demo'}) as exchange:
                    barrier=threading.Barrier(8)
                    def read_token(_):
                        barrier.wait(timeout=8)
                        return store._credential(row)
                    with ThreadPoolExecutor(max_workers=8) as pool:
                        self.assertEqual(list(pool.map(read_token,range(8))),['fresh']*8)
                    exchange.assert_called_once()
            grant=store.create_grant('scoped',[ident],['search','read'])
            client=store.auth(grant['token'])
            def revoke_while_provider_is_reading(*_):
                store.revoke(grant['id'])
                return [{'native_id':'project/repo#1','title':'Private','date':'','kind':'issue'}],None
            with patch.object(adapter,'search',side_effect=revoke_while_provider_is_reading):
                result=store.search(client)
                self.assertEqual(result['items'],[])
                self.assertEqual(result['accounts'][0]['status'],'unavailable')
