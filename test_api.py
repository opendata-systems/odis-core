from contextlib import redirect_stderr, redirect_stdout
import http.client
import io
import json
import os
from pathlib import Path
from threading import Thread
import tempfile
import unittest
from unittest.mock import patch

import odis
from modules import api


class LocalAPI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'notebook'
        self.token = 'local-test-token-' + 'x' * 32
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'add', 'private note']), 0)
        self.server = api.make_server(self.home / 'memory.sqlite3', 0, self.token, 'test')
        self.port = self.server.server_port
        self.worker = Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join(3)

    def request(self, path, token=None, method='GET'):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        headers = {} if token is None else {'Authorization': 'Bearer ' + token}
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        body = response.read()
        result = response.status, dict(response.getheaders()), json.loads(body)
        connection.close()
        return result

    def test_health_and_security_headers(self):
        status, headers, body = self.request('/health')
        self.assertEqual((status, body), (200, {'status': 'ok', 'version': 'test'}))
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(headers['Content-Type'], 'application/json')

    def test_status_requires_token_and_omits_content(self):
        for token in (None, 'x' * 32):
            status, headers, body = self.request('/v1/status', token)
            self.assertEqual((status, body), (401, {'error': 'unauthorized'}))
            self.assertEqual(headers['WWW-Authenticate'], 'Bearer')
        status, _, body = self.request('/v1/status', self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body['counts'], {'notes': 1, 'plans': 0, 'runs': 0})
        self.assertIsNone(body['latest_run_utc'])
        self.assertNotIn('private', json.dumps(body))

    def test_read_only_and_unknown_routes(self):
        self.assertEqual(self.request('/v1/status', self.token, 'POST')[0], 405)
        self.assertEqual(self.request('/missing')[0], 404)
        self.assertEqual(self.server.server_address[0], '127.0.0.1')


class ServeCommand(unittest.TestCase):
    def test_token_required_before_creating_notebook(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'unused'
            stream = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), redirect_stdout(stream), redirect_stderr(stream):
                self.assertEqual(odis.main(['--home', str(home), 'serve']), 1)
            self.assertFalse(home.exists())
            self.assertNotIn(str(home), stream.getvalue())

    def test_valid_command_initializes_then_serves(self):
        with tempfile.TemporaryDirectory() as tmp, patch('odis.api.serve') as serve:
            home = Path(tmp) / 'notebook'
            token = 't' * 32
            with patch.dict(os.environ, {'ODIS_API_TOKEN': token}, clear=True):
                self.assertEqual(odis.main(['--home', str(home), 'serve', '--port', '8765']), 0)
            serve.assert_called_once_with(home / 'memory.sqlite3', 8765, token, '0.14.0')
            self.assertTrue((home / 'memory.sqlite3').is_file())
