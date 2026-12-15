"""Run explicitly configured local programs without inheriting broker credentials."""
from contextlib import contextmanager, suppress
import os
from pathlib import Path
import re
import signal
import subprocess
from tempfile import TemporaryDirectory


def _path(value, name):
    if (not isinstance(value, (str, Path)) or not 1 <= len(str(value)) <= 4096
            or '\x00' in str(value) or not Path(value).is_absolute()):
        raise ValueError(f'Use an absolute local path for {name}')
    if os.name == 'nt' and str(value).replace('/', '\\').startswith('\\\\'):
        raise ValueError('Network paths are not supported')


def validate_command(command, args, env, cwd):
    """Structural validation. File availability is checked at launch time."""
    _path(command, 'the executable')
    if os.name == 'nt' and Path(command).suffix.lower() not in {'.exe', '.com'}:
        raise ValueError('Choose an executable file. For a script, configure its interpreter and arguments.')
    if cwd is not None and cwd != '':
        _path(cwd, 'the working directory')
    if (not isinstance(args, list) or len(args) > 128
            or any(not isinstance(a, str) or '\x00' in a or len(a) > 8192 for a in args)):
        raise ValueError('Use a list of up to 128 command arguments')
    if (not isinstance(env, dict) or len(env) > 64
            or any(not isinstance(k, str) or not re.fullmatch('[a-zA-Z_][a-zA-Z_0-9]{0,127}', k)
                   or not isinstance(v, str) or '\x00' in v or len(v) > 16384 for k, v in env.items())
            or len({k.upper() for k in env}) != len(env)):
        raise ValueError('Use a mapping of environment variable names to strings')


@contextmanager
def private_folders(prefix='hitch-acp-'):
    """An agent listing its project should never see profile settings or temp files."""
    with TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True) as location:
        folders = [Path(location)/name for name in ('work', 'profile', 'tmp')]
        for folder in folders:
            folder.mkdir(mode=0o700)
        yield tuple(map(str, folders))


def local_env(home, env=None, *, temporary=None):
    """Start with system paths only. Each owner-chosen override is an explicit grant."""
    _path(home, 'the local home directory')
    paths = {'PATHEXT', 'WINDIR', 'SYSTEMROOT', 'SYSTEMDRIVE', 'COMSPEC', 'LANG', 'LC_ALL'}
    result = {k: v for k, v in os.environ.items() if k.upper() in paths}
    # Empty and relative PATH elements can resolve inside the current project.
    result['PATH'] = os.pathsep.join(p for p in os.get_exec_path()
        if Path(p).is_absolute() and not (os.name == 'nt' and p.replace('/', '\\').startswith('\\\\')))
    home = str(home)
    if os.name == 'nt':
        # Some native CLIs resolve known folders from USERPROFILE instead of
        # reading APPDATA. Windows reports "path not found" for an empty home.
        # Keep the original environment paths for already configured profiles.
        data = Path(home)/'AppData'
        if not data.is_symlink() and not data.is_junction():
            for folder in ('Roaming', 'Local'):
                (data/folder).mkdir(parents=True, exist_ok=True)
    result.update(HOME=home, USERPROFILE=home, APPDATA=home, LOCALAPPDATA=home,
                  XDG_CONFIG_HOME=home, XDG_DATA_HOME=home, XDG_CACHE_HOME=home,
                  TEMP=home, TMP=home, TMPDIR=home, PYTHONNOUSERSITE='1', PYTHONUTF8='1',
                  DISABLE_TELEMETRY='1', AGY_DISABLE_AUTO_UPDATE='1',
                  CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1', DISABLE_AUTOUPDATER='1')
    if os.name == 'nt':
        result['NoDefaultCurrentDirectoryInExePath'] = '1'
    result.update(env or {})
    if temporary:
        _path(temporary, 'the temporary folder')
        result.update(TEMP=temporary, TMP=temporary, TMPDIR=temporary)
    return result


def _windows_job(pid):
    # Close the job handle to terminate the entire tree, including grandchildren
    # still holding the protocol pipes after a crashed parent exits.
    import ctypes as c
    from ctypes import wintypes as w

    class _Basic(c.Structure):
        _fields_ = [('process_time', c.c_int64), ('job_time', c.c_int64),
                    ('flags', w.DWORD), ('min_ws', c.c_size_t), ('max_ws', c.c_size_t),
                    ('active_limit', w.DWORD), ('affinity', c.c_size_t),
                    ('priority', w.DWORD), ('scheduling', w.DWORD)]

    class _Extended(c.Structure):
        _fields_ = [('basic', _Basic), ('io', c.c_uint64 * 6), ('limits', c.c_size_t * 4)]

    api = c.WinDLL('kernel32', use_last_error=True)
    api.CreateJobObjectW.argtypes = (c.c_void_p, w.LPCWSTR)
    api.CreateJobObjectW.restype = w.HANDLE
    api.SetInformationJobObject.argtypes = (w.HANDLE, c.c_int, c.c_void_p, w.DWORD)
    api.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
    api.OpenProcess.restype = w.HANDLE
    api.AssignProcessToJobObject.argtypes = (w.HANDLE, w.HANDLE)
    api.CloseHandle.argtypes = (w.HANDLE,)
    job = api.CreateJobObjectW(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    try:
        settings = _Extended()
        # Bound the number of child processes across the Windows job, including
        # browser subprocesses, and terminate them when the broker handle closes.
        settings.basic.flags = 0x2000 | 0x8  # KILL_ON_JOB_CLOSE | ACTIVE_PROCESS
        settings.basic.active_limit = 64
        if not api.SetInformationJobObject(job, 9, c.byref(settings), c.sizeof(settings)):
            raise c.WinError(c.get_last_error())
        process = api.OpenProcess(0x0101, False, pid)  # SET_QUOTA | TERMINATE
        if not process:
            raise c.WinError(c.get_last_error())
        try:
            if not api.AssignProcessToJobObject(job, process):
                raise c.WinError(c.get_last_error())
        finally:
            api.CloseHandle(process)
    except BaseException:
        api.CloseHandle(job)
        raise
    return lambda: api.CloseHandle(job)


@contextmanager
def local_process(command, args, *, cwd, env):
    """Expose binary pipes and reap the owned process group even on cancellation."""
    _path(command, 'the executable')
    _path(cwd, 'the working directory')
    if not Path(command).is_file() or not Path(cwd).is_dir():
        raise FileNotFoundError('Check the configured executable and working directory')
    windows = os.name == 'nt'
    process = subprocess.Popen(
        [str(command), *args], cwd=cwd, env=env, shell=False, close_fds=True,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        start_new_session=not windows, creationflags=subprocess.CREATE_NO_WINDOW if windows else 0,
        umask=-1 if windows else 0o077,
    )
    close_job = None
    try:
        if windows:
            close_job = _windows_job(process.pid)
        yield process
    finally:
        if close_job:
            close_job()
        elif not windows:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        for pipe in (process.stdin, process.stdout):
            with suppress(OSError):
                pipe.close()
