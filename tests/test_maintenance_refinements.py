"""Use temporary homes and an offline Mise. Never mutate an installed program."""
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch, Mock

from scripts import app_versions, dependency_audit, maintenance, reporting, run_control, terminal_runtime as ui

ROOT = Path(__file__).resolve().parents[1]
APP = 'brew-cask:chatgpt'
OTHER = 'brew-cask:postman'


class Temporary(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()


class Observations(Temporary):
    def test_incomplete_and_successful_targeted_checks_survive_other_tools(self):
        now = datetime.now(timezone.utc)
        def record(age, key, status):
            run = dict(finished_at=(now-timedelta(minutes=age)).isoformat(),
                       results={key:dict(state=status,after={'app':dict(value='3')},
                                          vendor_check=dict(installed='3',state=status,available='3'))})
            app_versions.remember(self.root,run,maintenance.atomic_write)
        record(12,APP,'current')
        record(10,APP,'failed')
        record(8,OTHER,'current')
        record(6,'tools','current')
        def read():
            at, row = app_versions.saved_results(self.root)[APP]
            return app_versions.reconcile(APP,'3',dict(status='match'),dict(state='verified'),
                                          dict(version='3'),row,at)
        self.assertEqual(read()['state'],'unverified')
        record(4,APP,'current')
        record(2,OTHER,'interrupted')
        self.assertEqual(read()['state'],'current')
        self.assertIn('checked', app_versions.detail(read()))
        bad = self.root/'app-observations.json'
        bad.write_text('invalid')
        self.assertEqual(app_versions.saved_results(self.root),{})

    def test_live_process_state_is_checked_only_for_pending_updates(self):
        pending = dict(state='deferred',target='4')
        status = app_versions.live_status
        self.assertIn('Ready',status(pending, APP, lambda k:False)['detail'])
        self.assertEqual(status(dict(pending,state='update-available'), APP, lambda k:True)['state'],'deferred')
        self.assertEqual(status(pending,'brew-cask:zoom',lambda k:False)['state'],'authorization')
        self.assertIn('unknown',status(pending,APP,Mock(side_effect=OSError()))['detail'])
        self.assertEqual(status(dict(state='current'),APP,Mock(side_effect=AssertionError()))['state'],'current')


class Coalescing(Temporary):
    def setUp(self):
        super().setUp()
        self.now = datetime.now().astimezone().replace(hour=15,minute=30)
        self.last = self.now - timedelta(minutes=1)
        self.scheduled = self.root/'last-scheduled.json'
        self.scheduled.write_text(json.dumps(dict(state='success',finished_at=self.now.replace(hour=3).isoformat())))
        self.cleanup = self.root/'last-cleanup.json'
        self.cleanup.touch()
        os.utime(self.cleanup, (self.last.timestamp(),self.last.timestamp()))
        rows = {k:dict(state='success') for k in ('mise','tools','shell-repositories','setup','terminal',
              'audit','dependency-audit','shell-doctor','variable-fonts','brew','cache')}
        rows['setup']['signature'] = 'unchanged'
        rows['shell-repositories']['after'] = {}
        rows[APP] = dict(state='deferred-running-app', app_status=dict(state='deferred'))
        self.report = dict(state='success', origin='manual', finished_at=self.last.isoformat(),
                           setup_revision='abc',results=rows,inventory_after={'tool':'4'})

    def duplicate(self, **override):
        params = dict(state=self.root, previous=self.report, now=self.now, revision_id='abc',
                      inventory=lambda:({'tool':'4'},{}), signature=lambda r:'unchanged',
                      running=lambda k:True,eligible=lambda:False)
        return run_control.duplicate(**dict(params,**override))

    def test_equivalent_run_only_when_no_new_work(self):
        self.assertTrue(self.duplicate())
        for changed in (dict(running=lambda k:False), dict(eligible=lambda:True),
                        dict(eligible=Mock(side_effect=RuntimeError('offline'))),
                        dict(inventory=lambda:({'tool':'5'},{})),dict(signature=lambda r:None),
                        dict(revision_id='new'),dict(now=self.now+timedelta(minutes=6))):
            self.assertFalse(self.duplicate(**changed))
        self.report['results']['tools']['notes'] = ['minimum_release_age (24h)']
        self.assertFalse(self.duplicate())
        self.report['results']['tools'].clear()
        self.assertFalse(self.duplicate())

    def test_retries_failures_preserves_daily_sweep_and_weekly_cleanup(self):
        for changes in (dict(state='failed'),dict(check_only=True),dict(origin='targeted'),
                        dict(errors=['audit']), dict(inventory_errors_after={'a':'unknown'})):
            self.assertFalse(self.duplicate(previous=dict(self.report,**changes)))
        original = self.scheduled.read_text()
        for state,when in [('failed',self.last), ('success',self.last-timedelta(days=1))]:
            self.scheduled.write_text(json.dumps(dict(state=state,finished_at=when.isoformat())))
            self.assertFalse(self.duplicate())
        self.scheduled.write_text(original)
        self.cleanup.unlink()
        self.assertFalse(self.duplicate())

    def test_subsequent_attempts_supersede_the_manual_pass(self):
        for name in ('check','security','fast','targeted','scheduled-skip'):
            p = self.root/f'last-{name}.json'
            p.write_text(json.dumps(dict(finished_at=self.now.isoformat())))
            self.assertFalse(self.duplicate())
            p.unlink()


class Terminal(Temporary):
    def setUp(self):
        super().setUp()
        site = self.root/'site-packages'
        ui_dir = self.root/'scripts/ui'
        ui_dir.mkdir(parents=True)
        (ui_dir/'uv.lock').write_text(''.join(
            f'[[package]]\nname="{name}"\nversion="1"\nsource={{registry="https://pypi.org/simple"}}\n'
            for name in ['rich','textual']))
        for name in ('rich','textual'):
            folder=site/f'{name}-1.dist-info'
            folder.mkdir(parents=True)
            (folder/'METADATA').write_text(f'Name: {name}\nVersion: 1\n')
            (folder/'RECORD').touch()
        patcher=patch.multiple(ui,PROJECT=ui_dir,SITE=site)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_lock_drift_needs_verified_repair_and_preview_does_not_repair(self):
        self.assertEqual(ui.status()['state'],'healthy')
        meta = ui.SITE/'rich-1.dist-info/METADATA'
        original = meta.read_text()
        meta.write_text(original.replace('Version: 1','Version: 2'))
        with patch.object(ui, 'sync') as sync, patch.object(ui.subprocess, 'check_output', return_value='main'):
            self.assertEqual(ui.maintain(True,self.root)['state'],'warning')
            self.assertIsNone(ui.load())
            with self.assertRaisesRegex(RuntimeError,'unverified'):
                ui.maintain(False,self.root)
            sync.assert_not_called()
        with patch.object(ui, 'sync',side_effect=lambda force:meta.write_text(original)), \
             patch.object(ui.subprocess, 'check_output',side_effect=['verified','abc','abc','']):
            self.assertTrue(ui.maintain(False,self.root)['repaired'])
        (ui.SITE/'rich-1.dist-info/RECORD').write_text('rich/gone.py,sha256=bad,10\n')
        self.assertEqual(ui.status()['state'],'warning')

    def test_audit_uses_actual_versions_without_installing(self):
        (ui.SITE/'rich-1.dist-info/METADATA').write_text('Name: rich\nVersion: 2\n')
        owners,staged={},{}
        key,pins=dependency_audit.stage_terminal(self.root,owners,staged)
        self.assertFalse(owners[key]['lock_matches'])
        self.assertEqual(pins,{'rich':'2','textual':'1'})
        sbom = json.loads(next(iter(staged)).read_text())
        self.assertEqual([c['purl'] for c in sbom['components']],['pkg:pypi/rich@2','pkg:pypi/textual@1'])

    def test_fallback_warning_only_in_human_terminal(self):
        with patch.object(ui,'interactive',return_value=True), patch.object(ui,'load',return_value=None), \
             redirect_stderr(io.StringIO()) as output:
            reporting.Console(json_output=True)
            self.assertFalse(output.getvalue())
            reporting.Console()
            self.assertIn('setup:terminal',output.getvalue())


@unittest.skipUnless(shutil.which('mise'), 'requires the native Mise CLI')
class OfflineTasks(Temporary):
    def test_reports_run_without_missing_tool_and_normal_update_attempts_install(self):
        config = tomllib.loads((ROOT/'config.toml').read_text())
        home = self.root
        mise = Path(shutil.which('mise')).resolve()
        bindir = home/'.local/bin'
        bindir.mkdir(parents=True)
        (bindir/'mise').symlink_to(mise)
        (bindir/'python').symlink_to(sys.executable)
        repo=home/'.config/mise'
        (repo/'scripts').mkdir(parents=True)
        shutil.copy(ROOT/'scripts/run-maintenance.sh',repo/'scripts')
        (repo/'scripts/maintenance.py').write_text('import os\nprint(os.environ.get("MISE_AUTO_INSTALL","enabled"))\n')
        env=dict(HOME=str(home),PATH=f'{bindir}:/usr/bin:/bin',USER='tester',MISE_OFFLINE='1',
                 MISE_SELF_UPDATE_AUTO='0',MISE_TOOL_UPDATE_GLOBAL_AUTO='0',MISE_COLOR='0')
        template = (f'min_version="{config["min_version"]}"\n[settings]\n'
                    f'task.run_auto_install={json.dumps(config["settings"]["task"]["run_auto_install"])}\n'
                    '[tools]\nnode="0.0.0-test"\n')
        for name in ('list','health','status','check','inspect','history','storage','dependencies',
                     'cleanup','security','update'):
            task=config['tasks']['maintenance:'+name]
            template += f'[tasks."maintenance:{name}"]\nquiet=true\nrun={json.dumps(task["run"])}\n'
        (repo/'config.toml').write_text(template)
        for name in ('list','health','status','check','inspect','history','storage','dependencies','cleanup','security','update'):
            cmd = subprocess.run([mise,'run','maintenance:'+name],cwd=home,env=env,capture_output=True,text=True,timeout=15)
            if name=='update':
                self.assertNotEqual(cmd.returncode,0)
                self.assertIn('offline',cmd.stderr.lower())
            else:
                self.assertEqual(cmd.returncode,0,(name,cmd.stderr))
                self.assertEqual(cmd.stdout.strip(),'0')
