"""Exercise the action update policy without a network or credentials."""
import base64
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('pins', Path(__file__).resolve().parents[1] / 'scripts/check-action-update.py')
pins = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pins)
NAME = 'actions/checkout'
OLD, NEW = '1' * 40, '2' * 40
BASE, HEAD = 'a' * 40, 'b' * 40
FILE = '.github/workflows/verify.yml'
REPO = 'owner/demo'
BEFORE = f'  - uses: {NAME}@{OLD} # v5.1.0\n'
AFTER = f'  - uses: {NAME}@{NEW} # v7.0.1\n'


class ActionUpdateTests(unittest.TestCase):
    def setUp(self):
        repo = {'full_name': REPO}
        self.run = dict(event='pull_request', conclusion='success', path=FILE, head_repository=repo,
                        actor={'login': 'dependabot[bot]'}, head_sha=HEAD,
                        pull_requests=[dict(number=17, head=dict(sha=HEAD), base=dict(sha=BASE))])
        self.pr = dict(state='open', draft=False, user={'login': 'dependabot[bot]'},
                       base=dict(sha=BASE, ref='main', repo=repo),
                       head=dict(sha=HEAD, ref='dependabot/github_actions/group', repo=repo))
        self.responses = {
            f'repos/{REPO}/pulls/17': self.pr,
            f'repos/{NAME}/releases/latest': dict(tag_name='v7.0.1', draft=False, prerelease=False),
            f'repos/{NAME}/commits/v7.0.1': {'sha': NEW},
            f'repos/{REPO}/git/blobs/{NEW}': dict(encoding='base64', size=len(AFTER),
                                                   content=base64.b64encode(AFTER.encode()).decode()),
        }
        for ref, sha in ((BASE, OLD), (HEAD, NEW)):
            self.responses[f'repos/{REPO}/git/trees/{ref}?recursive=1'] = dict(
                truncated=False, tree=[dict(type='blob', path=FILE, mode='100644', sha=sha)])
        api = patch.object(pins, 'api', side_effect=self.responses.__getitem__)
        api.start()
        self.addCleanup(api.stop)

    def validate(self):
        with patch.object(Path, 'read_bytes', return_value=BEFORE.encode()):
            return pins.validate(self.run, REPO, BASE)

    def test_checked_major_upgrade_and_repeated_pins(self):
        self.assertEqual(self.validate(), (17, HEAD))
        pins.check_pins(BEFORE * 2, AFTER * 2, {})

    def test_no_other_edits(self):
        for candidate in (AFTER + '  - run: echo extra\n', AFTER.replace(NAME, 'other/checkout'),
                          AFTER.replace(NEW, '9' * 40), AFTER.replace(NEW, 'v7'),
                          AFTER.replace('v7.', 'v4.'), AFTER.replace('v7.0.1', 'v7.0.2'),
                          AFTER.replace('\n','\r\n'), AFTER.replace('uses:', 'run:')):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                pins.check_pins(BEFORE, candidate, {})

    def test_prerelease(self):
        self.responses[f'repos/{NAME}/releases/latest']['prerelease'] = True
        with self.assertRaises(ValueError):
            self.validate()

    def test_failed_stale_external_or_nonbot_requests(self):
        for obj, key, value in ((self.run, 'conclusion', 'failure'), (self.run, 'path', 'other.yml'),
                                (self.pr['head'], 'sha', BASE), (self.pr['base'], 'sha', HEAD),
                                (self.pr['head'], 'repo', {'full_name': 'other/fork'}),
                                (self.pr, 'user', {'login': 'someone'}), (self.pr, 'draft', True)):
            with self.subTest(key=key), patch.dict(obj, {key:value}), self.assertRaises(ValueError):
                self.validate()

    def test_incomplete_tree_extra_files_or_mode_change(self):
        t = self.responses[f'repos/{REPO}/git/trees/{HEAD}?recursive=1']
        for change in (dict(truncated=True), dict(tree=[]), dict(tree=[dict(t['tree'][0], mode='100755')]),
                       dict(tree=t['tree'] + [dict(t['tree'][0], path='scripts/extra.py')])):
            with patch.dict(t, change), self.assertRaises(ValueError):
                self.validate()
