"""Check the installed shell from a clean environment, including real Zsh job control."""
import argparse
import errno
import fcntl
import os
from pathlib import Path
import pty
import pwd
import select
import shutil
import signal
import struct
import sys
import termios
import time
import tomllib

ROOT = Path(__file__).resolve().parents[1]
OK = b'__shell_ready_1729__'
# The evaluated marker cannot be mistaken for terminal echo of the queued input.
READY = 'print -r -- "__shell_ready_$((1700+29))__"'
INTERACTIVE = r'''
check_shell() {
  local name
  [[ -n $P9K_VERSION && $POWERLEVEL9K_INSTANT_PROMPT == verbose ]] || { print 'Powerlevel10k or instant prompt'; return 1; }
  [[ $options[sharehistory] == on && $+functions[complete] == 1 ]] || { print 'history or Bash completion'; return 1; }
  [[ $+functions[mise] == 1 && -x $commands[python] && -x $commands[node] ]] || { print 'Mise activation'; return 1; }
  [[ $commands[python] == $HOME/.local/share/mise/installs/* && $commands[node] == $HOME/.local/share/mise/installs/* ]] || { print 'Mise tool paths'; return 1; }
  [[ $+functions[marktext] == 1 && $+functions[_zsh_autosuggest_start] == 1 && $+functions[_zsh_highlight] == 1 ]] || { print 'Oh My Zsh plugins'; return 1; }
  [[ -x $commands[eza] && $aliases[ls] == 'eza '* ]] || { print 'eza integration'; return 1; }
  for name in l la ll lla lt lta dotfiles; do
    (( $+aliases[$name] )) || { print "missing alias $name"; return 1; }
  done
  [[ $commands[wt] == $HOME/.local/share/mise/installs/worktrunk/* && $+functions[wt] == 1 ]] ||
    { print 'Worktrunk binary or shell integration'; return 1; }
  for name in git docker orb mise codex eza wt; do
    [[ -n $_comps[$name] ]] || { print "missing completion for $name"; return 1; }
  done
  [[ $(bindkey '^R') == *fzf-history-widget && $(bindkey '^I') == *fzf-completion &&
     $(bindkey '^[c') == *fzf-cd-widget && $fzf_default_completion == zic-completion ]] ||
    { print 'fzf history, Tab or directory widget'; return 1; }
  local -aU unique
  unique=("${(@)path:A}")
  (( $#path == $#unique )) || { print 'duplicate PATH directory'; return 1; }
}
check_shell || exit 1
''' + READY
LOGIN = r'''
[[ $commands[python] == $HOME/.local/share/mise/shims/python &&
   $commands[node] == $HOME/.local/share/mise/shims/node ]] || { print 'Mise shims'; exit 1; }
''' + READY


def check_files(home):
    config = tomllib.loads((ROOT / 'config.toml').read_text())
    for name, entry in config['dotfiles'].items():
        if entry.get('mode') != 'symlink':
            continue
        link = home / name.removeprefix('~/')
        expected = ROOT / entry['source'].removeprefix('~/.config/mise/')
        if not link.is_symlink() or not expected.is_file() or link.resolve() != expected.resolve():
            raise RuntimeError(f'Check the managed link {name}')
    for rel in ('dotfiles/paths.zsh', 'scripts/shell_doctor.py'):
        if not (ROOT / rel).is_file():
            raise RuntimeError(f'Missing {rel}')
    for rel in ('oh-my-zsh.sh', 'plugins/marktext/marktext.plugin.zsh',
                'plugins/zsh-interactive-cd/zsh-interactive-cd.plugin.zsh',
                'custom/plugins/zsh-autosuggestions/zsh-autosuggestions.plugin.zsh',
                'custom/plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.plugin.zsh',
                'custom/themes/powerlevel10k/powerlevel10k.zsh-theme'):
        if not (home / '.oh-my-zsh' / rel).is_file():
            raise RuntimeError(f'Missing Oh My Zsh file {rel}')
    for name in ('_mise', '_codex'):
        file = home / '.local/share/zsh/site-functions' / name
        if not file.is_file() or not file.stat().st_size:
            raise RuntimeError(f'Missing {name}. Run mise run shell:completions')


def terminal(home, flags, command=None, timeout=12):
    """Attach a controlling terminal even under launchd or CI. Never inherit tool PATHs."""
    zsh = shutil.which('zsh', path='/bin:/usr/bin')
    if not zsh:
        raise RuntimeError('Zsh is missing')
    user = pwd.getpwuid(os.getuid()).pw_name
    env = dict(HOME=str(home), USER=user, LOGNAME=user, SHELL=zsh, HISTFILE='/dev/null',
               PATH='/usr/bin:/bin:/usr/sbin:/sbin', TERM='xterm-256color', LANG='en_US.UTF-8')
    args = [zsh, flags] + ([command] if command else [])
    deadline = time.monotonic() + timeout
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.chdir(home)
            os.execve(zsh, args, env)
        finally:
            os._exit(127)
    output = bytearray()
    status = None
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 40, 120, 0, 0))
        if command is None:
            os.write(fd, (READY + '; exit 0\n').encode())
        while time.monotonic() < deadline:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    data = os.read(fd, 16384)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    data = b''
                if data:
                    output.extend(data)
                    if len(output) > 512000:
                        raise RuntimeError(f'{flags} excessive startup output')
                    continue
            done, code = os.waitpid(pid, os.WNOHANG)
            if done:
                status = code
                break
        if status is None:
            raise RuntimeError(f'{flags} timed out during startup')
    finally:
        if status is None:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(pid, 0)
        os.close(fd)
    if command is not None:
        if status or output.strip() != OK:
            # Avoid copying arbitrary shell startup output into maintenance logs.
            diagnostic = output.decode(errors='replace').strip()
            if status and diagnostic and len(diagnostic) < 90 and diagnostic.isprintable():
                raise RuntimeError(f'{flags} failed — {diagnostic}')
            raise RuntimeError(f'{flags} unexpected startup output or error. Inspect zsh {flags} true')
    elif status or OK not in output or any(word in output for word in
            (b'WARNING', b'ERROR', b'not loaded', b'not found', b'Console output during zsh initialization')):
        raise RuntimeError(f'{flags} first command lost or prompt warning detected')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--quick', action='store_true', help='Skip the queued first-command tests')
    args = parser.parse_args()
    home = Path.home()
    try:
        check_files(home)
        print('✓ Managed links, plugins and generated completions')
        for flags, command in [('-lc', LOGIN), ('-lic', INTERACTIVE), ('-ic', INTERACTIVE)]:
            terminal(home, flags, command)
        print('✓ Quiet startup, shims and active Mise tools in clean shells')
        print('✓ Worktrunk, listing aliases, completions, history, fzf and PATH')
        if not args.quick:
            for flags in ('-li', '-i'):
                terminal(home, flags)
            print('✓ First command received in login and non-login terminals')
    except (OSError, RuntimeError) as error:
        print(f'Shell check failed — {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
