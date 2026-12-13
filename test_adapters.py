from contextlib import redirect_stderr, redirect_stdout
import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from modules import adapters
import odis


class OpenAILocal(unittest.TestCase):
    def test_capability_registry_and_offline_cli_inventory(self):
        self.assertTrue(adapters.supports('ollama', 'text'))
        self.assertTrue(adapters.supports('ollama', 'vision'))
        self.assertTrue(adapters.supports('openai-local', 'text'))
        self.assertTrue(adapters.supports('openai-local', 'vision'))
        with self.assertRaises(ValueError):
            adapters.supports('missing', 'text')
        with self.assertRaises(ValueError):
            adapters.supports('ollama', 'audio')
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'unused'
            stream = io.StringIO()
            with redirect_stdout(stream):
                self.assertEqual(
                    odis.main(['--home', str(home), 'adapter-list']), 0)
            report = json.loads(stream.getvalue())
            self.assertEqual([row['name'] for row in report], list(adapters.NAMES))
            self.assertEqual(report[0]['host'], '127.0.0.1')
            self.assertEqual(report[0]['port'], 11434)
            self.assertTrue(report[0]['vision'])
            self.assertEqual(report[1]['port'], 8080)
            self.assertTrue(report[1]['vision'])
            self.assertFalse(home.exists())

    def test_adapter_check_requires_consent_and_omits_reply_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'unused'
            stream = io.StringIO()
            with patch('odis.generate') as generate, \
                    redirect_stdout(stream), redirect_stderr(stream):
                self.assertEqual(odis.main([
                    '--home', str(home), 'adapter-check',
                    '--adapter', 'openai-local', '--model', 'demo']), 1)
            generate.assert_not_called()
            self.assertIn('--allow-local', stream.getvalue())
            stream = io.StringIO()
            with patch('odis.generate', return_value='sensitive reply') as generate, \
                    redirect_stdout(stream), redirect_stderr(stream):
                self.assertEqual(odis.main([
                    '--home', str(home), 'adapter-check',
                    '--adapter', 'openai-local', '--model', 'private-model',
                    '--allow-local']), 0)
            generate.assert_called_once_with(
                'openai-local', 'private-model', 'Reply with the word ODIS.')
            report = json.loads(stream.getvalue())
            self.assertEqual(report, {
                'adapter': 'openai-local', 'text': 'passed'})
            self.assertNotIn('sensitive', stream.getvalue())
            self.assertNotIn('private-model', stream.getvalue())
            stream = io.StringIO()
            with patch('odis.generate', side_effect=TimeoutError('sensitive detail')), \
                    redirect_stdout(stream), redirect_stderr(stream):
                self.assertEqual(odis.main([
                    '--home', str(home), 'adapter-check',
                    '--adapter', 'ollama', '--model', 'private-model',
                    '--allow-local']), 1)
            self.assertEqual(stream.getvalue(), 'Local adapter check failed\n')
            self.assertNotIn('sensitive', stream.getvalue())
            self.assertNotIn('private-model', stream.getvalue())
            self.assertFalse(home.exists())

    def test_adapter_check_uses_registry_for_synthetic_vision(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / 'unused'
            stream = io.StringIO()
            with patch('odis.generate', return_value='sensitive vision reply') as generate, \
                    redirect_stdout(stream), redirect_stderr(stream):
                self.assertEqual(odis.main([
                    '--home', str(home), 'adapter-check',
                    '--adapter', 'openai-local', '--model', 'private-model',
                    '--modality', 'vision', '--allow-local']), 0)
            call = generate.call_args
            self.assertEqual(
                call.args, ('openai-local', 'private-model', 'Name the dominant color.'))
            self.assertTrue(call.kwargs['image'].startswith(b'\x89PNG\r\n\x1a\n'))
            report = json.loads(stream.getvalue())
            self.assertEqual(report, {'adapter': 'openai-local', 'vision': 'passed'})
            self.assertNotIn('sensitive', stream.getvalue())
            self.assertNotIn('private-model', stream.getvalue())
            self.assertFalse(home.exists())

    @patch('modules.openai_local.http.client.HTTPConnection')
    def test_loopback_chat_request(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({
            'choices': [{'message': {'content': 'local answer'}, 'finish_reason': 'stop'}]
        }).encode()
        self.assertEqual(adapters.generate('openai-local', 'demo', 'Private prompt'),
                         'local answer')
        connection.assert_called_once_with('127.0.0.1', 8080, timeout=90)
        request = connection.return_value.request.call_args.args
        self.assertEqual(request[0:2], ('POST', '/v1/chat/completions'))
        payload = json.loads(request[2])
        self.assertEqual(payload, {'model': 'demo',
                                   'messages': [{'role': 'user', 'content': 'Private prompt'}],
                                   'stream': False})
        connection.return_value.close.assert_called_once()

    @patch('modules.openai_local.http.client.HTTPConnection')
    def test_loopback_vision_request(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({
            'choices': [{'message': {'content': 'red'}, 'finish_reason': 'stop'}]
        }).encode()
        image = b'private metadata-free png'
        self.assertEqual(
            adapters.generate('openai-local', 'vision-model', 'Which color?', image=image),
            'red')
        payload = json.loads(connection.return_value.request.call_args.args[2])
        self.assertEqual(payload, {
            'model': 'vision-model',
            'messages': [{'role': 'user', 'content': [
                {'type': 'text', 'text': 'Which color?'},
                {'type': 'image_url', 'image_url': {'url':
                    'data:image/png;base64,' + base64.b64encode(image).decode('ascii')}}]}],
            'stream': False})

    @patch('modules.openai_local.http.client.HTTPConnection')
    def test_rejects_incomplete_or_invalid_replies(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        for data in ({}, {'choices': []},
                     {'choices': [{'message': {'content': 'missing reason'}}]},
                     {'error': {'message': 'private'},
                      'choices': [{'message': {'content': 'answer'},
                                   'finish_reason': 'stop'}]},
                     {'choices': [{'message': {'content': ''}, 'finish_reason': 'stop'}]},
                     {'choices': [{'message': {'content': 'partial'}, 'finish_reason': 'length'}]}):
            response.read.return_value = json.dumps(data).encode()
            with self.subTest(data=data), self.assertRaises(ValueError):
                adapters.generate('openai-local', 'demo', 'prompt')

    @patch('modules.openai_local.http.client.HTTPConnection')
    def test_rejects_remote_names_before_connecting(self, connection):
        for model in ('demo:cloud', 'demo-cloud', 'two words', ''):
            with self.subTest(model=model), self.assertRaises(ValueError):
                adapters.generate('openai-local', model, 'prompt')
        connection.assert_not_called()
