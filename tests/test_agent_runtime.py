"""Protocol foundation tests, without authentication or a model call."""
import pathlib
import sys
import tempfile
import unittest

from ai_work_tasks.integrations.agent_runtime.app_server import AppServerClient, AppServerError, AppServerTurnEvents
from ai_work_tasks.integrations.agent_runtime.commands import build_chat_command
from ai_work_tasks.domain.work_index import group_work, normalize_work_item


class AgentRuntimeTests(unittest.TestCase):
    def test_cli_commands_preserve_arguments(self):
        cmd = build_chat_command('codex', {'thread': 'thread-1'}, 'gpt-test', '/tmp/demo', 'agent', False, '/tmp/codex')
        self.assertEqual(cmd, ['/tmp/codex','exec','resume','--json','--skip-git-repo-check','-m','gpt-test','thread-1','-'])
        self.assertIn('--resume',build_chat_command('claude',{'thread':'thread-1'},'','/tmp/demo','plan',False,'/tmp/claude'))

    def test_app_server_correlation_notifications_and_unanswered_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = pathlib.Path(tmp) / 'fake.py'
            script.write_text("""import json,sys
for line in sys.stdin:
    msg=json.loads(line)
    if msg.get('method')=='initialize':
        print(json.dumps({'id':msg['id'],'result':{'userAgent':'fake'}}),flush=True)
    elif msg.get('method')=='initialized':
        print(json.dumps({'method':'ready','params':{}}),flush=True)
    elif msg.get('method')=='request':
        print(json.dumps({'id':'server-approval','method':'item/commandExecution/requestApproval','params':{}}),flush=True)
        print(json.dumps({'id':msg['id'],'result':msg['params']}),flush=True)
    elif msg.get('method')=='timeout':
        # respond late after the next request; its response must not be used.
        late=msg['id']
    elif msg.get('method')=='next':
        print(json.dumps({'id':late,'result':{'stale':True}}),flush=True)
        print(json.dumps({'id':msg['id'],'result':{'fresh':True}}),flush=True)
""",encoding='utf-8')
            with AppServerClient([sys.executable, str(script)]) as client:
                self.assertEqual(client.initialize()['userAgent'],'fake')
                self.assertEqual(client.next_event(timeout=1)['method'],'ready')
                self.assertEqual(client.request('request',{'a':1}),{'a':1})
                # Incoming approval is not answered implicitly by the transport.
                self.assertEqual(client.next_event(timeout=1)['id'],'server-approval')
                with self.assertRaises(AppServerError):
                    client.request('timeout',timeout=.05)
                self.assertEqual(client.request('next',timeout=1),{'fresh':True})

    def test_stream_isolated_by_turn_and_reconciles_snapshot(self):
        stream=AppServerTurnEvents('thread-1','turn-1')
        def delta(thread, turn, text):
            return {'method':'item/agentMessage/delta','params':{'threadId':thread,'turnId':turn,'itemId':'m1','delta':text}}
        self.assertFalse(stream.apply(delta('other','turn-1','wrong')))
        self.assertTrue(stream.apply(delta('thread-1','turn-1','你')))
        self.assertFalse(stream.apply(delta('thread-1','late','wrong')))
        self.assertTrue(stream.apply(delta('thread-1','turn-1','好')))
        self.assertEqual(stream.text,'你好')
        self.assertTrue(stream.apply({'method':'item/completed','params':{'threadId':'thread-1','turnId':'turn-1','item':{'type':'agentMessage','id':'m1','text':'你好！'}}}))
        self.assertTrue(stream.apply({'method':'turn/completed','params':{'threadId':'thread-1','turn':{'id':'turn-1','status':'completed','items':[]}}}))
        self.assertFalse(stream.apply(delta('thread-1','turn-1','late')))
        self.assertEqual((stream.text,stream.terminal),('你好！','finished'))

    def test_pure_domain_grouping_does_not_mutate_source(self):
        raw = normalize_work_item('task', {'id': '1', 'name': 'Test', 'project_id': '2'})
        domains = {'2': {'name': 'Example', 'products': [{'id': '3', 'name': 'Product'}]}}
        items, groups, warnings = group_work([raw, raw], {'3':'Product'}, domains)
        self.assertEqual(len(items),1)
        self.assertEqual(groups[0]['projects'][0]['item_keys'],['task:1'])
        self.assertNotIn('product_ids', raw)
        self.assertEqual(warnings,[])
