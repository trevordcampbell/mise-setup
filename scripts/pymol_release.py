"""Resolve and authenticate Schrödinger's native macOS PyMOL distribution."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import tempfile
import tomllib
from urllib.parse import quote

if __package__:
    from .desktop_releases import fetch, numbers
else:
    from desktop_releases import fetch, numbers


PAGE = 'https://pymol.org/'
BUCKET = 'https://storage.googleapis.com/pymol-storage/'
BUNDLE = 'PyMOL.app'
REQUIREMENT = ('=anchor apple generic and certificate leaf[field.1.2.840.113635.100.6.1.13] exists'
               ' and certificate leaf[subject.OU] = "26SDDJ756N" and identifier "com.schrodinger.pymol"')


def latest():
    links = re.findall(r'href\s*=\s*["\']([^"\']+)["\']', fetch(PAGE).decode())
    candidates = []
    for url in set(links):
        match = re.fullmatch(re.escape(BUCKET) + r'installers/PyMOL-(\d+\.\d+\.\d+)_(\d+)-MacOS-arm64-py\d+\.dmg', url)
        if match:
            candidates.append((numbers(match[1]), int(match[2]), url, match[1]))
    if not candidates:
        raise ValueError('No official Apple Silicon PyMOL installer found')
    _, build, url, version = max(candidates)
    name = url.removeprefix(BUCKET)
    metadata = json.loads(fetch('https://storage.googleapis.com/storage/v1/b/pymol-storage/o/' + quote(name, safe='')))
    generation = metadata['generation']
    size = int(metadata['size'])
    created = datetime.fromisoformat(metadata['timeCreated'].replace('Z', '+00:00'))
    if metadata['name'] != name or not re.fullmatch(r'\d+', generation) or not 0 < size <= 2**31 or not created.tzinfo:
        raise ValueError('Invalid PyMOL installer metadata')
    return {'version': version, 'build': build, 'url': url, 'generation': generation, 'size': size, 'created': created}


def installed(app):
    if app.is_symlink():
        raise ValueError('Unexpected symlink at the PyMOL application path')
    if not app.exists():
        return None, False
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    if info.get('CFBundleIdentifier') != 'com.schrodinger.pymol' or info.get('CFBundleExecutable') != 'PyMOL':
        raise ValueError('Unexpected PyMOL bundle identity')
    version = info['CFBundleShortVersionString']
    numbers(version)
    archs = subprocess.check_output(['/usr/bin/lipo', '-archs', app / 'Contents/MacOS/PyMOL'], text=True, timeout=30)
    return version, 'arm64' in archs.split()


def receipt(state, app):
    receipts = list((state.parent / 'macos-apps/pymol').glob('*/.mise-cask.toml'))
    if not receipts:
        return None
    if len(receipts) == 1:
        record = tomllib.loads(receipts[0].read_text())
        if record.get('apps') == [str(app)]:
            return record['version']
    raise ValueError('Cannot verify the native Mise receipt for PyMOL')


def verified_digest(release, run):
    with tempfile.TemporaryDirectory(prefix='mise-pymol-download-') as tmp:
        archive = Path(tmp) / 'PyMOL.dmg'
        run(['/usr/bin/curl', '-qfsS', '--proto', '=https', '--retry', '2', '--max-time', '300',
             '--max-filesize', str(release['size']), '-o', archive,
             f"{release['url']}?generation={release['generation']}"], timeout=320)
        if archive.stat().st_size != release['size']:
            raise ValueError('Incomplete PyMOL installer')
        # Schrödinger publishes an MD5. Authenticate the signed app before computing
        # the SHA-256 that Mise will enforce on its own download of the same artifact.
        mount = Path(tempfile.mkdtemp(prefix='mise-pymol-image-'))
        try:
            run(['/usr/bin/hdiutil', 'attach', '-readonly', '-nobrowse', '-noautoopen', '-mountpoint', mount, archive], timeout=120)
            candidate = mount / BUNDLE
            if installed(candidate) != (release['version'], True):
                raise ValueError('PyMOL disk image has an unexpected app version or architecture')
            run(['/usr/bin/codesign', '--verify', '--deep', '--strict', '-R', REQUIREMENT, candidate], timeout=300)
            run(['/usr/sbin/spctl', '--assess', '--type', 'execute', candidate], timeout=180)
        finally:
            if os.path.ismount(mount):
                run(['/usr/bin/hdiutil', 'detach', mount], timeout=90)
            mount.rmdir()
        with archive.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()
