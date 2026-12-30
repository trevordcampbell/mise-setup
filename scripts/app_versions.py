"""Read Mise's Homebrew catalogue once. Only the existing installers may select a download."""
from datetime import datetime, timezone
import json
import os
import platform
import re
import subprocess
import time

if __package__:
    from . import app_ownership, desktop_releases
    from .checked_http import urlopen
    from .version_comparison import compare_numeric_versions
else:
    import app_ownership, desktop_releases
    from checked_http import urlopen
    from version_comparison import compare_numeric_versions


TAP = 'brew-cask:steipete/tap/codexbar'
MAX_AGE = 36 * 3600


def fresh(when):
    try:
        return 0 <= time.time() - datetime.fromisoformat(when).timestamp() <= MAX_AGE
    except (TypeError, ValueError, OverflowError):
        return False


def catalogue(home):
    """The same local index as status. Reject stale indexes or unexpected schemas."""
    directory = home / 'Library/Caches/mise/system-brew/api'
    index, source = directory / 'cask.index.json', directory / 'cask.json'
    result = {}
    try:
        meta = json.loads(index.read_bytes())
        with source.open('rb') as stream:
            stat = os.fstat(stream.fileno())
            checked = directory / 'cask.last-checked'
            stamp = max(stat.st_mtime, checked.stat().st_mtime if checked.exists() else 0)
            if (meta['version'] != 1 or meta['source_size'] != stat.st_size or
                    meta['source_mtime_ns'] != stat.st_mtime_ns or not 0 <= time.time() - stamp <= MAX_AGE):
                return {}
            os_version = platform.mac_ver()[0].partition('.')[0]
            release = {'27':'golden_gate', '26':'tahoe', '15':'sequoia', '14':'sonoma',
                       '13':'ventura', '12':'monterey', '11':'big_sur'}.get(os_version)
            for key in app_ownership.APPS:
                token = key.split(':', 1)[1]
                if '/' in token or token not in meta['casks']:
                    continue
                start, length = meta['casks'][token]
                if start < 0 or not 0 < length <= 1024 * 1024:
                    continue
                stream.seek(start)
                record = json.loads(stream.read(length))
                if record['token'] != token or record.get('tap') != 'homebrew/cask':
                    continue
                variations = record.get('variations', {})
                if not release and any('version' in v for v in variations.values()):
                    continue
                # Homebrew's base record is Apple Silicon. Intel overrides omit the arch.
                arch = 'arm64_' if platform.machine() in ('arm64','aarch64') else ''
                variant = variations.get(arch + (release or ''), {})
                value = variant.get('version', record['version'])
                if isinstance(value, str) and value != 'latest':
                    result[key] = dict(version=value, source='homebrew/cask',
                                       checked_at=datetime.fromtimestamp(stamp, timezone.utc).isoformat())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return {}
    return result


def tap_version():
    # No Ruby evaluation. The community cask with the same token is a separate source.
    url = 'https://raw.githubusercontent.com/steipete/homebrew-tap/HEAD/Casks/codexbar.rb'
    try:
        with urlopen(url, timeout=6) as response:
            data = response.read(65537).decode()
        match = re.match(r'^cask "codexbar" do\s+version "(\d+\.\d+\.\d+)"\s', data)
        if match and len(data) <= 65536 and len(re.findall(r'(?m)^\s*version\s+', data)) == 1:
            return dict(version=match[1], source='steipete/tap', checked_at=datetime.now(timezone.utc).isoformat())
    except Exception:
        pass  # Never infer a version from an unavailable or unfamiliar tap.
    return {}


def compare(token, installed, raw):
    """Keep build identifiers distinct from hashes, commit IDs and marketing versions."""
    if not isinstance(raw, str) or not raw or not installed:
        return dict(status='unknown')
    value, _, suffix = raw.partition(',')
    if token == 'github':
        value = re.sub(r'-[0-9a-f]{7,40}$', '', value)
    live, _, build = installed.partition(' (build ')
    build = build.rstrip(')')
    if token == 'opera' and build:
        live = build
    try:
        if token == 't3-code@nightly':
            a, b = map(desktop_releases.t3_nightly_version, (live, value))
            diff = (a > b) - (a < b)
        else:
            diff = compare_numeric_versions(live, value)
        if token == 'orbstack' and suffix:
            value += f' (build {suffix})'
            secondary = compare_numeric_versions(build, suffix)
            if diff and secondary != diff:
                raise ValueError('Conflicting build')
            diff = secondary
        status = 'app ahead' if diff > 0 else 'receipt ahead' if diff < 0 else 'match'
    except ValueError:
        status = 'different'
    return dict(version=raw, display=value, status=status)


def saved_results(state):
    """One recent observation per app. A failed newer check supersedes earlier success."""
    recent = {}
    # Once migrated, never resurrect a stale success from an older full report.
    try:
        saved = json.loads((state / 'app-observations.json').read_bytes())
        for key, entry in saved.items():
            if (key in app_ownership.APPS and fresh(entry['at'])
                    and isinstance(entry['result'], dict)):
                recent[key] = entry['at'], entry['result']
        return recent
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    for name in ('run','check','targeted'):
        try:
            run = json.loads((state / f'last-{name}.json').read_bytes())
            stamp = run.get('finished_at')
            if not fresh(stamp):
                continue
            for key, result in run['results'].items():
                if key in app_ownership.APPS and stamp > recent.get(key, ('',))[0]:
                    recent[key] = stamp, result
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return recent


def remember(state, report, write):
    """Called under the maintenance lock, before rotating any report."""
    if not fresh(report.get('finished_at')):
        return
    rows = saved_results(state)
    stamp = report['finished_at']
    for key, result in report['results'].items():
        if key in app_ownership.APPS and stamp >= rows.get(key, ('',))[0]:
            rows[key] = stamp, result
    saved = {}
    for key, (when, result) in rows.items():
        entry = {k: result[k] for k in ('state', 'running', 'after', 'vendor_check') if k in result}
        entry['app_status'] = {'cask': result.get('app_status', {}).get('cask', {})}
        saved[key] = dict(at=when, result=entry)
    write(state / 'app-observations.json', json.dumps(saved, indent=2) + '\n')


def live_status(status, key, running):
    """Only pending updates need a live process check. No network or installer."""
    if not running or status['state'] not in ('deferred', 'update-available', 'authorization'):
        return status
    try:
        busy = running(key)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        busy = None
    suffix = ' · ' + status['target'] if status.get('target') else ''
    if busy is None:
        return dict(status, running=None, state='update-available', detail='App activity unknown' + suffix)
    if busy:
        return dict(status, running=True, state='deferred', detail='Deferred while open' + suffix)
    if key == 'brew-cask:zoom':
        return dict(status, running=False, state='authorization', detail='Needs approval · run maintenance:zoom')
    if key == 'brew-cask:blender' and status['cask']['relation'] != 'cask ahead':
        return dict(status, running=False, state='update-available', detail='Waiting for cask' + suffix)
    return dict(status, running=False, state='update-available', detail='Ready to update' + suffix)


def same_release(token, installed, observed):
    """A vendor may omit a build, repeat its version or report only Opera's full build."""
    if not installed or not observed or observed == installed:
        return observed == installed
    version, _, build = installed.partition(' (build ')
    if token == 'opera' and build:
        return observed == build.rstrip(')')
    return observed == version or (not build and observed == f'{version} (build {version})')


def detail(status):
    cask = status['cask'].get('display') or 'unknown'
    vendor = status['vendor']
    fields = [f'cask {cask}']
    if vendor.get('source') != 'homebrew/cask':
        fields.append("vendor " + (vendor.get('available') or vendor.get('state') or 'unknown'))
    fields.append("ownership " + status['ownership']['state'])
    if fresh(vendor.get('checked_at')):
        when = datetime.fromisoformat(vendor['checked_at']).astimezone()
        fields.append(when.strftime('checked %b %d %H:%M %Z'))
    return ' · '.join(fields)


def reconcile(key, installed, receipt, owner, cask, result, stamp):
    """Classify actionable differences separately from expected historical receipts."""
    token = key.rsplit('/', 1)[-1].removeprefix('brew-cask:')
    vendor = result.get('vendor_check') or {}
    observed = list((result.get('after') or {}).values())
    same = len(observed) == 1 and observed[0].get('value') == installed
    if vendor.get('installed'):
        same = same and same_release(token, installed, vendor['installed'])
    checked = vendor.get('checked_at') or stamp
    if not same or not fresh(checked) or result.get('state') in ('failed', 'interrupted'):
        vendor = {}
    if key == 'brew-cask:zoom' and vendor.get('available'):
        cask = dict(version=vendor['available'], source='homebrew/cask', checked_at=checked)
    if not cask:
        prior = result.get('app_status', {}).get('cask', {})
        if fresh(prior.get('checked_at')):
            cask = prior
    comparison = compare(token, installed, cask.get('version'))
    relation = {'match':'match', 'app ahead':'app ahead','receipt ahead':'cask ahead'}.get(
        comparison['status'], 'unknown')
    rec = receipt.get('status')
    data = dict(installed=installed, ownership=owner, last_attempt=stamp,
                cask=dict(cask, relation=relation, display=comparison.get('display')),
                vendor=dict(state=vendor.get('state','unverified'), available=vendor.get('available'),
                            source='homebrew/cask' if token == 'zoom' else 'publisher',
                            checked_at=checked if vendor else None))
    def outcome(state, detail=''):
        return dict(data, state=state, detail=detail)
    if owner['state'] != 'verified':
        return outcome('repair-required', owner['detail'])
    if rec in ('missing','unreadable','multiple','unknown'):
        return outcome('repair-required', 'Check Mise ownership and receipt')
    if rec == 'receipt ahead':
        return outcome('review', 'Receipt newer than installed app')
    if rec == 'different' or (rec == 'app ahead' and not owner.get('self_updating')):
        return outcome('review', 'Unexpected receipt difference')
    if result.get('state') in ('failed', 'interrupted'):
        return outcome('unverified', 'Last check incomplete · retry maintenance:check')
    if vendor.get('state') == 'update-available':
        target = vendor.get('available')
        data['target'] = target
        if result.get('state') == 'deferred-authorization':
            return outcome('authorization', 'Needs approval · run maintenance:zoom')
        if result.get('state') == 'deferred-running-app' or result.get('running'):
            return outcome('deferred', 'Deferred while open' + (f' · {target}' if target else ''))
        return outcome('update-available', 'Update available' + (f' · {target}' if target else ''))
    if relation == 'cask ahead':
        return outcome('review', 'Cask newer than app · check vendor channel')
    if vendor.get('state') not in ('current','newer'):
        return outcome('unverified', 'Refresh with maintenance:check')
    if relation == 'unknown':
        return outcome('unverified', 'Cask version unavailable')
    return outcome('current')
