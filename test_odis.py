import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch
import odis


class Notebook(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name

    def call(self, *args, code=0):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            self.assertEqual(odis.main(['--home', self.home, *args]), code)
        return buf.getvalue()

    def test_storage(self):
        self.call('add', "Локальный тест")
        self.assertIn("Локальный тест", self.call('list'))
        self.assertEqual(json.loads(self.call('analyze', '1'))['words'], 2)

    def test_bad_input(self):
        self.call('add', ' ', code=1)
        self.call('analyze', '42', code=1)
        self.assertIn('analyze  error', self.call('audit'))

    @patch('modules.ollama.http.client.HTTPConnection')
    def test_denied(self, connection):
        self.call('add', 'secret')
        self.call('ask', '1', 'why', '--model', 'demo', code=1)
        connection.assert_not_called()
        log = self.call('audit')
        self.assertIn('ask  denied', log)
        self.assertNotIn('secret', log)

    @patch('modules.ollama.http.client.HTTPConnection')
    def test_only_selected_note(self, connection):
        self.call('add', 'first')
        self.call('add', 'second')
        conn = connection.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"response":"answer","done":true}'
        reply = self.call('ask', '2', 'why', '--model', 'demo', '--allow-local')
        self.assertEqual(reply.strip(), 'answer')
        connection.assert_called_once_with('127.0.0.1', 11434, timeout=90)
        sent = json.loads(conn.request.call_args.args[2])
        self.assertIn('second', sent['prompt'])
        self.assertNotIn('first', sent['prompt'])
        self.assertFalse(sent['stream'])

    @patch('modules.ollama.http.client.HTTPConnection')
    def test_no_redirect(self, connection):
        self.call('add', 'first')
        connection.return_value.getresponse.return_value.status = 302
        self.call('ask', '1', 'why', '--model', 'demo', '--allow-local', code=1)
        self.assertEqual(connection.return_value.request.call_count, 1)

    @patch('odis.generate')
    def test_review_and_execute(self, generate):
        for text in ['first', 'other', 'третья']:
            self.call('add', text)
        plan = json.loads(self.call('plan', 'compare', '3', '1', '--model', 'demo'))
        self.assertIn('третья', plan['prompt'])
        self.assertNotIn('other', plan['prompt'])
        self.assertIn('compare', self.call('plans'))
        self.assertEqual(plan, json.loads(self.call('preview', '1')))
        generate.assert_not_called()
        generate.return_value = 'answer'
        self.assertEqual(self.call('run', '1', '--approve', plan['sha256'], '--allow-local').strip(), 'answer')
        generate.assert_called_once_with('ollama', 'demo', plan['prompt'])
        self.assertNotIn('третья', self.call('audit'))

    @patch('odis.generate')
    def test_approval_binding(self, generate):
        self.call('add', 'first')
        token = json.loads(self.call('plan', 'summary', '1', '--model', 'a'))['sha256']
        self.call('plan', 'summary', '1', '--model', 'b')
        self.call('run', '1', '--approve', token, code=1)
        self.call('run', '2', '--approve', token, '--allow-local', code=1)
        self.call('run', '1', '--allow-local', code=1)
        self.assertIn('run  denied', self.call('audit'))
        generate.assert_not_called()

    @patch('odis.generate')
    def test_changed_source(self, generate):
        self.call('add', 'before')
        token = json.loads(self.call('plan', 'summary', '1', '--model', 'a'))['sha256']
        db = odis.sqlite3.connect(odis.Path(self.home) / 'memory.sqlite3')
        db.execute("UPDATE notes SET body='after'")
        db.commit()
        db.close()
        self.assertIn('changed', self.call('run', '1', '--approve', token, '--allow-local', code=1))
        generate.assert_not_called()

    def test_plan_validation(self):
        self.call('add', 'first')
        self.call('add', 'x' * 33000)
        for ids in [('1',), ('1', '1'), ('1', '3'), ('1', '2')]:
            self.call('plan', 'compare', *ids, '--model', 'demo', code=1)
        self.assertFalse(self.call('plans').strip())

    @patch('modules.ollama.http.client.HTTPConnection')
    def test_timeout_after_approval(self, connection):
        self.call('add', 'private text')
        digest = json.loads(self.call('plan', 'summary', '1', '--model', 'test'))['sha256']
        connection.return_value.getresponse.side_effect = TimeoutError('timed out')
        self.call('run', '1', '--allow-local', '--approve', digest, code=1)
        connection.return_value.close.assert_called_once()
        log = self.call('audit')
        self.assertIn('run  error', log)
        self.assertNotIn('private text', log)
        self.assertNotIn(digest, log)

    def approved(self):
        self.call('add', 'private source')
        plan = json.loads(self.call('plan', 'summary', '1', '--model', 'demo'))
        return ['run', '1', '--allow-local', '--approve', plan['sha256']]

    @patch('odis.generate', return_value='private answer')
    def test_history_default(self, generate):
        args = self.approved()
        self.call(*args, '--save-response', code=1)
        generate.assert_not_called()
        self.call(*args)
        self.assertEqual(json.loads(self.call('history')), [])
        self.call(*args, '--record')
        row = json.loads(self.call('export', '1', '--include-response'))[0]
        self.assertIsNone(row['response'])
        self.assertEqual(row['plan_id'], 1)

    @patch('odis.generate', side_effect=['one', 'two'])
    def test_selective_export(self, generate):
        args = self.approved()
        for _ in range(2):
            self.call(*args, '--record', '--save-response')
        self.assertNotIn('response', self.call('history'))
        self.assertNotIn('response', self.call('export', '2'))
        result = self.call('export', '2', '--include-response')
        self.assertNotIn('private source', result)
        self.assertEqual([r['response'] for r in json.loads(result)], ['two'])
        self.call('export', '1', '99', code=1)
        self.call('export', '1', '1', code=1)

    @patch('odis.generate', side_effect=TimeoutError())
    def test_failed_run_not_recorded(self, generate):
        self.call(*self.approved(), '--record', code=1)
        self.assertEqual(json.loads(self.call('history')), [])

    @patch('odis.generate', side_effect=['one', 'two', 'three'])
    def test_clear_selected_responses(self, generate):
        args = self.approved()
        for _ in range(3):
            self.call(*args, '--record', '--save-response')
        metadata = self.call('history')
        before = self.call('export', '1', '2', '3', '--include-response')
        preview = self.call('clear-responses', '3', '1')
        self.assertEqual(json.loads(preview), {'mode': 'preview', 'run_ids': [1, 3]})
        self.assertEqual(before, self.call('export', '1', '2', '3', '--include-response'))
        result = self.call('clear-responses', '3', '1', '--confirm')
        self.assertEqual(json.loads(result), {'mode': 'cleared', 'run_ids': [1, 3]})
        self.assertEqual(metadata, self.call('history'))
        rows = json.loads(self.call('export', '1', '2', '3', '--include-response'))
        self.assertEqual([row['response'] for row in rows], [None, 'two', None])
        self.assertEqual(json.loads(self.call('clear-responses', '1', '--confirm'))['run_ids'], [])
        self.assertNotIn('response', self.call('export', '1'))
        self.assertNotIn('one', self.call('audit'))
        self.assertEqual(generate.call_count, 3)

    @patch('odis.generate', return_value='preserved')
    def test_invalid_clear_is_atomic(self, generate):
        self.call(*self.approved(), '--record', '--save-response')
        for ids in [('1', '42'), ('1', '1'), tuple(map(str, range(1, 52)))]:
            self.call('clear-responses', *ids, '--confirm', code=1)
        with self.assertRaises(SystemExit):
            self.call('clear-responses', '1', '--conf')
        self.assertIn('preserved', self.call('export', '1', '--include-response'))

    @patch('odis.generate', return_value='ephemeral')
    def test_metadata_only_clear(self, generate):
        self.call(*self.approved(), '--record')
        self.assertEqual(json.loads(self.call('clear-responses', '1'))['run_ids'], [])
        self.assertEqual(len(json.loads(self.call('history'))), 1)

    def test_model_validation_before_saving(self):
        self.call('add', 'source')
        for name in ['model:cloud', 'demo-CLOUD', 'two words']:
            self.call('plan', 'summary', '1', '--model', name, code=1)
        self.assertEqual(self.call('plans').strip(), '')

    @patch('odis.generate', return_value='local answer')
    def test_openai_local_plan_binds_adapter(self, generate):
        self.call('add', 'local source')
        plan = json.loads(self.call('plan', 'summary', '1', '--model', 'demo',
                                    '--adapter', 'openai-local'))
        self.assertEqual(plan['adapter'], 'openai-local')
        self.call('run', '1', '--allow-local', '--approve', plan['sha256'], '--record')
        generate.assert_called_once_with('openai-local', 'demo', plan['prompt'])
        row = json.loads(self.call('history'))[0]
        self.assertEqual(row['adapter'], 'openai-local')
        db = odis.sqlite3.connect(odis.Path(self.home) / 'memory.sqlite3')
        with db:
            db.execute("UPDATE plans SET adapter='ollama' WHERE id=1")
        db.close()
        self.call('preview', '1', code=1)

    def test_legacy_plan_defaults_to_ollama(self):
        from modules import plans

        path = odis.Path(self.home) / 'legacy.sqlite3'
        db = odis.sqlite3.connect(path)
        db.executescript('''
            CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE plans(id INTEGER PRIMARY KEY, task TEXT NOT NULL, model TEXT NOT NULL,
                note_ids TEXT NOT NULL, digest TEXT NOT NULL,
                created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            INSERT INTO notes(id,body) VALUES (1,'legacy source');
        ''')
        _, digest = plans.prepare(db, 'summary', 'legacy', [1])
        db.execute('''INSERT INTO plans(task,model,note_ids,digest)
                      VALUES ('summary','legacy','[1]',?)''', (digest,))
        plans.initialize(db)
        adapter, model, _, current = plans.load(db, 1)
        db.close()
        self.assertEqual((adapter, model, current), ('ollama', 'legacy', digest))

    @patch('modules.ollama.http.client.HTTPConnection')
    def test_partial_response_never_recorded(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"done":true,"done_reason":"length","response":"partial"}'
        output = self.call(*self.approved(), '--record', '--save-response', code=1)
        self.assertNotIn('partial', output)
        self.assertEqual(json.loads(self.call('history')), [])
        self.assertIn('run  error', self.call('audit'))
