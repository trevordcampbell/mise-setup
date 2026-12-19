import hashlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import maintenance
import pymol_release as pymol


class ReleaseTests(unittest.TestCase):
    def test_digest_requires_authenticated_native_bundle(self):
        release = {'version': '3.1.9', 'url': 'https://example.test/file.dmg', 'generation': '123', 'size': 4}
        commands = []
        def execute(args, **_):
            commands.append(Path(args[0]).name)
            if commands[-1] == 'curl':
                self.assertNotIn('--location', args)
                self.assertEqual(args[args.index('--max-filesize') + 1], '4')
                args[args.index('--output') + 1].write_bytes(b'test')
        with patch.object(pymol, 'installed', return_value=('3.1.9', False)):
            with self.assertRaisesRegex(ValueError, 'architecture'):
                pymol.verified_digest(release, execute)
        commands.clear()
        with patch.object(pymol, 'installed', return_value=('3.1.9', True)):
            self.assertEqual(pymol.verified_digest(release, execute), hashlib.sha256(b'test').hexdigest())
        self.assertEqual(commands, ['curl', 'hdiutil', 'codesign', 'spctl'])

    def test_latest_stable_arm64_from_official_bucket(self):
        name = 'installers/PyMOL-3.1.10_1-MacOS-arm64-py310.dmg'
        url = pymol.BUCKET + name
        links = [url, url.replace('_1-', '_0-'), url.replace('3.1.10', '3.1.9'),
                 url.replace('arm64', 'x86_64'), url.replace('3.1.10', '3.2.0rc1'),
                 url.replace('pymol-storage', 'another-bucket')]
        html = ''.join(f'<a href="{link}">Download</a>' for link in links).encode()
        metadata = {'name': name, 'generation': '123', 'size': '12345', 'timeCreated': '2026-10-07T00:00:00Z'}
        with patch.object(pymol, 'fetch', side_effect=[html, json.dumps(metadata).encode()]):
            result = pymol.latest()
        self.assertEqual((result['version'], result['build'], result['url']), ('3.1.10', 1, url))
        with patch.object(pymol, 'fetch', side_effect=[html, json.dumps(dict(metadata, name='another.dmg')).encode()]):
            with self.assertRaisesRegex(ValueError, 'metadata'):
                pymol.latest()

    def test_preview_deferral_and_ownership(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cfg = root / 'config.toml'
            cfg.write_text('[vars]\npymol_native = true\n')
            release = {'version': '3.1.9', 'build': 0, 'created': datetime.now(timezone.utc) - timedelta(days=2)}
            with (patch.multiple(maintenance, CONFIG=cfg, APPLICATIONS=root, STATE=root/'state'),
                  patch.object(pymol, 'latest', return_value=release),
                  patch.object(pymol, 'installed', return_value=('3.1.3.1', False)) as installed,
                  patch.object(maintenance, 'is_running', return_value=True),
                  patch.object(pymol, 'verified_digest') as download):
                preview = maintenance.pymol(True, io.StringIO())
                self.assertEqual(preview['plans'][0]['before'], '3.1.3.1')
                self.assertEqual(maintenance.pymol(False, io.StringIO())['state'], 'deferred-running-app')
                release['created'] = datetime.now(timezone.utc)
                self.assertEqual(maintenance.pymol(False, io.StringIO())['state'], 'held')
                release['created'] -= timedelta(days=2)
                installed.return_value = ('3.1.9', True)
                self.assertEqual(maintenance.pymol(True, io.StringIO())['state'], 'update-available')
                receipt = root/'macos-apps/pymol/3.1.9_0/.mise-cask.toml'
                receipt.parent.mkdir(parents=True)
                receipt.write_text(f'version = "3.1.9_0"\napps = [{json.dumps(str(root/pymol.BUNDLE))}]')
                self.assertEqual(maintenance.pymol(False, io.StringIO())['state'], 'current')
                installed.return_value = ('3.2.0', True)
                self.assertEqual(maintenance.pymol(False, io.StringIO())['state'], 'newer')
                download.assert_not_called()
