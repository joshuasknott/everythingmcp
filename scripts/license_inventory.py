"""Collect installed Python component notices for release review, without network access."""
from importlib import metadata
import argparse
import hashlib
from pathlib import Path
import re
import sys
import sysconfig

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


ROOT = Path(__file__).resolve().parents[1]


def dependencies(requirements):
    """Evaluate each dependency marker with the extra requested from its parent."""
    pending = [(req,'') for req in requirements]
    seen = {}
    while pending:
        req, parent_extra = pending.pop()
        if req.marker and not req.marker.evaluate({'extra':parent_extra}):
            continue
        name = canonicalize_name(req.name)
        # A plain dependency may be encountered before the same dependency
        # with an extra. Follow only new edges and emit the component once.
        visited = seen.setdefault(name,set())
        extras = {'', *req.extras} - visited
        if not extras:
            continue
        first = not visited
        visited.update(extras)
        dist = metadata.distribution(req.name)
        pending.extend((Requirement(dep),extra) for dep in dist.requires or () for extra in sorted(extras))
        if first:
            yield name, dist


def inventory():
    requirements = [Requirement(line.strip()) for path in [ROOT/'requirements.txt',ROOT/'desktop/requirements.txt']
                    for line in path.read_text().splitlines() if line.strip() and not line.startswith(('-','#'))]
    for name, dist in dependencies(requirements):
        info = dist.metadata
        description = (info.get('License-Expression') or info.get('License') or '').strip()
        if not description or len(description)>80 or '\n' in description:
            description = ', '.join(c.split(' :: ')[-1] for c in info.get_all('Classifier',[])
                                    if c.startswith('License :: ')) or 'Review metadata'
        files = [f for f in dist.files or () if '.dist-info/' in str(f)
                 and re.match(r'^(?:licen[cs]e|notice|copying|copyright)(?:$|[-._])',f.name,re.I)]
        yield name,dist.version,description,files


def desktop_notices(destination):
    """Bundle available notices without including build paths or environment details."""
    sections = [
        'Hitch | Third-party notices',
        'This file collects available notices for the Python runtime, packages used to build '
        'this distribution and interface assets. Some packages are used only at build time. '
        'Each component retains its own terms.',
    ]
    for path in (ROOT/'static/ui/assets/NOTICES.txt', ROOT/'static/ui/assets/inter-license.txt'):
        sections.append(path.read_text(encoding='utf-8'))
    for folder in (Path(sys.base_prefix), Path(sysconfig.get_path('stdlib'))):
        notice = folder/'LICENSE.txt'
        if notice.is_file():
            sections.append('Python ' + sys.version.split()[0] + '\n\n' + notice.read_text(encoding='utf-8'))
            break
    for name, version, terms, files in sorted(inventory()):
        distribution = metadata.metadata(name)
        header = f'{name} {version} | {terms}\nhttps://pypi.org/project/{name}/{version}/'
        texts = [f.locate().read_bytes().decode('utf-8-sig', errors='replace') for f in files]
        if not texts and len(distribution.get('License', '')) > 80:
            texts = [distribution['License']]
        sections.append('\n\n'.join([header, *dict.fromkeys(texts)]))
    destination.write_text(('\n\n'+'-'*72+'\n\n').join(sections), encoding='utf-8', newline='\n')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    folder=p.parse_args().directory
    folder.mkdir(parents=True,exist_ok=False)
    report=['# Installed Python dependency review','',
            'This inventory follows installed Python dependencies for this OS, including packaging tools. '
            'It does not determine distribution rights or cover native runtimes, icons, fonts or media. '
            'Check the final installer separately. A missing notice needs manual review.','',
            '| Distribution | Version | Declared licence | Notices |','|---|---|---|---|']
    hashes=[]
    for name,version,terms,files in sorted(inventory()):
        links=[]
        for index,file in enumerate(files):
            path=f'{name}-{index}.txt'
            data=file.locate().read_bytes()
            (folder/path).write_bytes(data)
            hashes.append(hashlib.sha256(data).hexdigest()+'  '+path)
            links.append(f'[{file.name}]({path})')
        report.append(f'| {name} | {version} | {terms.replace("|","/")} | {", ".join(links) or "Missing"} |')
    (folder/'README.md').write_text('\n'.join(report)+'\n',encoding='utf-8')
    (folder/'SHA256SUMS').write_text('\n'.join(hashes)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
