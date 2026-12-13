from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import odis
from modules import collector


class Collector(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.path = self.folder / 'agent.json'
        self.token = 'secret-' + 'x' * 36
        self.path.write_text(json.dumps({'asset': 7, 'token': self.token}), encoding='utf-8')
        if os.name == 'posix':
            self.path.chmod(0o600)

    @patch('modules.collector.http.client.HTTPConnection')
    @patch('modules.collector.secrets.token_urlsafe', return_value='event-' + 'y' * 32)
    def test_sends_fixed_loopback_request_without_leaking(self, random_token, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 202
        response.read.return_value = json.dumps({
            'asset': 7, 'received_utc': '2026-01-01 00:00:00',
            'accepted': True, 'duplicate': False,
        }).encode()
        output = collector.heartbeat(self.path, 9999)
        self.assertEqual(output, 'Heartbeat accepted for asset 7')
        connection.assert_called_once_with('127.0.0.1', 9999, timeout=5)
        method, path, body, headers = connection.return_value.request.call_args.args
        self.assertEqual((method, path, body), ('POST', '/v1/assets/7/heartbeat', b''))
        self.assertEqual(headers['Authorization'], 'Bearer ' + self.token)
        self.assertEqual(headers['Idempotency-Key'], 'event-' + 'y' * 32)
        self.assertNotIn(self.token, output)
        self.assertNotIn(str(self.path), output)
        connection.return_value.close.assert_called_once()

    @patch('modules.collector.http.client.HTTPConnection')
    def test_rejects_credentials_and_unexpected_replies(self, connection):
        response = connection.return_value.getresponse.return_value
        for status, data in ((401, {'error': 'unauthorized'}),
                             (200, {'asset': 7}),
                             (202, {'asset': 7, 'received_utc': 'now',
                                    'accepted': False, 'duplicate': True})):
            response.status = status
            response.read.return_value = json.dumps(data).encode()
            with self.subTest(status=status, data=data), self.assertRaises(ValueError):
                collector.heartbeat(self.path)

    def test_credential_validation_and_permissions(self):
        bad = ({}, {'asset': True, 'token': self.token},
               {'asset': 1, 'token': 'short'},
               {'asset': 1, 'token': self.token, 'extra': 1})
        for index, data in enumerate(bad):
            path = self.folder / f'bad-{index}.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            if os.name == 'posix':
                path.chmod(0o600)
            with self.subTest(data=data), self.assertRaises(ValueError):
                collector.heartbeat(path)
        with self.assertRaises(ValueError):
            collector.heartbeat(self.folder / 'missing.json')
        duplicate = self.folder / 'duplicate.json'
        duplicate.write_text('{"asset":1,"asset":2,"token":"' + self.token + '"}',
                             encoding='utf-8')
        if os.name == 'posix':
            duplicate.chmod(0o600)
        with self.assertRaises(ValueError):
            collector.heartbeat(duplicate)
        if os.name == 'posix':
            self.path.chmod(0o640)
            with self.assertRaisesRegex(ValueError, 'group or others'):
                collector.heartbeat(self.path)

    @patch('odis.collector.heartbeat', return_value='Heartbeat accepted for asset 7')
    def test_cli_does_not_open_notebook_or_print_credential(self, heartbeat):
        unused = self.folder / 'unused'
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(odis.main(['--home', str(unused), 'agent-heartbeat',
                                        str(self.path), '--port', '9999']), 0)
        heartbeat.assert_called_once_with(self.path, 9999)
        self.assertFalse(unused.exists())
        self.assertNotIn(self.token, output.getvalue())
        self.assertNotIn(str(self.path), output.getvalue())
