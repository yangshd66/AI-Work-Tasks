"""Exercise release preparation with local clones only, never a real release."""
from contextlib import ExitStack, redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from desktop import release_merge


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, check=True, capture_output=True,
                          encoding='utf-8', timeout=20).stdout.strip()


def commit(root, filename, text):
    (root / filename).write_text(text + '\n', encoding='utf-8')
    git(root, 'add', '--', filename)
    git(root, 'commit', '-qm', text)
    return git(root, 'rev-parse', 'HEAD')


class ReleaseMergeTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(redirect_stdout(io.StringIO()))
        self.base = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.remote = self.base / 'remote.git'
        self.root = self.base / 'source clone'
        # A parent Git hook can export an index, worktree, hooks or credentials.
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        config = self.base / 'gitconfig'
        config.write_text('[user]\nname = Release Test\nemail = test@example.invalid\n'
                          '[init]\ndefaultBranch = master\n', encoding='utf-8')
        env.update(GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM='1',
                   GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='file')
        stack.enter_context(patch.dict(os.environ, env, clear=True))
        stack.enter_context(patch.object(release_merge, 'check_origin', return_value=None))
        git(self.base, 'init', '--bare', str(self.remote))
        git(self.base, 'clone', str(self.remote), str(self.root))
        self.initial = commit(self.root, 'README.md', 'original')
        git(self.root, 'push', '-u', 'origin', 'master')

    def dev(self, branch='1.0/dev', filename='feature.txt'):
        git(self.root, 'checkout', '-b', branch)
        revision = commit(self.root, filename, 'feature')
        git(self.root, 'push', '-u', 'origin', branch)
        return revision

    def update_homepage(self):
        peer = self.base / 'peer'
        git(self.base, 'clone', str(self.remote), str(peer))
        revision = commit(peer, 'README.md', 'new download links')
        git(peer, 'push', 'origin', 'master')
        return revision

    def assert_source(self, branch, revision):
        self.assertEqual(git(self.root, 'branch', '--show-current'), branch)
        self.assertEqual(git(self.root, 'rev-parse', 'HEAD'), revision)
        self.assertEqual(git(self.root, 'status', '--porcelain'), '')
        self.assertEqual(git(self.remote, 'rev-parse', branch), revision)
        self.assertEqual(git(self.root, 'worktree', 'list', '--porcelain').count('worktree '), 1)

    def test_fast_forward_after_build_preserves_dev_checkout(self):
        source = self.dev()
        with release_merge.prepare(self.root) as plan:
            self.assertEqual(plan.branch, '1.0/dev')
            self.assertEqual(plan.revision, source)
            self.assertNotEqual(plan.root.resolve(), self.root)
            self.assertEqual(git(plan.root, 'rev-parse', 'HEAD'), source)
            self.assertEqual(git(self.remote, 'rev-parse', 'master'), self.initial)
            plan.push()
        self.assertFalse(plan.root.exists())
        self.assert_source('1.0/dev', source)
        self.assertEqual(git(self.remote, 'rev-parse', 'master'), source)
        self.assertEqual(git(self.root, 'rev-parse', 'master'), source)

    def test_merge_includes_remote_homepage_and_dev_with_both_parents(self):
        source = self.dev('1.1/dev')
        homepage = self.update_homepage()
        with release_merge.prepare(self.root) as plan:
            self.assertEqual(plan.branch, '1.1/dev')
            self.assertEqual(git(plan.root, 'rev-parse', 'HEAD'), plan.revision)
            self.assertEqual(git(plan.root, 'show', '-s', '--format=%P'), f'{homepage} {source}')
            self.assertEqual(git(plan.root, 'show', 'HEAD:README.md'), 'new download links')
            self.assertEqual(git(plan.root, 'show', 'HEAD:feature.txt'), 'feature')
            self.assertEqual(git(self.remote, 'rev-parse', 'master'), homepage)
            plan.push()
        self.assertFalse(plan.root.exists())
        self.assert_source('1.1/dev', source)
        self.assertEqual(git(self.remote, 'rev-parse', 'master'), plan.revision)
        self.assertEqual(git(self.root, 'rev-parse', 'master'), plan.revision)

    def test_conflict_reports_file_and_discards_temporary_tree(self):
        source = self.dev(filename='README.md')
        homepage = self.update_homepage()
        with self.assertRaises(SystemExit) as failure:
            with release_merge.prepare(self.root):
                self.fail('conflicting checkout reached build')
        self.assertIn('冲突', str(failure.exception))
        self.assertIn('README.md', str(failure.exception))
        self.assertEqual(git(self.remote, 'rev-parse', 'master'), homepage)
        self.assert_source('1.0/dev', source)

    def test_uncommitted_work_is_preserved(self):
        self.dev()
        path = self.root / 'README.md'
        path.write_text('unsaved', encoding='utf-8')
        with self.assertRaises(SystemExit):
            with release_merge.prepare(self.root):
                self.fail('dirty checkout reached build')
        self.assertEqual(path.read_text(encoding='utf-8'), 'unsaved')
        self.assertEqual(git(self.remote, 'rev-parse', 'master'), self.initial)

    def test_unpushed_commit_is_not_published(self):
        source = self.dev()
        local = commit(self.root, 'local.txt', 'private')
        with self.assertRaises(SystemExit):
            with release_merge.prepare(self.root):
                self.fail('unpushed checkout reached build')
        self.assertEqual(git(self.root, 'rev-parse', 'HEAD'), local)
        self.assertEqual(git(self.remote, 'rev-parse', '1.0/dev'), source)
        self.assertEqual(git(self.remote, 'rev-parse', 'master'), self.initial)

    def test_failed_build_leaves_master_untouched(self):
        source = self.dev()
        with self.assertRaisesRegex(SystemExit, 'build failed'):
            with release_merge.prepare(self.root) as plan:
                raise SystemExit('build failed')
        self.assertFalse(plan.root.exists())
        self.assert_source('1.0/dev', source)
        self.assertEqual(git(self.remote, 'rev-parse', 'master'), self.initial)
        self.assertEqual(git(self.root, 'rev-parse', 'master'), self.initial)

    def test_concurrent_master_change_cannot_be_overwritten(self):
        source = self.dev()
        with release_merge.prepare(self.root) as plan:
            newer = self.update_homepage()
            with self.assertRaises(SystemExit):
                plan.push()
        self.assertFalse(plan.root.exists())
        self.assert_source('1.0/dev', source)
        self.assertEqual(git(self.remote, 'rev-parse', 'master'), newer)

    def test_clean_master_uses_original_checkout(self):
        with release_merge.prepare(self.root) as plan:
            self.assertEqual(plan.root.resolve(), self.root)
            self.assertEqual(plan.branch, 'master')
            self.assertEqual(plan.revision, self.initial)
            plan.push()
        self.assert_source('master', self.initial)
