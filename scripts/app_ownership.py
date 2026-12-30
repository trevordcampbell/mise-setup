"""Inspect Mise's cask ownership records. Never replace a receipt or an existing file."""
import hashlib
import os
from pathlib import Path
import plistlib
import re
import tomllib

if __package__:
    from . import desktop_releases
else:
    import desktop_releases


VENDORS = {
    'brew-cask:steipete/tap/codexbar': desktop_releases.APPS['codexbar'],
    **{'brew-cask:' + name: app for name, app in desktop_releases.APPS.items()},
    'brew-cask:antigravity': ('Antigravity.app', 'com.google.antigravity'),
    'brew-cask:grok-build-app': ('Grok Build.app', 'com.todesktop.230313mzl4w4u92'),
    'brew-cask:google-chrome': ('Google Chrome.app', 'com.google.Chrome'),
    'brew-cask:chatgpt': ('ChatGPT.app', 'com.openai.codex'),
}
APPS = {
    **VENDORS,
    'brew-cask:orbstack': ('OrbStack.app', 'dev.kdrag0n.MacVirt'),
    'brew-cask:zoom': ('zoom.us.app', 'us.zoom.xos'),
}


def _require(ok, why):
    if not ok:
        raise ValueError(why)


def validate_bundle(app, identifier):
    _require(app.resolve() == app and app.is_dir(), f'Missing or unexpected {app.name} location')
    info = app / 'Contents/Info.plist'
    _require(info.resolve().is_relative_to(app) and info.is_file(), 'Missing or unexpected Info.plist')
    _require(plistlib.loads(info.read_bytes()).get('CFBundleIdentifier') == identifier,
             'Unexpected application identifier')


def _inspect(prefix, applications, key, native):
    name, identifier = APPS[key]
    app = applications / name
    token = key.split(':', 1)[1].rsplit('/', 1)[-1]
    directory = prefix / 'Caskroom' / token
    _require(directory.resolve() == directory, 'Unexpected cask directory')
    paths = list(directory.glob('*/.mise-cask.toml'))
    _require(len(paths) == 1, 'Multiple Mise receipts' if paths else 'Missing Mise receipt')
    receipt = paths[0]
    _require(receipt.resolve() == receipt and receipt.is_file(), 'Unexpected receipt path')
    _require(not os.path.lexists(directory / '.metadata'), 'Possible second package manager')
    record = tomllib.loads(receipt.read_text())
    _require(record.get('schema_version') == 3 and record.get('version') == receipt.parent.name,
             'Receipt version or directory needs review')
    _require(native.get('managed_by') in (None, 'mise'), 'Mise cannot confirm ownership')
    validate_bundle(app, identifier)
    if key == 'brew-cask:zoom':
        _require('us.zoom.pkg.videomeeting' in record.get('pkg_ids', []), 'Unexpected Zoom package ID')
    else:
        _require(record.get('apps') == [str(app)], 'Receipt points to a different application')
        if record.get('auto_updates'):
            _require(record.get('metadata_only_apps') == [str(app)], 'Unexpected self-update ownership')
    binaries = record.get('binaries', [])
    _require(isinstance(binaries, list) and len(binaries) == len(set(binaries)), 'Invalid launcher list')
    links = [r for r in record.get('targets', []) if r['fingerprint']['kind'] == 'symlink'
             and Path(r['path']).parent == prefix / 'bin']
    _require(sorted(r['path'] for r in links) == sorted(binaries), 'Launcher records disagree')
    missing = []
    for row in links:
        public = Path(row['path'])
        _require(public.parent == prefix / 'bin' and public.parent.resolve() == public.parent
                 and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*', public.name),
                 'Unexpected launcher path')
        # Mise schema 3 hashes the exact symlink text, not the destination file.
        # Resolve only the standard versioned bin or command wrapper layout.
        inner = receipt.parent / 'bin' / public.name
        wrapper = receipt.parent / '.homebrew-command-wrappers' / public.name
        if key == 'brew-cask:blender' and public.name == 'blender':
            inner = wrapper
            _require(inner.resolve() == inner and inner.is_file() and
                     inner.read_text() == f'#!/bin/bash\nexec {app}/Contents/MacOS/Blender "$@"\n',
                     'Unexpected Blender command wrapper')
        else:
            _require(inner.parent.resolve() == inner.parent and inner.is_symlink() and
                     inner.resolve(strict=True).is_relative_to(app / 'Contents'),
                     f'{public.name} no longer points into {name}')
        _require(inner.is_file() and os.access(inner, os.X_OK), f'{public.name} is not executable')
        digest = hashlib.sha256(os.fsencode(inner)).hexdigest()
        _require(row['fingerprint'].get('digest') == digest, f'{public.name} target differs from the receipt')
        if not os.path.lexists(public):
            missing.append((public, inner))
        else:
            _require(public.is_symlink() and os.readlink(public) == str(inner),
                     f'{public.name} occupied or redirected')
    return dict(state='verified', bundle=identifier, app=str(app), launchers=len(binaries),
                self_updating=record.get('auto_updates') is True, version=record['version']), missing


def check(prefix, applications, key, *, native=None, repair=False):
    native = native or {}
    repaired = []
    try:
        owner, missing = _inspect(prefix, applications, key, native)
        if missing:
            names = ', '.join(public.name for public, _ in missing)
            if not repair:
                return dict(owner, state='repair-required', detail='Missing launcher · ' + names)
            _require(native.get('desired_state') == 'present' and
                     (native.get('state') == 'missing' or
                      (native.get('state') in ('installed','outdated') and native.get('managed_by') == 'mise')),
                     'Cannot confirm launcher ownership')
            for public, inner in missing:
                # A native apply may reinstall the whole bundle. Restore just
                # the exact missing external link. symlink fails if occupied.
                _require(inner.parent.name == 'bin', 'Command wrapper requires native repair')
                current, pending = _inspect(prefix, applications, key, native)
                _require(current == owner and (public, inner) in pending, 'Ownership changed during repair')
                descriptor = os.open(public.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    _require(os.path.samestat(os.fstat(descriptor), public.parent.stat()), 'Launcher directory changed')
                    os.symlink(inner, public.name, dir_fd=descriptor)
                finally:
                    os.close(descriptor)
                repaired.append(public.name)
            verified, remaining = _inspect(prefix, applications, key, native)
            _require(verified == owner and not remaining, 'Could not verify restored launchers')
            owner['repaired'] = repaired
        return owner
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError, plistlib.InvalidFileException) as exc:
        return dict(state='repair-required', detail=str(exc), repaired=repaired)


def health(prefix, applications, packages):
    records = {key: check(prefix, applications, key) for key in packages if key in APPS}
    issues = [f"{key.split(':', 1)[1]} · {r['detail']}" for key, r in records.items() if r['state'] != 'verified']
    count = sum(r.get('launchers', 0) for r in records.values())
    return dict(state='warning' if issues else 'healthy', apps=records,
                detail=' / '.join(issues) if issues else f'{len(records)} app identities · {count} launchers verified')
