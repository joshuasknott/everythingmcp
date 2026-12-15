"""Run only on a disposable Linux runner with the offline ACP fixture and installed Hitch."""
import os
import shutil
import subprocess
import sys
import threading

from everythingmcp.agents import AgentCancelled, probe_profile, run_agent


def main(digest):
    if not __debug__ or os.environ.get('RUNNER_ENVIRONMENT') != 'github-hosted':
        raise SystemExit('Use the Offline ACP workflow on an isolated GitHub runner.')
    docker = shutil.which('docker')
    # This engine contains only the disposable fixture. Keep diagnostics
    # here so broker errors never include raw CLI output or host details.
    run = subprocess.run

    def diagnose(args, **kwargs):
        if args[0] == docker:
            kwargs['stderr'] = subprocess.PIPE
        result = run(args, **kwargs)
        if args[0] == docker and result.returncode:
            print(args, result.stderr.decode())
        elif args[0] == docker and 'inspect' in args:
            print(result.stdout.decode())
        return result

    subprocess.run = diagnose
    profile = dict(kind='docker_acp',command=docker,image=digest,timeout=20)
    os.environ['HITCH_TEST_SECRET'] = 'do-not-forward'
    os.environ['DOCKER_HOST'] = 'tcp://example.invalid:1'

    def empty():
        live = subprocess.check_output([docker,'--host','unix:///var/run/docker.sock',
            'container','ls','--quiet','--all','--filter','label=io.withhitch.offline'])
        assert not live.strip(), 'Fixture container still present'

    empty()
    probe = probe_profile(profile)
    assert probe['ok'], probe
    empty()
    result = run_agent(profile,'check',emit=lambda *_:None,cancel=threading.Event())
    assert result['text']=='offline reply check'
    empty()
    print('Installed Hitch started the Linux fixture without network, host credentials or shared tools.')
    print('The non-root process verified its temporary home and permissions and returned text over ACP.')
    cancel = threading.Event()

    def stop(kind, detail):
        if 'response characters' in detail:
            cancel.set()

    try:
        run_agent(profile,'wait',emit=stop,cancel=cancel)
    except AgentCancelled:
        assert cancel.is_set()
    else:
        raise AssertionError('Expected cancellation')
    empty()
    print('PASS. Unresponsive ACP process cancelled. No fixture containers remain.')


if __name__=='__main__':
    main(sys.argv[1])
