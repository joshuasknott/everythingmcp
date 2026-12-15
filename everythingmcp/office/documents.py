"""Bounded text projection of OOXML. Ignore macros, relationships to the web and embedded files."""
from io import BytesIO
from pathlib import PurePosixPath
import re
from zipfile import BadZipFile, ZipFile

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


def _order(path):
    return int(re.search(r'(\d+)\.xml$', path)[1])


def _workbook(archive, names):
    shared = []
    if 'xl/sharedStrings.xml' in names:
        for entry in _read(archive, 'xl/sharedStrings.xml'):
            if tag(entry) == 'si':
                shared.append(''.join(part.text or '' for part in entry.iter() if tag(part) == 't'))
    pages = sorted((n for n in names if re.fullmatch(r'xl/worksheets/sheet\d{1,6}\.xml', n)), key=_order)
    if not pages:
        raise ProviderError(_BAD)
    for page in pages:
        yield 'Sheet ' + str(_order(page))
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
            or any(m.file_size > 8_000_000 or m.flag_bits & 1 or '..' in PurePosixPath(m.filename).parts
                   for m in members)):
        raise ProviderError('Office file exceeds read limits. Open the file through the original link.')
    if ext == 'docx':
        yield from _lines(_read(archive, 'word/document.xml'))
    elif ext == 'pptx':
        pages = sorted((n for n in names if re.fullmatch(r'ppt/slides/slide\d{1,6}\.xml', n)), key=_order)
        if not pages:
            raise ProviderError(_BAD)
        for page in pages:
            yield 'Slide ' + str(_order(page))
            yield from _lines(_read(archive, page))
    elif ext == 'xlsx':
        yield from _workbook(archive, names)
    else:
        raise ProviderError(_BAD)


def office_text(data, ext):
    if not data or len(data) > _LIMIT:
        raise ProviderError('This file is empty or over 12 MB. Open it using its original link.')
    try:
        output = []
        size = 0
        with ZipFile(BytesIO(data)) as archive:
            for line in _extract(archive, ext):
                if line.strip():
                    output.append(line)
                    size += len(line) + 1
                    if size > TEXT_LIMIT:
                        break
        return '\n'.join(output)
    except (ValueError, BadZipFile, EOFError, OSError, RuntimeError):
        raise ProviderError(_BAD) from None
