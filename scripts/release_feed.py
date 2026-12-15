"""Offline release validation. Import the same verifier used by installed Hitch."""
import base64
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import warnings

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
import httpx

from everythingmcp.updates import MAX_PACKAGE, payload, release_version, stage_update, validate_config

ROOT = Path(__file__).resolve().parents[1]
EXTENSIONS = {'win32':'.msi', 'darwin':'.dmg'}


def release_settings(*, required=True, env=None):
    env = os.environ if env is None else env
    base, key = env.get('EMCP_UPDATE_BASE'), env.get('EMCP_UPDATE_PUBLIC_KEY')
    if not required and not base and not key:
        return None
    if not base or not key or base.strip() != base or any(c.isspace() for c in base):
        raise ValueError('Set both EMCP_UPDATE_BASE and EMCP_UPDATE_PUBLIC_KEY for updates')
    settings = {'base':base, 'key':key}
    validate_config(settings)
    return settings


def check_embedded(root, settings):
    config = root / 'lib/everythingmcp/update-feed.json'
    if config.is_symlink() or not config.is_file() or json.loads(config.read_bytes()) != settings:
        raise ValueError('The packaged update URL or public key does not match this release')


def public_key(key):
    return base64.b64encode(key.public_key().public_bytes_raw()).decode('ascii')


def passphrase(prompt):
    # getpass normally falls back to echoed stdin when a terminal is missing.
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        return getpass.getpass(prompt)


def generate_key(path, password):
    if len(password) < 16:
        raise ValueError('Use a passphrase of at least 16 characters')
    if path.resolve().is_relative_to(ROOT):
        raise ValueError('Keep the release key outside the source checkout')
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(password.encode('utf-8')))
    with open(path, 'xb', opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        stream.write(private)
    return public_key(key)


def package_name(platform, version):
    if release_version(version) < (2, 0, 0) or platform not in EXTENSIONS:
        raise ValueError('Choose a supported Hitch platform and version')
    return 'Hitch-' + version + EXTENSIONS[platform]


def sha256(path):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_PACKAGE:
        raise ValueError('Expected a regular, nonempty release package within the update size limit')
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def signed_record(package, version, digest, private_key, settings):
    platform = next((p for p, suffix in EXTENSIONS.items() if package.suffix == suffix), None)
    if package.name != package_name(platform, version) or sha256(package) != digest:
        raise ValueError('Expected the exact package reviewed on the signing host')
    if not isinstance(private_key, Ed25519PrivateKey) or public_key(private_key) != settings['key']:
        raise ValueError('Expected the pinned Ed25519 signing key')
    record = dict(platform=platform, version=version, sha256=digest,
                  size=package.stat().st_size, expires=int(time.time()) + 30*86400)
    record['signature'] = base64.b64encode(private_key.sign(payload(record))).decode('ascii')
    return record


def check_feed(settings, platform, version, expected_digest, *, directory=None, record=None, transport=None):
    """Use an isolated staging folder. A directory selects offline-only replay."""
    validate_config(settings)
    if not re.fullmatch('[a-f0-9]{64}', expected_digest):
        raise ValueError('Provide the lowercase SHA-256 from native release verification')
    name = package_name(platform, version)
    if directory is not None:
        if transport is not None:
            raise ValueError('Offline verification cannot access the network')
        manifest = directory / (platform + '.json')
        if record is None:
            if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 16384:
                raise ValueError('Invalid local manifest')
            document = manifest.read_bytes()
        else:
            document = json.dumps(record).encode()
        package = directory / name
        if sha256(package) != expected_digest:
            raise ValueError('Package digest differs from the verified release')

        def stream_package():
            with package.open('rb') as source:
                while block := source.read(65536):
                    yield block

        def serve(request):
            if request.url == httpx.URL(settings['base'] + platform + '.json'):
                return httpx.Response(200,content=document)
            if request.url == httpx.URL(settings['base'] + name):
                return httpx.Response(200,content=stream_package())
            raise ValueError('Manifest requested an unexpected package')

        transport = httpx.MockTransport(serve)
    with tempfile.TemporaryDirectory(prefix='hitch-feed-') as folder:
        result = stage_update(settings, '0.0.0', folder, system=platform, transport=transport)
        if result is None or result.name != name or sha256(result) != expected_digest:
            raise ValueError('The feed did not stage the expected release')
