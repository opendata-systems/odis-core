"""Exercise the actual HTTP client on an ephemeral loopback port."""
import base64
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
import unittest
from unittest.mock import patch

import odis


class Transport(unittest.TestCase):
    def request(self, payload, image=None):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length']))
                received.append((self.path, json.loads(body)))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            server.timeout = 2
            worker = Thread(target=server.handle_request, daemon=True)
            worker.start()
            original = http.client.HTTPConnection

            def local(host, port, timeout):
                self.assertEqual((host, port), ('127.0.0.1', 11434))
                return original(host, server.server_port, timeout=2)

            try:
                with patch('modules.ollama.http.client.HTTPConnection', side_effect=local):
                    return odis.generate('ollama', 'test', 'Пример', image=image)
            finally:
                worker.join(3)
                expected = {'model': 'test', 'prompt': 'Пример', 'stream': False}
                if image is not None:
                    expected['images'] = [base64.b64encode(image).decode('ascii')]
                self.assertEqual(received, [('/api/generate', expected)])

    def test_vision_round_trip(self):
        from test_images import png
        self.assertEqual(self.request(b'{"response":"red","done":true}', png()), 'red')

    def test_success(self):
        self.assertEqual(self.request(b'{"response":"hello","done":true,"done_reason":"stop"}'), 'hello')

    def test_invalid(self):
        for payload in (b'not json', b'{"response":false,"done":true}', b'{"response":" ","done":true}',
                        b'{"response":"no flag"}', b'{"response":"partial","done":1}',
                        b'{"response":"partial","done":true,"done_reason":"length"}',
                        b'{"response":"\\ud800","done":true}',
                        b'{"response":"partial","done":false}', b'{"response":"a","done":true,"error":"bad"}'):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.request(payload)

    def test_overflow(self):
        with self.assertRaisesRegex(ValueError, '4 MB'):
            self.request(b'{"response":"ok"}'.ljust(4_000_001))


class OpenAILocalTransport(unittest.TestCase):
    def request(self, image=None):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length']))
                received.append((self.path, json.loads(body)))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({
                    'choices': [{'message': {'content': 'local answer'},
                                 'finish_reason': 'stop'}]
                }).encode())

            def log_message(self, *args):
                pass

        with HTTPServer(('127.0.0.1', 0), Handler) as server:
            server.timeout = 2
            worker = Thread(target=server.handle_request, daemon=True)
            worker.start()
            original = http.client.HTTPConnection

            def local(host, port, timeout):
                self.assertEqual((host, port), ('127.0.0.1', 8080))
                return original(host, server.server_port, timeout=2)

            try:
                with patch('modules.openai_local.http.client.HTTPConnection', side_effect=local):
                    answer = odis.generate(
                        'openai-local', 'test', 'Пример', image=image)
            finally:
                worker.join(3)

        content = 'Пример'
        if image is not None:
            content = [
                {'type': 'text', 'text': 'Пример'},
                {'type': 'image_url', 'image_url': {'url':
                    'data:image/png;base64,' + base64.b64encode(image).decode('ascii')}}]
        expected = {
            'model': 'test',
            'messages': [{'role': 'user', 'content': content}],
            'stream': False,
        }
        self.assertEqual(received, [('/v1/chat/completions', expected)])
        return answer

    def test_text_round_trip(self):
        self.assertEqual(self.request(), 'local answer')

    def test_vision_round_trip(self):
        from test_images import png
        self.assertEqual(self.request(png()), 'local answer')


class LiveOllama(unittest.TestCase):
    def test_installed_model(self):
        import os
        model = os.getenv('ODIS_TEST_LOCAL_MODEL')
        if not model:
            self.skipTest('Set ODIS_TEST_LOCAL_MODEL to opt in to local inference')
        reply = odis.generate('ollama', model, 'Reply with the word ODIS.')
        self.assertTrue(reply.strip(), 'Empty model reply')

    def test_installed_vision_model(self):
        import os
        from test_images import png
        model = os.getenv('ODIS_TEST_LOCAL_VISION_MODEL')
        if not model:
            self.skipTest('Set ODIS_TEST_LOCAL_VISION_MODEL to opt in to vision inference')
        sample = png(width=64, height=64, rows=(b'\0' + b'\xff\0\0' * 64) * 64)
        reply = odis.generate('ollama', model, 'Name the dominant color.', image=sample)
        self.assertTrue(reply.strip(), 'Empty vision model reply')
