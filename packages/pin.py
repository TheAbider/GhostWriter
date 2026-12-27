"""Rewrites the three package lists: the newest versions of the packages chosen below and of everything they need, each with the
checksum of the one file pip picks for Python 3.13 on x86-64 and ARM. Run it in the image the Dockerfile starts from:

  docker run --rm -v "$PWD/packages:/packages" python:3.13-slim-trixie python /packages/pin.py

Then read what changed (telethon is the one to watch), build, and run the tests before the new image gets your login.
"""
import concurrent.futures
import json
import os
import subprocess
import sys
import urllib.request

from pip._vendor.packaging import tags, utils

LISTS = {                               # {file: (its first line, the chosen packages, whether to include what they need)}
    'requirements.txt': ('Packages for the server. Chosen: telethon, cryptg, mcp, uvicorn, pillow, av, and qrcode; the rest is what they need.',
                         ('telethon', 'cryptg', 'mcp', 'uvicorn', 'pillow', 'av', 'qrcode'), True),
    'speech.txt': ('Extra packages for the speech worker. What onnxruntime asks for besides these is for features not used here.',
                   ('numpy', 'onnxruntime'), False),
    'build.txt': ('Needed to build pyaes, which only exists as source.', ('setuptools', 'wheel', 'packaging'), False),
}


def order(machine):
    """What pip prefers on this processor with the glibc of Debian 13, best first."""
    platforms = [f'manylinux_2_{n}_{machine}' for n in range(41, 16, -1)] + [f'manylinux2014_{machine}', f'linux_{machine}']
    found = [*tags.cpython_tags((3, 13), platforms=platforms), *tags.compatible_tags((3, 13), 'cp313', platforms)]
    return {tag: n for n, tag in enumerate(found)}


ORDERS = [order(machine) for machine in ('x86_64', 'aarch64')]


def pinned(package):
    name, version = package
    with urllib.request.urlopen(f'https://pypi.org/pypi/{name}/{version}/json', timeout=60) as found:
        files = [f for f in json.load(found)['urls'] if not f['yanked']]
    sums = []
    for ranks in ORDERS:
        fits = [(min(ranks[t] for t in kinds if t in ranks), f['digests']['sha256']) for f in files if f['filename'].endswith('.whl')
                for kinds in [utils.parse_wheel_filename(f['filename'])[3]] if not kinds.isdisjoint(ranks)]
        sums.append(min(fits)[1] if fits else next(f['digests']['sha256'] for f in files if f['packagetype'] == 'sdist'))
    return f'{name}=={version}' + ''.join(f' \\\n    --hash=sha256:{s}' for s in dict.fromkeys(sums))


for file, (about, chosen, all_of_it) in LISTS.items():
    report = json.loads(subprocess.run(
        [sys.executable, '-m', 'pip', 'install', '-q', '--root-user-action=ignore', '--dry-run', '--ignore-installed', '--report', '-',
         *([] if all_of_it else ['--no-deps']), *chosen], check=True, capture_output=True).stdout)
    packages = sorted((p['metadata']['name'].lower(), p['metadata']['version']) for p in report['install'])
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        lines = [f'# {about}', '# Every file is pinned by checksum, for x86-64 and ARM where they differ. Written by pin.py.', *pool.map(pinned, packages)]
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), file), 'w', encoding='utf-8', newline='\n') as out:
        out.write('\n'.join(lines) + '\n')
    print(f'{file}: {len(packages)} packages')
