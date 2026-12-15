"""Bounded declarative input for local manifests and API descriptions."""
import json
import math
import os
from pathlib import Path
import stat

import yaml


class LimitedLoader(yaml.SafeLoader):
    """Reject aliases, duplicate keys, deep nesting and object construction."""
    depth = 0
    count = 0

    def compose_node(self, parent, index):
        self.count += 1
        self.depth += 1
        if self.count > 60_000 or self.depth > 48 or self.check_event(yaml.AliasEvent):
            raise ValueError('Use a smaller document without YAML aliases or deep nesting.')
        try:
            return super().compose_node(parent, index)
        finally:
            self.depth -= 1

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, yaml.MappingNode):
            raise ValueError('Expected an object.')
        pairs = self.construct_pairs(node, deep=deep)
        # Numeric HTTP status codes are common in manually written YAML.
        return _mapping([(str(k) if type(k) is int else k, v) for k,v in pairs])


def _mapping(pairs):
    result = {}
    for key,value in pairs:
        if not isinstance(key,str) or key in result:
            raise ValueError('Use unique text keys.')
        result[key] = value
    return result


def _plain(value, depth=0):
    if depth > 48:
        raise ValueError('Document nesting is too deep.')
    if type(value) in (dict,list):
        for entry in (value.values() if type(value) is dict else value):
            _plain(entry, depth+1)
    elif type(value) not in (str,bool,int,type(None)) and not (type(value) is float and math.isfinite(value)):
        raise ValueError('Use ordinary JSON values.')


def document(text, *, yaml_allowed=True, limit=700_000):
    if not isinstance(text,str) or not text.strip() or len(text.encode('utf8')) > limit:
        raise ValueError('Choose a non-empty document within the size limit.')
    text = text.lstrip('\ufeff').strip()
    try:
        if not yaml_allowed or text.startswith(('{','[')):
            value = json.loads(text, object_pairs_hook=_mapping)
        else:
            value = yaml.load(text, Loader=LimitedLoader)
        _plain(value)
        if not isinstance(value,dict):
            raise ValueError()
        json.dumps(value, ensure_ascii=False).encode('utf8')
        return value
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError, TypeError, UnicodeError):
        raise ValueError('Check the document format. Use one object with unique keys and no aliases or executable tags.') from None


def local_file(value, maximum):
    if (not isinstance(value,str) or not value.isprintable() or len(value)>4096 or not Path(value).is_absolute()
            or value.replace('\\','/').startswith('//') or '..' in Path(value).parts):
        raise ValueError('Choose an absolute local file path without links or network shares.')
    path = Path(value)
    if os.name == 'nt':
        import ctypes
        if ':' in value[len(path.anchor):] or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2,3,6):
            raise ValueError('Choose an ordinary file on a local drive.')
    try:
        if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
            raise ValueError('Choose a regular file without links or junctions.')
        before = path.stat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > maximum:
            raise ValueError('Choose a regular file within the size limit.')
        with path.open('rb') as f:
            if not os.path.samestat(before, os.fstat(f.fileno())):
                raise ValueError('The selected file changed. Select it again.')
            data = f.read(maximum + 1)
        if len(data) != before.st_size:
            raise ValueError('The file changed during inspection.')
        return data
    except OSError:
        raise ValueError('Cannot read this local file. Check the path and file permissions.') from None
