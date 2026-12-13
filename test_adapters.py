import json
import unittest
from unittest.mock import patch

from modules import adapters


class OpenAILocal(unittest.TestCase):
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
    def test_rejects_incomplete_or_invalid_replies(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        for data in ({}, {'choices': []},
                     {'choices': [{'message': {'content': ''}, 'finish_reason': 'stop'}]},
                     {'choices': [{'message': {'content': 'partial'}, 'finish_reason': 'length'}]}):
            response.read.return_value = json.dumps(data).encode()
            with self.subTest(data=data), self.assertRaises(ValueError):
                adapters.generate('openai-local', 'demo', 'prompt')

    @patch('modules.openai_local.http.client.HTTPConnection')
    def test_rejects_remote_names_and_images_before_connecting(self, connection):
        for model in ('demo:cloud', 'demo-cloud', 'two words', ''):
            with self.subTest(model=model), self.assertRaises(ValueError):
                adapters.generate('openai-local', model, 'prompt')
        with self.assertRaises(ValueError):
            adapters.generate('openai-local', 'demo', 'prompt', image=b'png')
        connection.assert_not_called()
