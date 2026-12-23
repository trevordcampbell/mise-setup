from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import backplane_release as bp


class BackplaneTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.run = Mock()
        self.prefix = self.home / '.local/share/backplane'

    def test_release_filter(self):
        def row(tag, date='2026-01-01', **flags):
            return dict(dict(tag_name=tag, draft=False, prerelease=False,
                             published_at=date + 'T12:00:00Z'), **flags)
        releases = [row('v1.10.1'), row('v1.9.9'), row('v1.11.0', '2026-01-05'),
                    row('v1.12.0-nightly.1'), row('v2.0.0', prerelease=True), row('v3.0.0', draft=True)]
        with patch.object(bp, 'github_json', return_value=releases):
            self.assertEqual(bp.stable(datetime(2026, 1, 6, 11, tzinfo=timezone.utc)), '1.10.1')
            self.assertEqual(bp.stable(datetime(2026, 1, 6, 12, tzinfo=timezone.utc)), '1.11.0')

    @unittest.skipUnless(shutil.which('node'), 'Requires Node for Ed25519 verification')
    def test_wrong_signature_rejected_before_parsing(self):
        with patch.object(bp, 'fetch', side_effect=[b'not a manifest', b'x' * 64]):
            with self.assertRaisesRegex(ValueError, 'signature'):
                bp.signed_release('1.0.0')

    def test_requires_exact_platform_and_tag(self):
        asset = dict(name='backplane-v1.2.3-linux-arm64-native.tar.gz', size=200, sha256='a' * 64)
        manifest = dict(schema=1, channel='stable', version='1.2.3', tag='v1.2.3',
                        commit='a' * 40, assets={'darwin-arm64': asset})
        with patch.object(bp, 'subprocess') as proc:
            proc.run.return_value.returncode = 0
            with patch.object(bp, 'fetch', side_effect=[json.dumps(manifest).encode(), b'x' * 64]):
                with self.assertRaisesRegex(ValueError, 'metadata'):
                    bp.signed_release('1.2.3')
        with self.assertRaisesRegex(ValueError, 'version'):
            bp.signed_release('1.2.3/other')

    def test_digest_before_unpack(self):
        archive = self.home / 'archive'
        archive.write_bytes(b'x')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            bp.unpack(archive, self.prefix, dict(size=1, sha256=hashlib.sha256(b'y').hexdigest()))
        self.assertFalse(self.prefix.exists())

    def test_preview_and_install(self):
        release = dict(commit='a' * 40, sha256='b' * 64)
        with patch.object(bp, 'stable', return_value='1.0.0'), patch.object(bp, 'install') as install, \
                patch.object(bp, 'signed_release', return_value=release):
            preview = bp.maintain(self.home, True, self.run)
            self.assertEqual(preview['plans'][0]['after'], '1.0.0')
            install.assert_not_called()
            self.assertEqual(bp.maintain(self.home, False, self.run)['state'], 'updated')
            install.assert_called_once_with(self.home, release, self.run)

    def test_do_not_replace_a_conflicting_command(self):
        cli = self.home / '.local/bin/backplane'
        cli.parent.mkdir(parents=True)
        cli.write_text('mine')
        with self.assertRaisesRegex(ValueError, 'left untouched'):
            bp.maintain(self.home, False, self.run)
        self.assertEqual(cli.read_text(), 'mine')

    def test_native_update_changes_current_without_replacing_launcher(self):
        def executable(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(mode=0o755)
        executable(self.home / 'Applications/Backplane.app/Contents/MacOS/Backplane')
        executable(self.home / '.local/bin/backplane-app')
        executable(self.prefix / 'backplane')
        (self.home / '.local/bin/backplane').symlink_to(self.prefix / 'backplane')
        for tag in ('v1.0.0', 'v1.1.0'):
            for binary in ('backplane-gpui', 'backplane-hub'):
                executable(self.prefix / 'builds' / tag / binary)
        current = self.prefix / 'CURRENT'
        current.write_text('v1.0.0\n')
        with patch.object(bp, 'install') as install, patch.object(bp, 'signed_release'), \
                patch.object(bp, 'stable', return_value='1.1.0'):
            self.assertEqual(bp.maintain(self.home, False, self.run)['state'], 'self-updating')
            self.assertEqual(current.read_text(), 'v1.0.0\n')
            current.write_text('v1.1.0\n')
            self.assertEqual(bp.maintain(self.home, False, self.run)['state'], 'current')
            install.assert_not_called()
        with patch.object(bp, 'stable', return_value='1.0.0'):
            self.assertEqual(bp.maintain(self.home, False, self.run)['state'], 'newer')
        self.run.assert_not_called()
