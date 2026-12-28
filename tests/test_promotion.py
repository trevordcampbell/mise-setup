"""Integration checks against a private, disposable Git remote."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'


class PromotionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.remote = self.root / 'origin.git'
        self.repo = self.root / 'work'
        self.repo.mkdir()
        self.call('git', 'init', '--bare', '-b', 'main', str(self.remote))
        self.git('init', '-b', 'main')
        self.git('remote', 'add', 'origin', str(self.remote))
        self.good = self.publish('good')
        self.promote(self.good)

    def call(self, *args, ok=True):
        proc = subprocess.run(args, cwd=self.repo, env=dict(os.environ, HOME=str(self.root),
                              GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1'),
                              capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr)
        return proc.stdout.strip()

    def git(self,*args):
        return self.call('git', '-c','user.name=Fixture','-c','user.email=test@example.org', *args)

    def publish(self, data):
        (self.repo/'config.toml').write_text(data)
        self.git('add', 'config.toml')
        self.git('commit', '-m', data)
        self.git('push','origin','main')
        return self.git('rev-parse','HEAD')

    def promote(self, ref, ok=True):
        self.call('sh',str(SCRIPTS/'promote-verified.sh'),ref,ok=ok)

    def verified(self):
        return self.git('ls-remote','origin','refs/heads/verified').split()[0]

    def test_untested_stale_and_dirty_revisions_cannot_replace_verified(self):
        new = self.publish('candidate')
        self.assertEqual(self.verified(),self.good)
        self.git('checkout','--detach',self.good)
        self.promote(self.good,ok=False)
        self.git('checkout','main')
        (self.repo/'local').touch()
        self.promote(new,ok=False)
        self.assertEqual(self.verified(),self.good)

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('mise'), 'requires Mise on macOS')
    def test_mac_sync_follows_only_promoted_commits(self):
        config = f'[bootstrap.repos]\n"~/.config/mise" = {{ url = "{self.remote}", ref = "verified" }}\n'
        self.promote(self.publish(config))
        live = self.root / 'home/.config/mise'
        self.git('clone', '-b', 'verified', str(self.remote), str(live))
        release = self.publish(config + '# ready')
        self.promote(release)
        self.publish(config + '# pending')
        env = dict(HOME=str(self.root/'home'), PATH='/usr/bin:/bin',
                   MISE_TRUSTED_CONFIG_PATHS=str(live), GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run([shutil.which('mise'), 'bootstrap', 'repos', 'update', '--skip-dirty', '-y'],
                       env=env, cwd=env['HOME'], capture_output=True, check=True, timeout=20)
        self.assertEqual(self.git('-C', str(live), 'rev-parse', 'HEAD'), release)
        self.assertEqual(self.git('-C', str(live), 'branch', '--show-current'), 'verified')

    def test_rollback_is_a_new_commit_and_requires_promotion(self):
        newer = self.publish('regression')
        self.promote(newer)
        self.promote(newer)
        self.git('config','user.name','Fixture')
        self.git('config','user.email','test@example.org')
        self.call('sh',str(SCRIPTS/'rollback-verified.sh'),self.good)
        self.assertEqual(self.git('rev-parse','HEAD^{tree}'),self.git('rev-parse',self.good+'^{tree}'))
        self.assertEqual(self.verified(),newer)
        self.git('push','origin','main')
        self.promote(self.git('rev-parse','HEAD'))
        self.assertEqual(self.verified(),self.git('rev-parse','HEAD'))

    def test_superseded_workflow_finishes_without_publishing(self):
        first = self.publish('first')
        self.publish('second')
        self.git('checkout', '--detach', first)
        self.call('sh',str(SCRIPTS/'promote-verified.sh'),first,'--if-current')
        self.assertEqual(self.verified(), self.good)
        self.assertFalse(self.git('ls-remote','origin','refs/tags/verified-'+first))

    def test_local_publish_and_opt_in_exact_sync(self):
        from unittest.mock import patch
        from scripts import publish_setup as ship
        import fcntl
        live = self.root/'installed'
        self.git('clone','-b','verified',str(self.remote),str(live))
        self.git('config','user.name','Fixture')
        self.git('config','user.email','test@localhost')
        (self.repo/'README.md').write_text('documentation')
        self.git('add','README.md')
        self.git('commit','-m','docs')
        sha=self.git('rev-parse','HEAD')
        with self.assertRaises(ValueError):
            ship.submit(self.repo)  # Unexpected origin
        with patch.object(ship,'ORIGINS',{str(self.remote)}), patch.object(ship,'verify') as verify:
            verify.side_effect=RuntimeError('local check failed')
            with self.assertRaises(RuntimeError):
                ship.submit(self.repo)
            self.assertEqual(self.git('ls-remote','origin','refs/heads/main').split()[0],self.good)
            verify.side_effect=None
            self.assertEqual(ship.submit(self.repo),sha)
            self.assertFalse(ship.sync_once(live,self.root,sha))
            self.assertEqual(self.git('-C',str(live),'rev-parse','HEAD'),self.good)
            self.git('push','origin',sha+':refs/heads/verified')
            self.assertFalse(ship.sync_once(live,self.root,sha))  # No release tag yet
            self.promote(sha)
            with (self.root/'update.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                self.assertFalse(ship.sync_once(live,self.root,sha))
            (live/'config.toml').write_text('local edits')
            with self.assertRaises(ValueError):
                ship.sync_once(live,self.root,sha)
            self.assertEqual((live/'config.toml').read_text(),'local edits')
            (live/'config.toml').write_text('good')
            self.assertTrue(ship.sync_once(live,self.root,sha))
            self.assertEqual(self.git('-C',str(live),'rev-parse','HEAD'),sha)
            self.publish('superseded')
            with self.assertRaises(ValueError):
                ship.sync_once(live,self.root,sha)
