"""Cache local package evidence only. OSV queries and installed-file scans always run."""

import hashlib
import json
import os
from pathlib import Path
import base64
import re
import tempfile


def fingerprint(root, scanner, source):
    digest = hashlib.sha256(Path(source).read_bytes())

    def add(path):
        s = path.lstat()
        digest.update(
            repr((str(path), s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns)).encode()
        )

    def fail(error):
        raise error

    add(Path(scanner).resolve(strict=True))
    add(root)
    for folder, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        dirs.sort()
        for name in [*dirs, *sorted(files)]:
            add(Path(folder) / name)
    return digest.hexdigest()


def cached_stage(cache, root, dest, cargo, scanner, source, stage):
    try:
        key = fingerprint(root, scanner, source)
    except OSError:
        return (*stage(root, dest, cargo), False)
    index = cache / (key + '.json')
    try:
        payload = json.loads(index.read_text())
        records = payload['files']
        if (
            not isinstance(records, list)
            or payload['key'] != key
            or payload['checksum'] != hashlib.sha256(json.dumps(records).encode()).hexdigest()
        ):
            raise ValueError('Invalid evidence manifest')
        files = {}
        for name, kind, label, encoded in records:
            if not re.fullmatch(r'(?:crate-\d+/Cargo\.lock|recovered-\d+\.cdx\.json)', name):
                raise ValueError('Unexpected evidence name')
            files[dest / name] = (kind, label, base64.b64decode(encoded, validate=True))
    except (ValueError, TypeError, KeyError, OSError):
        files = None
    if files is not None:
        sources = {}
        for path, (kind, label, data) in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            sources[path] = (kind, label)
        return sources, [], True
    sources, errors = stage(root, dest, cargo)
    if not errors:
        try:
            cache.mkdir(parents=True, exist_ok=True, mode=0o700)
            records = [
                (str(path.relative_to(dest)), kind, label, base64.b64encode(path.read_bytes()).decode())
                for path, (kind, label) in sources.items()
            ]
            payload = dict(
                key=key, files=records, checksum=hashlib.sha256(json.dumps(records).encode()).hexdigest()
            )
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                staged = Path(tmp) / 'manifest.json'
                staged.write_text(json.dumps(payload))
                staged.replace(index)
        except OSError:
            pass  # An unavailable cache must not suppress the live scan.
    return sources, errors, False
