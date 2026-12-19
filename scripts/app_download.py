"""Bound direct installer transfers and report progress to the maintenance runner."""
import re
import subprocess
import time


DOWNLOAD_TIMEOUT = 30 * 60
IDLE_TIMEOUT = 120


class TransferMeter:
    def __init__(self):
        self.sample = None
        self.speed = ''

    def detail(self, size, total, stamp):
        if self.sample is None or size < self.sample[1]:
            self.sample, self.speed = (stamp, size), ''
        elif stamp - self.sample[0] >= 2:
            rate = (size - self.sample[1]) / (stamp - self.sample[0]) / 1024
            self.speed = f' · {rate:.0f} KiB/s'
            self.sample = (stamp, size)
        if isinstance(total, int) and 0 < total and size <= total:
            amount = f'{size / total:.0%} ({size / 1048576:.1f}/{total / 1048576:.1f} MiB)'
        else:
            amount = f'{size / 1048576:.1f} MiB'
        return f'Downloading {amount}{self.speed}'


def response_size(headers):
    # This is a display hint only. A redirect or a failed attempt may have its own length.
    try:
        final = headers.read_bytes().strip().split(b'\r\n\r\n')[-1]
    except OSError:
        return None
    lengths = re.findall(rb'(?im)^content-length:[ \t]*([0-9]{1,12})[ \t]*\r?$', final)
    if len(lengths) == 1 and re.match(rb'HTTP/\S+ 200\b', final):
        return int(lengths[0])


class InstallerProgress:
    def __init__(self, archive, headers, expected):
        self.archive = archive
        self.headers = headers
        self.expected = expected
        self.total = expected
        self.last_growth = time.monotonic()
        self.size = 0
        self.meter = TransferMeter()

    def received(self):
        try:
            return self.archive.stat().st_size
        except FileNotFoundError:
            return 0

    def __call__(self, _pid=None):
        size = self.received()
        stamp = time.monotonic()
        if size > self.size:
            self.last_growth = stamp
        if size and (not self.size or size < self.size):
            self.total = self.expected or response_size(self.headers)
        self.size = size
        if stamp - self.last_growth >= IDLE_TIMEOUT:
            raise RuntimeError(f'Download stalled for {IDLE_TIMEOUT}s after {size / 1048576:.1f} MiB. '
                               'Check the connection and retry maintenance.')
        return self.meter.detail(size, self.total, stamp)


def download(url, archive, run, *, size=None, max_size=2**31, follow=True, etag=None, timeout=DOWNLOAD_TIMEOUT):
    headers = archive.parent / 'headers'
    args = ['/usr/bin/curl', '-qfsS', '--proto', '=https']
    if follow:
        args.extend(['--location', '--proto-redir', '=https'])
    if etag:
        args.extend(['--header', 'If-Match: ' + etag])
    # The runner owns one deadline across attempts. A per-attempt --max-time
    # would discard a slow, healthy transfer and restart it from byte zero.
    args.extend(['--retry', '2', '--retry-max-time', '90', '--connect-timeout', '15',
                 '--max-filesize', str(size if size is not None else max_size),
                 '--dump-header', headers, '--output', archive, url])
    progress = InstallerProgress(archive, headers, size)
    try:
        run(args, timeout=timeout, progress=progress)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f'Download reached the {timeout // 60}-minute limit after '
                           f'{progress.received() / 1048576:.1f} MiB. Retry on a faster connection.') from error
    return headers
