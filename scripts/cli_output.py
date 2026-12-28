"""Standard streams for commands whose readers may exit early."""
import os
import sys


class _CliOutput:
    """Let maintenance finish and return its own exit code when a reader exits."""

    def __init__(self, stream):
        self.stream = stream

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def _discard(self):
        # Redirect only the disconnected descriptor. Python can flush buffered
        # output again at shutdown, even after a write already raised EPIPE.
        with open(os.devnull, 'w') as sink:
            os.dup2(sink.fileno(), self.stream.fileno())

    def write(self, text):
        try:
            return self.stream.write(text)
        except BrokenPipeError:
            self._discard()
            return len(text)

    def flush(self):
        try:
            self.stream.flush()
        except BrokenPipeError:
            self._discard()


def install():
    sys.stdout = _CliOutput(sys.stdout)
    sys.stderr = _CliOutput(sys.stderr)
