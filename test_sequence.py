import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import call, patch

import odis


class Sequence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.plans = []
        for key in ['1', '2', '3']:
            self.cli('add', 'source ' + key)
            self.plans.append(json.loads(self.cli('plan', 'summary', key, '--model', 'demo')))
        self.tokens = [plan['sha256'] for plan in self.plans]
        self.args = ['sequence', '1', '2', '3', '--allow-local']
        self.generate = self.enterContext(patch('odis.generate', return_value='answer'))

    def cli(self, *args, code=0):
        out = io.StringIO()
        self.err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(self.err):
            self.assertEqual(odis.main(['--home', str(self.home), *args]), code)
        return out.getvalue()

    def test_order_and_no_chaining(self):
        self.generate.return_value = 'untrusted\n\x1b[31m'
        with patch('builtins.input', side_effect=self.tokens):
            output = self.cli('sequence', '1', '2', '3', '--allow-local')
        self.assertNotIn('\x1b', output)
        self.assertEqual([json.loads(line)['plan'] for line in output.splitlines()], [1, 2, 3])
        self.assertEqual(self.generate.call_args_list,
                         [call('ollama', 'demo', plan['prompt']) for plan in self.plans])
        self.assertEqual(json.loads(self.cli('history')), [])

    def test_preflight(self):
        for args in [('1',), ('1', '2', '--allow-local', '--save-response'),
                     ('1', '1', '--allow-local'), ('1', '99', '--allow-local'),
                     (*map(str, range(1, 10)), '--allow-local')]:
            with patch('builtins.input') as confirm:
                self.cli('sequence', *args, code=1)
                confirm.assert_not_called()
        self.generate.assert_not_called()

    def test_cancel_and_keep_first(self):
        with patch('builtins.input', side_effect=[self.tokens[0], '']):
            self.cli(*self.args, '--record', code=130)
        self.generate.assert_called_once()
        self.assertNotIn('Step 3', self.err.getvalue())
        self.assertIn('sequence  cancelled', self.cli('audit'))
        self.assertIsNone(json.loads(self.cli('export', '1', '--include-response'))[0]['response'])

    def test_interrupt_or_eof(self):
        for reason in [EOFError, KeyboardInterrupt]:
            with patch('builtins.input', side_effect=reason):
                self.cli(*self.args, code=130)
        self.generate.assert_not_called()

    def test_wrong_approval(self):
        with patch('builtins.input', side_effect=[self.tokens[0], self.tokens[0]]):
            self.cli(*self.args, code=1)
        self.generate.assert_called_once()
        self.assertIn('sequence  denied', self.cli('audit'))

    def test_timeout_keeps_only_completed_records(self):
        self.generate.side_effect = ['first', TimeoutError()]
        with patch('builtins.input', side_effect=self.tokens) as confirm:
            self.cli(*self.args, '--record', '--save-response', code=1)
        self.assertEqual(confirm.call_count, 2)
        self.assertEqual(len(json.loads(self.cli('history'))), 1)
        self.assertEqual(json.loads(self.cli('export', '1', '--include-response'))[0]['response'], 'first')
        log = self.cli('audit')
        self.assertIn('sequence  error', log)
        self.assertNotIn('first', log)
        self.assertNotIn(self.tokens[0], log)

    def test_edit_during_review(self):
        def edit():
            db = sqlite3.connect(self.home / 'memory.sqlite3')
            with db:
                db.execute("UPDATE notes SET body='edited' WHERE id=1")
            db.close()
            return self.tokens[0]

        with patch('builtins.input', side_effect=edit):
            self.cli(*self.args, code=1)
        self.generate.assert_not_called()

    def test_existing_plan_with_unsupported_model(self):
        from contextlib import closing
        from modules import plans

        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            _, digest = plans.prepare(db, 'summary', 'old:cloud', [3])
            db.execute("UPDATE plans SET model='old:cloud',digest=? WHERE id=3", (digest,))
        self.assertEqual(json.loads(self.cli('preview', '3'))['model'], 'old:cloud')
        with patch('builtins.input') as confirm:
            self.cli(*self.args, code=1)
            confirm.assert_not_called()
        self.generate.assert_not_called()
