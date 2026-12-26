"""Shared fixtures for workflow tests."""
import tempfile
import unittest
from pathlib import Path

from ai_work_tasks import workflow

ALICE = 'gitlab:11:alice'
BOB = 'gitlab:12:bob'
CAROL = 'gitlab:13:carol'
STORY = 'zt-501'
LOCAL = 'local-' + 'f' * 32


def task(key=STORY, **extra):
    base = {'key': key, 'name': '登录页改造', 'project_id': 'team', 'stage': 'dev', 'role': 'dev'}
    if key.startswith('zt-'):
        base.update(id=key[3:], zentao_story_id='88', zentao_project_id='3', zentao_task_id=key[3:])
    base.update(extra)
    return base


class WorkflowCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.product = task(stage='requirement', role='product')
        self.dev = task(stage='dev', role='dev')
        self.qa = task(key='zt-777', name='登录页测试', zentao_story_id='88', stage='test', role='qa')

    def act(self, name, body, *, who=ALICE, on=None):
        return workflow.action(self.root, name, body, task=on if on is not None else self.dev, actor=who)

    def save(self, kind='requirement', title='需求', content='正文', **body):
        return self.act('artifacts', dict(op='save', kind=kind, title=title, content=content, **body))

    def adopt(self, kind, ident, version=1, **body):
        return self.act('artifacts', dict(op='adopt', kind=kind, id=ident, version=version, **body))
