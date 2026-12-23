"""Exercise the host listing shortcuts using an isolated Zsh startup."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ZSHRC = Path(__file__).resolve().parents[1] / 'dotfiles/.zshrc'


@unittest.skipUnless(shutil.which('zsh'), 'Zsh required for startup checks')
class ZshStartupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.bin = self.home / '.local/bin'
        self.bin.mkdir(parents=True)
        (self.bin / 'mise').symlink_to('/usr/bin/true')
        omz = self.home / '.oh-my-zsh'
        omz.mkdir()
        # Model the built-in alias and remove the host PATH so the fallback
        # works even when the test machine already has eza installed.
        (omz / 'oh-my-zsh.sh').write_text("""
            path=("$HOME/.local/bin")
            alias ls='ls -G'
            if (( ${plugins[(Ie)ls]} )); then
                print -u2 'unexpected external ls plugin'
            fi
        """)

    def shell(self, script):
        result = subprocess.run([shutil.which('zsh'), '-dfc', 'source "$1"\neval "$2"', 'test', ZSHRC, script],
                                env={'HOME': str(self.home), 'PATH': os.defpath},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        return result.stdout.splitlines()

    def test_bootstrap_keeps_native_listing_when_eza_is_missing(self):
        self.assertEqual(self.shell('print -r -- "$aliases[ls]"'), ['ls -G'])

    def test_listing_shortcuts_pass_the_correct_options_and_paths(self):
        eza = self.bin / 'eza'
        eza.write_text("#!/bin/sh\nprintf '<%s>' \"$@\"\nprintf '\\n'\n")
        eza.chmod(0o755)
        shortcuts = {'ls': '', 'l': '<--git-ignore>', 'la': '<-a>', 'll': '<--header><--long>',
                     'lla': '<--header><--long><-a>', 'lt': '<--tree>', 'lta': '<--tree><-a>'}
        lines = self.shell('\n'.join(f'{name} "two words"' for name in shortcuts))
        self.assertEqual(len(lines), len(shortcuts))
        for line, flags in zip(lines, shortcuts.values()):
            self.assertIn('<--icons=auto>', line)
            self.assertTrue(line.endswith(flags + '<two words>'), line)
