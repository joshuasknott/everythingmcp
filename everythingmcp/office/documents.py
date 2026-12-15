"""Bounded text projection of OOXML. Ignore macros, relationships to the web and embedded files."""
from io import BytesIO
from pathlib import PurePosixPath
import re
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
import zlib

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from ..provider import ProviderError
from .common import TEXT_LIMIT

_LIMIT = 12_000_000
_BAD = 'Unsupported or damaged Office file. Open it through the original link.'


def tag(node):
    return node.tag.rsplit('}', 1)[-1]


def _read(archive, member):
    try:
        data = archive.read(member)
        return ElementTree.fromstring(data, forbid_dtd=True)
    except (ValueError, DefusedXmlException, ElementTree.ParseError, KeyError, RuntimeError,
            EOFError, OSError, BadZipFile):
        raise ProviderError(_BAD) from None


def _lines(root):
    for para in root.iter():
        if tag(para) == 'p':
            yield ''.join(part.text or '' for part in para.iter() if tag(part) == 't')


def _ordered_parts(archive, *, workbook):
    """Follow display order, never raw ZIP order or filename numbering."""
    if workbook:
        base, manifest, group, item, kind = 'xl','workbook.xml','sheets','sheet','worksheet'
    else:
        base, manifest, group, item, kind = 'ppt','presentation.xml','sldIdLst','sldId','slide'
    ordered = _read(archive, base+'/'+manifest).find('{*}'+group)
    if ordered is None:
        raise ProviderError(_BAD)
    links = {}
    for link in _read(archive,base+'/_rels/'+manifest+'.rels'):
        if tag(link) != 'Relationship':
            continue
        key = link.get('Id')
        if not key or key in links:
            raise ProviderError(_BAD)
        links[key] = link
    seen = set()
    for number,entry in enumerate(ordered.findall('{*}'+item),1):
        if workbook and entry.get('state','visible') != 'visible':
            continue
        # The unqualified id on a slide is numeric. Only the relationship
        # namespace points to its internal XML part.
        references = [ref for attr,ref in entry.attrib.items() if attr.endswith('}id')]
        if len(references)!=1 or references[0] not in links:
            raise ProviderError(_BAD)
        link = links[references[0]]
        target = link.get('Target','')
        relation = link.get('Type','').rsplit('/',1)[-1]
        if workbook and relation in ('chartsheet','dialogsheet','macrosheet'):
            continue
        if relation != kind or link.get('TargetMode','Internal') != 'Internal':
            raise ProviderError(_BAD)
        path = target[1:] if target.startswith('/') else base+'/'+target
        if (not re.fullmatch(base+'/'+kind+r's/[A-Za-z0-9_-]{1,128}\.xml',path)
                or path in seen):
            raise ProviderError(_BAD)
        seen.add(path)
        yield number,entry.get('name',''),path
    if not seen:
        raise ProviderError('No visible worksheet or slide was found. Open the original file.')


def _workbook(archive, names):
    shared = []
    if 'xl/sharedStrings.xml' in names:
        for entry in _read(archive, 'xl/sharedStrings.xml'):
            if tag(entry) == 'si':
                shared.append(''.join(part.text or '' for part in entry.iter() if tag(part) == 't'))
    for number,name,page in _ordered_parts(archive,workbook=True):
        yield 'Sheet ' + str(number) + (' · ' + name if name else '')
        for cell in _read(archive, page).iter():
            if tag(cell) != 'c':
                continue
            text = next((n.text or '' for n in cell if tag(n) == 'v'), '')
            if cell.get('t') == 'inlineStr':
                text = ''.join(n.text or '' for n in cell.iter() if tag(n) == 't')
            if cell.get('t') == 's':
                if not re.fullmatch(r'\d{1,8}', text) or int(text) >= len(shared):
                    raise ProviderError(_BAD)
                text = shared[int(text)]
            if text:
                yield cell.get('r','')[:16] + '\t' + text


def _extract(archive, ext):
    members = archive.infolist()
    names = set(archive.namelist())
    if (len(members) > 2000 or len(members) != len(names)
            or sum(m.file_size for m in members) > 32_000_000
            or any(m.file_size > 8_000_000 or m.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                   or m.flag_bits & 1 or '..' in PurePosixPath(m.filename).parts
                   for m in members)):
        raise ProviderError('Office file exceeds read limits. Open the file through the original link.')
    if ext == 'docx':
        yield from _lines(_read(archive, 'word/document.xml'))
    elif ext == 'pptx':
        for number,_,page in _ordered_parts(archive,workbook=False):
            slide = _read(archive,page)
            if slide.get('show','1') not in ('1','true','on'):
                continue
            yield 'Slide ' + str(number)
            yield from _lines(slide)
    elif ext == 'xlsx':
        yield from _workbook(archive, names)
    else:
        raise ProviderError(_BAD)


def office_text(data, ext):
    if not data or len(data) > _LIMIT:
        raise ProviderError('This file is empty or over 12 MB. Open it using its original link.')
    try:
        output = []
        size = -1
        with ZipFile(BytesIO(data)) as archive:
            for line in _extract(archive, ext):
                if line.strip():
                    # Keep one extra character for the caller's truncation flag.
                    output.append(line[:TEXT_LIMIT-size])
                    size += len(line) + 1
                    if size > TEXT_LIMIT:
                        break
        return '\n'.join(output)[:TEXT_LIMIT+1]
    except (ValueError, BadZipFile, EOFError, OSError, RuntimeError, zlib.error):
        raise ProviderError(_BAD) from None
