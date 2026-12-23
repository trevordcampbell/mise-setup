"""Regression checks for the live shell probe. Never use the caller's dotfiles."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import shell_doctor as doctor


@unittest.skipUnless(shutil.which('zsh'), 'Zsh required for terminal checks')
class ShellDoctorTests(unittest.TestCase):
    # Ignore the runner's global Zsh files in unit fixtures. The full
    # macOS smoke test and installed doctor include system startup files.
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def test_quiet_shell_and_queued_input(self):
        # An entirely blank home invokes the Debian/Ubuntu new-user wizard.
        (self.home / '.zshrc').touch()
        for mode in ('-dlic', '-dic'):
            doctor.terminal(self.home, mode, doctor.READY)
        for mode in ('-dli', '-di'):
            doctor.terminal(self.home, mode)

    def test_unexpected_startup_output_is_an_error(self):
        (self.home / '.zshrc').write_text('print -u2 "plugin not loaded"\n')
        with self.assertRaisesRegex(RuntimeError, 'unexpected startup output'):
            doctor.terminal(self.home, '-dlic', doctor.READY)
        with self.assertRaisesRegex(RuntimeError, 'prompt warning'):
            doctor.terminal(self.home, '-dli')

    def test_terminal_echo_is_not_execution(self):
        (self.home / '.zshrc').write_text('exit 0\n')
        with self.assertRaisesRegex(RuntimeError, 'first command lost'):
            doctor.terminal(self.home, '-di')

    def test_broken_symlink(self):
        (self.home / '.zshrc').symlink_to(self.home / 'missing')
        with self.assertRaisesRegex(RuntimeError, 'managed link'):
            doctor.check_files(self.home)
