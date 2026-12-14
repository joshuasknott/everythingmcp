"""Collect installed Python component notices for release review, without network access."""
from importlib import metadata
import argparse
import hashlib
from pathlib import Path
import re

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


ROOT = Path(__file__).resolve().parents[1]


def inventory():
    pending = [Requirement(line.strip()) for path in [ROOT/'requirements.txt',ROOT/'desktop/requirements.txt']
               for line in path.read_text().splitlines() if line.strip() and not line.startswith(('-','#'))]
    seen = set()
    while pending:
        req = pending.pop()
        if req.marker and not req.marker.evaluate():
            continue
        name = canonicalize_name(req.name)
        if name in seen:
            continue
        seen.add(name)
        dist = metadata.distribution(req.name)
        pending.extend(Requirement(dep) for dep in dist.requires or ())
        info = dist.metadata
        description = (info.get('License-Expression') or info.get('License') or '').strip()
        if not description or len(description)>80 or '\n' in description:
            description = ', '.join(c.split(' :: ')[-1] for c in info.get_all('Classifier',[])
                                    if c.startswith('License :: ')) or 'Review metadata'
        files = [f for f in dist.files or () if '.dist-info/' in str(f)
                 and re.match(r'^(?:licen[cs]e|notice|copying|copyright)(?:$|[-._])',f.name,re.I)]
        yield name,dist.version,description,files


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
