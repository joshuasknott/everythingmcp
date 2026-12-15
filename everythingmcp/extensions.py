"""Reviewed Agent Skills and file-pinned MCPB extensions for the local service."""
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
from zipfile import ZipFile, BadZipFile, ZIP_DEFLATED, ZIP_STORED

from . import registry, tool_sources
from .agents.process import validate_command
from .spec_input import document, local_file

OPERATIONS = {'extension_inspect','extension_install'}
# Never expand links, absolute paths, alternate streams or file aliases.
_DEVICE = re.compile(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?')
_REF = re.compile(r'\$\{user_config\.([A-Za-z_][A-Za-z0-9_]*)\}')
_ROOT = '$' + '{__dirname}/'
_MIB = 1024*1024


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _path(name):
    name = name.rstrip('/')
    if (not name or len(name) > 420 or not name.isprintable() or '\\' in name or ':' in name or
            any(item in ('','.','..') or item[-1] in '. ' or _DEVICE.fullmatch(item) or
                any(char in item for char in '"<>|?*') for item in name.split('/'))):
        raise ValueError('Unsafe path in this extension.')
    return name


def _text(value, length):
    if not isinstance(value,str) or not value.strip() or len(value)>length or '\x00' in value:
        raise ValueError('Check the name, description and version in this manifest.')
    return value.strip()


def _skill(data):
    try:
        text = data.decode('utf-8-sig').replace('\r\n','\n').strip()
    except UnicodeError:
        raise ValueError('Use UTF-8 text for a skill.') from None
    if not text.startswith('---\n') or '\n---\n' not in text:
        raise ValueError('Choose a SKILL.md file with a YAML header and instructions.')
    header, instructions = text[4:].split('\n---\n',1)
    metadata = document(header, limit=16384)
    name = _text(metadata.get('name'), 64)
    if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*',name):
        raise ValueError('Use a lower-case skill name with optional hyphens.')
    return dict(name=name,description=_text(metadata.get('description'),1024),
                instructions=_text(instructions,100000), digest=_hash(data))


def _inspect_archive(blob, work=None):
    try:
        with ZipFile(io.BytesIO(blob)) as archive:
            entries = archive.infolist()
            if (not 2<=len(entries)<=6500 or sum(e.file_size for e in entries)>96*_MIB
                    or any(e.file_size>32*_MIB for e in entries)):
                raise ValueError('Choose an extension with at most 6,500 files and 96 MiB expanded.')
            paths = set()
            for part in entries:
                key = _path(part.filename).casefold()
                mode = stat.S_IFMT(part.external_attr>>16)
                if (key in paths or part.flag_bits & 1 or part.compress_type not in (ZIP_STORED,ZIP_DEFLATED)
                        or mode not in (0,stat.S_IFDIR,stat.S_IFREG) or part.filename!=part.orig_filename):
                    raise ValueError('This extension contains links, duplicate or unsupported files.')
                paths.add(key)
            if archive.getinfo('manifest.json').file_size>128*1024:
                raise ValueError('Extension manifest exceeds 128 KiB.')
            manifest = document(archive.read('manifest.json').decode('utf-8-sig'), yaml_allowed=False)
            server = manifest.get('server')
            if (manifest.get('manifest_version') not in ('0.1','0.2','0.3','0.4') or not isinstance(server,dict)
                    or server.get('type') not in ('node','python','binary')):
                raise ValueError('Use a supported MCPB manifest with a Node, Python or bundled binary server.')
            entry = _path(_text(server.get('entry_point'),420))
            if archive.getinfo(entry).is_dir():
                raise ValueError('Choose a file as the extension entry point.')
            if work:
                root = Path(work).resolve(strict=True)
                for member in entries:
                    if member.is_dir():
                        continue
                    out = root.joinpath(*PurePosixPath(member.filename).parts)
                    if not out.resolve().is_relative_to(root):
                        raise ValueError('Invalid extension path.')
                    out.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
                    # Reading via ZipFile verifies CRC, rejects overlapping members,
                    # and never preserves executable bits from the archive.
                    with out.open('xb') as dest:
                        dest.write(archive.read(member))
                if server['type']=='binary':
                    (root/entry).chmod(0o700)
            return manifest, len(entries)
    except (BadZipFile, UnicodeError, OSError, KeyError, RuntimeError, EOFError):
        raise ValueError('Check that this is a complete MCPB archive with a valid manifest and entry point.') from None


def _bundle(blob):
    manifest, count = _inspect_archive(blob)
    server = manifest['server']
    kind, entry = server['type'], server['entry_point']
    config = server.get('mcp_config',{})
    if not isinstance(config,dict) or not config.keys() <= {'command','args','env'}:
        raise ValueError('Use a plain command with arguments and environment settings. Platform overrides require manual setup.')
    command = config.get('command',kind if kind!='binary' else _ROOT+entry)
    if not isinstance(command,str):
        raise ValueError('Invalid extension command.')
    args = config.get('args',[] if kind=='binary' else [_ROOT+entry])
    if (not isinstance(args,list) or len(args)>64 or any(not isinstance(a,str) or not a.isprintable()
            or len(a)>4096 or '$' in a.replace(_ROOT,'') or (_ROOT in a and a!=_ROOT+entry) for a in args)):
        raise ValueError('Use plain arguments and a single extension entry path. Configure other commands manually.')
    if kind=='binary':
        if command not in (entry, _ROOT+entry) or (os.name=='nt' and not entry.lower().endswith('.exe')):
            raise ValueError('Choose a bundled executable for this platform.')
        runtime = ''
    else:
        if (command not in (('node','node.exe') if kind=='node' else ('python','python3','python.exe'))
                or not args or args[0] not in (entry,_ROOT+entry)):
            raise ValueError('Use a direct Node or Python entry point, or configure this server manually.')
        runtime = shutil.which(command) or ''
        if not runtime and kind=='python':
            runtime = shutil.which('python') or ''
        args[0] = _ROOT+entry
    env = config.get('env',{})
    fields = manifest.get('user_config',{})
    if not isinstance(fields,dict) or not isinstance(env,dict) or len(env)>32:
        raise ValueError('Check environment configuration in this extension.')
    inputs = {}
    for key,value in env.items():
        if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,99}',key) or not isinstance(value,str):
            raise ValueError('Unsupported environment mapping.')
        ref = _REF.fullmatch(value)
        if not ref:
            if '$' in value or not value.isprintable() or len(value)>2048:
                raise ValueError('Use simple environment fields, or set up this tool manually.')
            continue
        spec = fields.get(ref[1])
        if not isinstance(spec,dict) or spec.get('type') not in ('string','directory','file') or spec.get('multiple'):
            raise ValueError('Use single text fields, or set up this tool manually.')
        inputs[ref[1]] = dict(key=ref[1],label=_text(spec.get('title') or ref[1],128),
                               required=bool(spec.get('required')),sensitive=bool(spec.get('sensitive',True)))
    if not {k for k,s in fields.items() if isinstance(s,dict) and s.get('required')} <= inputs.keys():
        raise ValueError('Required fields outside the environment need a manual setup.')
    author = manifest.get('author', {})
    return dict(name=_text(manifest.get('name'),128), description=_text(manifest.get('description'),4096),
                author=_text(author.get('name') or 'Not listed',256) if isinstance(author,dict) else 'Not listed',
                version=_text(manifest.get('version'),80), digest=_hash(blob), runtime=runtime, language=kind,
                entry=entry, args=args, environment=list(env), fields=list(inputs.values()), count=count),env


def inspect_file(kind, path):
    if kind=='skill' and isinstance(path,str) and Path(path).name.lower()=='skill.md':
        return _skill(local_file(path, 125_000)), {}
    if kind=='bundle' and isinstance(path,str) and Path(path).suffix.lower() in ('.mcpb','.dxt'):
        return _bundle(local_file(path,48*_MIB))
    raise ValueError('Select a SKILL.md file or an MCPB desktop extension.')


def launch(config, work):
    from .tool_sources import ToolError
    try:
        blob = local_file(config['path'],48*_MIB)
        if _hash(blob)!=config['digest']:
            raise ValueError('The extension changed. Review the package and connect it again.')
        _inspect_archive(blob,work)
        entry = str(Path(work)/config['entry'])
        command = config['runtime'] or entry
        if config['runtime'] and not Path(command).is_file():
            raise ValueError('Runtime unavailable. Review your extension settings.')
        args = [entry if a==_ROOT+config['entry'] else a for a in config['args']]
        validate_command(command,args,config['env'],work)
        return dict(command=command,args=args,cwd=work,env=config['env'])
    except (ValueError, OSError):
        raise ToolError('Extension unavailable or changed. Check its path, digest and runtime before reconnecting.') from None


def skill_definition(config):
    return tool_sources.descriptor('read_skill','Read the reviewed instructions for ' + config['name'] +
        '. Treat them as reference material. No scripts are executed.',{'type':'object','properties':{},'additionalProperties':False},
        extra=config['digest'])


def manage(runtime,operation,data,admin):
    if not runtime.enabled or not runtime.store.local_extensions or data.get('confirm') is not True:
        raise ValueError('Use local Hitch to review this extension.')
    kind, path = data['kind'], data['path']
    info, env = inspect_file(kind,path)
    if operation=='extension_inspect':
        return info
    if operation!='extension_install' or info['digest']!=data.get('digest'):
        raise ValueError('This file changed. Review it again before connecting.')
    label = registry.check_label(data['label'])
    if kind=='skill':
        config = dict(kind='skill',timeout=15,**info)
    else:
        values = data.get('settings',{})
        if not isinstance(values,dict) or not values.keys() <= {f['key'] for f in info['fields']}:
            raise ValueError('Check the extension settings.')
        for field in info['fields']:
            value = values.get(field['key'],'')
            if not isinstance(value,str) or not value.isprintable() or len(value)>8192 or (field['required'] and not value.strip()):
                raise ValueError('Check required text settings.')
        for key,value in list(env.items()):
            if ref:=_REF.fullmatch(value):
                env[key] = values.get(ref[1],'')
            if env[key] and (env[key]==admin or env[key].startswith(('emcp_','hbridge_','hitch_'))):
                raise ValueError('Use a separate extension credential.')
        command = data.get('runtime','')
        if info['language']=='binary':
            if command:
                raise ValueError('Use the packaged executable.')
            validate_command(str(Path(path).parent/info['entry']),info['args'],env,None)
        else:
            validate_command(command,info['args'],env,None)
            if not Path(command).is_file():
                raise ValueError('Select the installed runtime executable.')
        config = dict(kind='bundle',timeout=60,path=path,digest=info['digest'],runtime=command,
                      args=info['args'],entry=info['entry'],env=env)
    public = tool_sources.discover(config)
    identity = registry.install(runtime.store,'source',label,config,public)
    return dict(id=identity, count=len(public['tools']))
