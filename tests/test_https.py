"""Exercise real TLS with a private test-only certificate and synthetic accounts."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import ipaddress
from pathlib import Path
import os
import socket
import ssl
import subprocess
import tempfile
import time
import unittest

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import httpx

from everythingmcp.store import Store
from http_fixture import LiveServer
import test_mcp_oauth as oauth


def make_tls(root):
    ca_key=ec.generate_private_key(ec.SECP256R1())
    ca_name=x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME,'EverythingMCP disposable CA')])
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME,'EverythingMCP synthetic test')])
    now = datetime.now(timezone.utc)
    ca=(x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
        .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=2))
        .add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),False)
        .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,
            data_encipherment=False,key_agreement=False,key_cert_sign=True,crl_sign=True,
            encipher_only=None,decipher_only=None),True)
        .sign(ca_key,hashes.SHA256()))
    (root/'ca.pem').write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(ca_name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=1))
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),False)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),False)
            .sign(ca_key,hashes.SHA256()))
    cert_path, key_path = root/'cert.pem', root/'key.pem'
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    return {'ssl_certfile':str(cert_path),'ssl_keyfile':str(key_path)}


def local_proxy(stack,root,store,caddy,context,*,owner=oauth.OWNER,observer=None):
    with socket.socket() as reserve:
        reserve.bind(('127.0.0.1',0))
        host = '127.0.0.1:'+str(reserve.getsockname()[1])
    origin='https://'+host
    server=LiveServer(store,owner,origin=origin,observer=observer)
    stack.callback(server.close)
    template=(Path(__file__).parents[1]/'deploy/Caddyfile.example').read_text()
    template=template.replace('mcp.example.com',host).replace('127.0.0.1:8765',server.base.removeprefix('http://'))
    template=template.replace(host+' {','https://'+host+' {\n    bind 127.0.0.1\n    tls cert.pem key.pem')
    config='{\n    admin off\n    auto_https off\n    skip_install_trust\n    persist_config off\n    servers {\n        protocols h1 h2\n    }\n}\n'
    (root/'Caddyfile').write_text(config+template,encoding='utf-8')
    env={k:v for k,v in os.environ.items() if k.upper() in ('PATH','SYSTEMROOT','WINDIR','COMSPEC')}
    env.update({key:str(root) for key in ('HOME','USERPROFILE','APPDATA','LOCALAPPDATA','XDG_CONFIG_HOME','XDG_DATA_HOME')})
    proxy=subprocess.Popen([str(Path(caddy).resolve()),'run','--config','Caddyfile'],
        cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
        stderr=stack.enter_context((root/'proxy.log').open('wb')),
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    def stop():
        if proxy.poll() is None:
            proxy.terminate()
        proxy.wait(timeout=8)
    stack.callback(stop)
    with httpx.Client(verify=context,trust_env=False,timeout=1) as client:
        for _ in range(80):
            if proxy.poll() is not None:
                raise RuntimeError('Caddy startup failed: '+(root/'proxy.log').read_text()[-900:])
            try:
                if client.get(origin+'/healthz').is_success:
                    return origin
            except httpx.ConnectError as exc:
                if 'CERTIFICATE_VERIFY_FAILED' in str(exc):
                    raise
            time.sleep(.1)
    raise RuntimeError('HTTPS proxy did not become healthy')


class SecureTransport(unittest.TestCase):
    def test_https_discovery_consent_tools_refresh_and_revoke(self):
        with ExitStack() as stack:
            root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
            tls=make_tls(root)
            context=ssl.create_default_context(cafile=root/'ca.pem')
            case=oauth.OAuthTests()
            case.store=Store(str(root/'synthetic.sqlite'),Fernet.generate_key())
            case.store.seed()
            caddy=os.getenv('EMCP_TEST_CADDY')
            if caddy:
                case.base=local_proxy(stack,root,case.store,caddy,context)
            else:
                server=LiveServer(case.store,oauth.OWNER,tls=tls)
                stack.callback(server.close)
                case.base=server.base
            case.issuer=case.base+'/'
            case.resource=case.base+'/mcp'
            case.client=stack.enter_context(httpx.Client(base_url=case.base,verify=context,
                follow_redirects=False,trust_env=False,timeout=8))
            manual=case.store.create_grant('Dashboard only',oauth.PERSONAL,['read'])
            self.assertEqual(case.rpc(manual['token'],'server/discover').status_code,401)
            case.test_discovery_and_modern_protocol()
            case.test_refresh_rotates_and_replay_revokes()
            case.test_code_security_and_revocation()
            self.assertEqual(case.client.get('/healthz').headers.get('strict-transport-security'),'max-age=31536000')
