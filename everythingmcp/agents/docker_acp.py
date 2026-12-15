"""Offline ACP in a pinned local Linux image. Never delegate Docker access to the agent."""
import json
import os
import re
import secrets
import subprocess
from tempfile import TemporaryDirectory
import time

from .acp import _Channel, _turn, _BAD_REPLY
from .process import local_env, local_process
from .profiles import AgentError, AgentCancelled

_HOST = 'npipe:////./pipe/docker_engine' if os.name=='nt' else 'unix:///var/run/docker.sock'
_SETUP = 'Check the Docker CLI, local Linux engine and pinned image. Hitch never pulls an image.'
_CLEANUP = 'Could not verify Docker cleanup. Check containers labelled io.withhitch.offline before retrying.'
_LIMITS = [
    '--pull=never','--interactive','--rm','--network=none','--read-only',
    '--user=65534:65534','--cap-drop=ALL','--security-opt=no-new-privileges=true',
    '--pids-limit=128','--cpus=1','--memory=1g','--memory-swap=1g','--ipc=private',
    '--no-healthcheck','--log-driver=none',
    '--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=67108864,mode=1777',
    '--workdir=/tmp','--env=HOME=/tmp','--env=TMPDIR=/tmp'
]


def _verified(description, image):
    identity, user, raw = description.split(' ',2)
    host = json.loads(raw)
    return (identity == image and user == '65534:65534' and host['ReadonlyRootfs']
            and not host['Privileged'] and not host.get('Binds') and not host.get('Mounts')
            and not host.get('VolumesFrom') and not host.get('Devices')
            and set(host['Tmpfs']) == {'/tmp'} and host['NetworkMode']=='none'
            and host['CapDrop'] == ['ALL'] and not host.get('CapAdd')
            and any(s in ('no-new-privileges','no-new-privileges=true') for s in host['SecurityOpt'])
            and host['PidsLimit']==128 and host['Memory']==2**30 and host['NanoCpus']==10**9
            and host['LogConfig']['Type']=='none')


class _Docker:
    def __init__(self, profile, root):
        self.command = profile['command']
        self.args = ['--host',_HOST,'--config',root]
        self.cwd = root
        self.env = local_env(root)
        self.label = 'io.withhitch.offline='+secrets.token_hex(18)
        self.deadline = time.monotonic()+profile['timeout']

    def control(self, *args, cleanup=False):
        remaining = 5 if cleanup else min(10, self.deadline-time.monotonic())
        if remaining <= 0:
            raise AgentError('Docker startup timed out.')
        try:
            result = subprocess.run([self.command,*self.args,*args], cwd=self.cwd, env=self.env,
                timeout=remaining, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        except (OSError, subprocess.TimeoutExpired):
            raise AgentError(_CLEANUP if cleanup else _SETUP) from None
        if result.returncode:
            raise AgentError(_CLEANUP if cleanup else _SETUP)
        return result.stdout.decode('utf-8').strip()

    def image(self, digest):
        details = self.control('image','inspect','--format',
            '{{.Id}} {{.Os}} {{if index .Config "Volumes"}}volumes{{else}}clean{{end}}',digest)
        image, platform, volumes = details.split()
        if (not re.fullmatch('sha256:[0-9a-f]{64}',image) or platform!='linux' or volumes!='clean'
                or digest.startswith('sha256:') and image!=digest):
            raise AgentError('Choose a pinned Linux image without declared volumes.')
        return image

    def cleanup(self):
        # Even a failed create may have made a container. Only address full
        # IDs associated with this single, unpredictable per-turn label.
        for attempt in range(4):
            current = self.control('container','ls','--quiet','--all','--no-trunc',
                                   '--filter','label='+self.label,cleanup=True)
            if not current:
                return
            if attempt==3 or not re.fullmatch('[0-9a-f]{64}',current):
                raise AgentError(_CLEANUP)
            try:
                self.control('container','rm','--force','--volumes',current,cleanup=True)
            except AgentError:
                # Docker may already be auto-removing a stopped container.
                time.sleep(.1)


def docker_call(profile, prompt, emit, cancel):
    """Only the trusted Docker CLI runs on the host. Prompts travel over stdin."""
    try:
        with TemporaryDirectory(prefix='hitch-docker-',ignore_cleanup_errors=True) as root:
            cli = _Docker(profile, root)
            emit('progress','Checking the local offline image')
            image = cli.image(profile['image'])
            if cancel.is_set():
                raise AgentCancelled('Cancelled before container creation')
            try:
                cid = cli.control('container','create','--label',cli.label,*_LIMITS,image)
                if not re.fullmatch('[a-f0-9]{64}',cid):
                    raise AgentError(_SETUP)
                details = cli.control('container','inspect','--format',
                                      '{{.Image}} {{.Config.User}} {{json .HostConfig}}',cid)
                if not _verified(details,image):
                    raise AgentError('Docker did not confirm the required isolation settings.')
                timeout = cli.deadline-time.monotonic()
                if cancel.is_set() or timeout <= 0:
                    raise AgentCancelled('Stopped before container launch')
                args = [*cli.args,'container','start','--attach','--interactive',cid]
                with local_process(cli.command,args,cwd=root,env=cli.env) as proc:
                    channel = _Channel(proc,timeout,emit,cancel)
                    try:
                        result = _turn(channel,dict(profile,auth_method=''),'/tmp',prompt,())
                        if prompt is None:
                            result.update(auth_methods=[])
                        return result
                    finally:
                        channel.closed.set()
            finally:
                cli.cleanup()
    except OSError:
        raise AgentError(_SETUP) from None
    except (AttributeError,KeyError,ValueError,TypeError,RecursionError):
        raise AgentError(_BAD_REPLY) from None
