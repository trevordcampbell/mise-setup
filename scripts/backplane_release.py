"""Install the signed native Backplane build once. Its guard owns subsequent switches."""
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import tarfile
import tempfile

if __package__:
    from . import app_download
    from .desktop_releases import fetch
    from .github_public import github_json
else:
    import app_download
    from desktop_releases import fetch
    from github_public import github_json

REPO = 'BackplaneWorks/Backplane'
FEED = f'https://api.github.com/repos/{REPO}/releases'
TAG = re.compile(r'v([0-9]+\.[0-9]+\.[0-9]+)')
# Upstream native/host/src/update/release.pub at v0.17.3, key ID 6c899f869be656d3.
# Do not fetch a replacement key alongside the files it authenticates.
VERIFY = """const {verify} = require('node:crypto');
const key = `-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAuq/Fsudj1tMO/k8/roCLWY1RDcSoiSXH8Sof+/5AXmU=
-----END PUBLIC KEY-----`;
if (!verify(null, require('node:fs').readFileSync(0), key, Buffer.from(process.argv[1], 'hex')))
  process.exit(1);
"""


def installed(home):
    prefix = home / '.local/share/backplane'
    app = home / 'Applications/Backplane.app'
    cli = home / '.local/bin/backplane'
    desktop = home / '.local/bin/backplane-app'
    if not any(os.path.lexists(p) for p in (prefix, app, cli, desktop)):
        return None
    current = prefix / 'CURRENT'
    tag = current.read_text().strip() if current.is_file() else ''
    if not TAG.fullmatch(tag):
        raise ValueError('Missing or non-stable Backplane CURRENT. Existing installation left untouched.')
    build = prefix / 'builds' / tag
    required = [app / 'Contents/MacOS/Backplane', cli, desktop, build / 'backplane-hub', build / 'backplane-gpui']
    if (not all(p.is_file() and os.access(p, os.X_OK) for p in required)
            or not (prefix / 'backplane').is_file() or not cli.samefile(prefix / 'backplane')):
        raise ValueError('Incomplete Backplane installation. Check the app, guard and CLI paths.')
    # The launcher bundle stays at the initial version across native updates.
    return tag[1:]


def stable(now, *, early=False):
    releases = github_json(FEED + '?per_page=100')
    candidates = []
    for release in releases:
        match = TAG.fullmatch(release['tag_name'])
        if match and not release['draft'] and not release['prerelease']:
            published = datetime.fromisoformat(release['published_at'].replace('Z', '+00:00'))
            if published + timedelta(hours=0 if early else 24) <= now:
                candidates.append(tuple(map(int, match[1].split('.'))))
    if not candidates:
        raise ValueError('No eligible stable Backplane release found in the last 100 releases.')
    return '.'.join(map(str, max(candidates)))


def signed_release(version):
    tag = 'v' + version
    if not TAG.fullmatch(tag):
        raise ValueError('Invalid Backplane version')
    base = f'https://github.com/{REPO}/releases/download/{tag}/'
    raw = fetch(base + 'manifest.json')
    signature = fetch(base + 'manifest.json.sig')
    if len(signature) != 64 or subprocess.run(
            ['node', '-e', VERIFY, signature.hex()], input=raw, capture_output=True, timeout=15).returncode:
        raise ValueError('Invalid Backplane release signature. Check the publisher key before installing.')
    manifest = json.loads(raw)
    asset = manifest['assets']['darwin-arm64']
    name = f'backplane-{tag}-darwin-arm64-native.tar.gz'
    if (manifest['schema'] != 1 or manifest['tag'] != tag or manifest['version'] != version
            or manifest['channel'] != 'stable' or not re.fullmatch('[a-f0-9]{40}', manifest['commit'])
            or asset['name'] != name or not re.fullmatch('[a-f0-9]{64}', asset['sha256'])
            or not 0 < asset['size'] <= 2**31):
        raise ValueError('Unexpected Backplane release metadata')
    return dict(asset, url=base + name, tag=tag, commit=manifest['commit'])


def unpack(archive, build, release):
    with archive.open('rb') as stream:
        if archive.stat().st_size != release['size'] or hashlib.file_digest(stream, 'sha256').hexdigest() != release['sha256']:
            raise ValueError('Backplane archive does not match signed size and SHA-256')
    with tarfile.open(archive, 'r:gz') as tar:
        if any(not (m.isfile() or m.isdir()) for m in tar):
            raise ValueError('Unexpected links or special files in Backplane archive')
        tar.extractall(build, filter='data')
    info = plistlib.loads((build / 'Backplane.app/Contents/Info.plist').read_bytes())
    if (info.get('CFBundleIdentifier') != 'works.backplane.gpui'
            or info.get('CFBundleShortVersionString') != release['tag'][1:]
            or (build / 'COMMIT').read_text().strip() != release['commit']):
        raise ValueError('Unexpected Backplane app identity, version or commit')


def install(home, release, run):
    """Reproduce the Mac layout from deploy/install.sh.in without running a remote shell script."""
    if platform.system() != 'Darwin' or platform.machine() != 'arm64' or int(platform.mac_ver()[0].split('.')[0]) < 13:
        raise RuntimeError('Backplane requires macOS 13 or newer on Apple Silicon')
    prefix = home / '.local/share/backplane'
    app = home / 'Applications/Backplane.app'
    cli = home / '.local/bin/backplane'
    desktop = cli.with_name('backplane-app')
    for parent in (prefix.parent, cli.parent, app.parent):
        parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=prefix.parent, prefix='.backplane-') as scratch:
        root = Path(scratch)
        archive = root / release['name']
        app_download.download(release['url'], archive, run, size=release['size'])
        staged = root / 'prefix'
        build = staged / 'builds' / release['tag']
        build.mkdir(parents=True)
        unpack(archive, build, release)
        for executable in ('backplane', 'backplane-hub', 'backplane-gpui', 'Backplane.app'):
            run(['/usr/bin/codesign', '--verify', '--strict', '--deep', build / executable], timeout=60)
        shutil.copy2(build / 'backplane', staged / 'backplane')
        (staged / 'CURRENT').write_text(release['tag'] + '\n')
        shutil.copytree(build / app.name, root / app.name)
        launcher = root / desktop.name
        launcher.write_text('#!/bin/sh\nset -eu\np="$HOME/.local/share/backplane"\n'
                            'exec "$p/builds/$(cat "$p/CURRENT")/backplane-gpui" "$@"\n')
        launcher.chmod(0o755)
        if installed(home) is not None:
            raise RuntimeError('Backplane was installed during the download. Retry maintenance.')
        # Never replace existing developer tools. Publish the app after all commands are in place.
        published = []
        try:
            staged.rename(prefix)
            published.append(prefix)
            cli.symlink_to(prefix / 'backplane')
            published.append(cli)
            os.link(launcher, desktop)
            published.append(desktop)
            (root / app.name).rename(app)
            published.append(app)
            if installed(home) != release['tag'][1:]:
                raise RuntimeError('Backplane installation could not be verified')
        except BaseException:
            for index, path in enumerate(reversed(published)):
                path.rename(root / f'rollback-{index}')
            raise
    # Match the vendor installer's best-effort registration without opening the app.
    register = Path('/System/Library/Frameworks/CoreServices.framework/Frameworks/'
                    'LaunchServices.framework/Support/lsregister')
    with suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run([register, '-f', app], timeout=30, capture_output=True, check=False)


def maintain(home, check, run, *, early=False):
    before = installed(home)
    version = stable(datetime.now(timezone.utc), early=early)
    evidence = dict(source=FEED, installed=before, available=version, channel='stable')
    if before:
        current, target = (tuple(map(int, value.split('.'))) for value in (before, version))
        if current >= target:
            state = 'current' if current == target else 'newer'
            return dict(state=state, vendor_check=dict(evidence, state=state))
    release = signed_release(version)
    pending = dict(evidence, state='update-available')
    if before:
        # The awake hub waits for active turns and can roll back a bad build.
        return dict(state='self-updating', vendor_check=pending,
                    notes=[f'{before} → {version} available. Open Backplane for its built-in updater.'])
    if check:
        return dict(state='update-available', vendor_check=pending,
                    plans=[dict(name='Backplane', kind='version', before=None, after=version)])
    install(home, release, run)
    return dict(state='updated', vendor_check=dict(evidence, installed=version, state='current'),
                sha256=release['sha256'], commit=release['commit'])
