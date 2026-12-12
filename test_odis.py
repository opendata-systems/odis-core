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

    @patch('odis.http.client.HTTPConnection')
    def test_denied(self, connection):
        self.call('add', 'secret')
        self.call('ask', '1', 'why', '--model', 'demo', code=1)
        connection.assert_not_called()
        log = self.call('audit')
        self.assertIn('ask  denied', log)
        self.assertNotIn('secret', log)

    @patch('odis.http.client.HTTPConnection')
    def test_only_selected_note(self, connection):
        self.call('add', 'first')
        self.call('add', 'second')
        conn = connection.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"response":"answer"}'
        reply = self.call('ask', '2', 'why', '--model', 'demo', '--allow-local')
        self.assertEqual(reply.strip(), 'answer')
        connection.assert_called_once_with('127.0.0.1', 11434, timeout=90)
        sent = json.loads(conn.request.call_args.args[2])
        self.assertIn('second', sent['prompt'])
        self.assertNotIn('first', sent['prompt'])
        self.assertFalse(sent['stream'])

    @patch('odis.http.client.HTTPConnection')
    def test_no_redirect(self, connection):
        self.call('add', 'first')
        connection.return_value.getresponse.return_value.status = 302
        self.call('ask', '1', 'why', '--model', 'demo', '--allow-local', code=1)
        self.assertEqual(connection.return_value.request.call_count, 1)
