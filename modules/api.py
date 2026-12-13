"""Authenticated read-only metadata API bound to fixed loopback."""
from contextlib import closing
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit


def validate_token(token):
    try:
        encoded = token.encode('ascii')
    except UnicodeEncodeError:
        raise ValueError('ODIS_API_TOKEN must use printable ASCII') from None
    if not 32 <= len(encoded) <= 256 or any(byte < 33 or byte > 126 for byte in encoded):
        raise ValueError('ODIS_API_TOKEN must be 32–256 printable ASCII characters')


def validate_port(port):
    if not 1 <= port <= 65535:
        raise ValueError('API port must be between 1 and 65535')


def _status(database, version):
    uri = database.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        counts = {
            name: db.execute(f'SELECT COUNT(*) FROM {name}').fetchone()[0]
            for name in ('notes', 'plans', 'runs')
        }
        latest = db.execute('SELECT MAX(created_utc) FROM runs').fetchone()[0]
    return {'service': 'odis', 'version': version, 'counts': counts,
            'latest_run_utc': latest}


def make_server(database, port, token, version):
    if port != 0:
        validate_port(port)
    validate_token(token)
    database = Path(database)
    expected = 'Bearer ' + token

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        server_version = 'ODIS'
        sys_version = ''

        def log_message(self, *args):
            pass

        def reply(self, status, body, *, authenticate=False):
            payload = json.dumps(body, separators=(',', ':')).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            if authenticate:
                self.send_header('WWW-Authenticate', 'Bearer')
            self.end_headers()
            self.wfile.write(payload)

        def authorized(self):
            supplied = self.headers.get('Authorization', '')
            return hmac.compare_digest(supplied, expected)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == '/health':
                self.reply(200, {'status': 'ok', 'version': version})
                return
            if path != '/v1/status':
                self.reply(404, {'error': 'not_found'})
                return
            if not self.authorized():
                self.reply(401, {'error': 'unauthorized'}, authenticate=True)
                return
            try:
                self.reply(200, _status(database, version))
            except sqlite3.Error:
                self.reply(503, {'error': 'database_unavailable'})

        def do_POST(self):
            self.reply(405, {'error': 'read_only'})

        do_PUT = do_POST
        do_PATCH = do_POST
        do_DELETE = do_POST

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    return server


def serve(database, port, token, version):
    with make_server(database, port, token, version) as server:
        print(f'ODIS local API listening on http://127.0.0.1:{port}', flush=True)
        try:
            server.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            pass
