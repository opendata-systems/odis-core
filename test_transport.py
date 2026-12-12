"""Exercise the actual HTTP client on an ephemeral loopback port."""
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
import unittest
from unittest.mock import patch

import odis


class Transport(unittest.TestCase):
    def request(self, payload):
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
                    return odis.generate('test', 'Пример')
            finally:
                worker.join(3)
                self.assertEqual(received, [('/api/generate', {
                    'model': 'test', 'prompt': 'Пример', 'stream': False})])

    def test_success(self):
        self.assertEqual(self.request(b'{"response":"hello"}'), 'hello')

    def test_invalid(self):
        for payload in (b'not json', b'{"response":false}'):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.request(payload)

    def test_overflow(self):
        with self.assertRaisesRegex(ValueError, '4 MB'):
            self.request(b'{"response":"ok"}'.ljust(4_000_001))


class LiveOllama(unittest.TestCase):
    def test_installed_model(self):
        import os
        model = os.getenv('ODIS_TEST_LOCAL_MODEL')
        if not model:
            self.skipTest('Set ODIS_TEST_LOCAL_MODEL to opt in to local inference')
        reply = odis.generate(model, 'Reply with the word ODIS.')
        self.assertTrue(reply.strip(), 'Empty model reply')
