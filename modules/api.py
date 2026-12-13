"""Authenticated metadata and heartbeat API bound to fixed loopback."""
from contextlib import closing
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import parse_qs, urlsplit

from modules import history, monitor


HEARTBEAT_PATH = re.compile(r'/v1/assets/([1-9][0-9]*)/heartbeat')
HEARTBEAT_HISTORY_PATH = re.compile(r'/v1/assets/([1-9][0-9]*)/heartbeats')
HEARTBEAT_GAPS_PATH = re.compile(r'/v1/assets/([1-9][0-9]*)/heartbeat-gaps')
HEARTBEAT_SUMMARY_PATH = re.compile(r'/v1/assets/([1-9][0-9]*)/heartbeat-summary')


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
            for name in ('notes', 'plans', 'runs', 'assets')
        }
        latest = db.execute('SELECT MAX(created_utc) FROM runs').fetchone()[0]
    return {'service': 'odis', 'version': version, 'counts': counts,
            'latest_run_utc': latest}


def _history(database, query):
    values = parse_qs(query, keep_blank_values=True)
    if set(values) - {'limit', 'before', 'kind'} or any(len(items) != 1 for items in values.values()):
        raise ValueError('Invalid history query')
    try:
        limit = int(values.get('limit', ['25'])[0])
        before_value = values.get('before', [None])[0]
        before = None if before_value is None else int(before_value)
    except (TypeError, ValueError):
        raise ValueError('Invalid history query') from None
    kind = values.get('kind', [None])[0]
    if kind == '':
        raise ValueError('Invalid history query')
    uri = database.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        runs = json.loads(history.records(db, before=before, limit=limit, kind=kind))
    return {'runs': runs, 'next_before': runs[-1]['id'] if runs else None}


def _assets(database, query):
    values = parse_qs(query, keep_blank_values=True)
    if set(values) - {'stale_after'} or any(len(items) != 1 for items in values.values()):
        raise ValueError('Invalid assets query')
    try:
        stale_after = int(values.get('stale_after', ['300'])[0])
    except (TypeError, ValueError):
        raise ValueError('Invalid assets query') from None
    uri = database.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        assets = json.loads(monitor.assets(db, stale_after))
    return {'assets': assets, 'stale_after': stale_after}


def _asset_summary(database, query):
    values = parse_qs(query, keep_blank_values=True)
    if set(values) - {'stale_after'} or any(len(items) != 1 for items in values.values()):
        raise ValueError('Invalid asset summary query')
    try:
        stale_after = int(values.get('stale_after', ['300'])[0])
    except (TypeError, ValueError):
        raise ValueError('Invalid asset summary query') from None
    uri = database.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return json.loads(monitor.asset_summary(db, stale_after))


def _asset_attention(database, query):
    values = parse_qs(query, keep_blank_values=True)
    if set(values) - {'stale_after'} or any(len(items) != 1 for items in values.values()):
        raise ValueError('Invalid asset attention query')
    try:
        stale_after = int(values.get('stale_after', ['300'])[0])
    except (TypeError, ValueError):
        raise ValueError('Invalid asset attention query') from None
    uri = database.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return json.loads(monitor.asset_attention(db, stale_after))


def _heartbeat_history(database, asset_id, query):
    values = parse_qs(query, keep_blank_values=True)
    if set(values) - {'limit', 'before'} or any(len(items) != 1 for items in values.values()):
        raise ValueError('Invalid heartbeat history query')
    try:
        limit = int(values.get('limit', ['25'])[0])
        before_value = values.get('before', [None])[0]
        before = None if before_value is None else int(before_value)
    except (TypeError, ValueError):
        raise ValueError('Invalid heartbeat history query') from None
    uri = database.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        events = json.loads(monitor.heartbeat_history(db, asset_id, before, limit))
    return {'heartbeats': events, 'next_before': events[-1]['id'] if events else None}


def _heartbeat_gaps(database, asset_id, query):
    values = parse_qs(query, keep_blank_values=True)
    allowed = {'longer_than', 'limit', 'before'}
    if set(values) - allowed or any(len(items) != 1 for items in values.values()):
        raise ValueError('Invalid heartbeat gaps query')
    try:
        longer_than = int(values.get('longer_than', ['300'])[0])
        limit = int(values.get('limit', ['25'])[0])
        before_value = values.get('before', [None])[0]
        before = None if before_value is None else int(before_value)
    except (TypeError, ValueError):
        raise ValueError('Invalid heartbeat gaps query') from None
    uri = database.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        gaps = json.loads(monitor.heartbeat_gaps(
            db, asset_id, longer_than=longer_than, before=before, limit=limit))
    return {'gaps': gaps, 'longer_than': longer_than,
            'next_before': gaps[-1]['to_id'] if gaps else None}


def _heartbeat_summary(database, asset_id, query):
    values = parse_qs(query, keep_blank_values=True)
    if set(values) - {'longer_than'} or any(len(items) != 1 for items in values.values()):
        raise ValueError('Invalid heartbeat summary query')
    try:
        longer_than = int(values.get('longer_than', ['300'])[0])
    except (TypeError, ValueError):
        raise ValueError('Invalid heartbeat summary query') from None
    uri = database.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return json.loads(monitor.heartbeat_summary(db, asset_id, longer_than))


def _collector_token(headers):
    values = headers.get_all('Authorization', [])
    if len(values) != 1 or not values[0].startswith('Bearer '):
        return None
    token = values[0][7:]
    try:
        encoded = token.encode('ascii')
    except UnicodeEncodeError:
        return None
    if not 32 <= len(encoded) <= 256 or any(byte < 33 or byte > 126 for byte in encoded):
        return None
    return token


def _idempotency_key(headers):
    values = headers.get_all('Idempotency-Key', [])
    if len(values) != 1:
        return None
    try:
        encoded = values[0].encode('ascii')
    except UnicodeEncodeError:
        return None
    if not 32 <= len(encoded) <= 128 or any(byte < 33 or byte > 126 for byte in encoded):
        return None
    return values[0]


def _empty_body(headers):
    if headers.get_all('Transfer-Encoding', []):
        return False
    lengths = headers.get_all('Content-Length', [])
    return not lengths or (len(lengths) == 1 and lengths[0] == '0')


def _heartbeat(database, asset_id, token, idempotency_key):
    with closing(sqlite3.connect(database)) as db, db:
        db.execute('PRAGMA foreign_keys=ON')
        return monitor.authenticated_heartbeat(db, asset_id, token, idempotency_key)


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
            supplied = self.headers.get_all('Authorization', [])
            return len(supplied) == 1 and hmac.compare_digest(supplied[0], expected)

        def do_GET(self):
            request = urlsplit(self.path)
            path = request.path
            heartbeat_history = HEARTBEAT_HISTORY_PATH.fullmatch(path)
            heartbeat_gaps = HEARTBEAT_GAPS_PATH.fullmatch(path)
            heartbeat_summary = HEARTBEAT_SUMMARY_PATH.fullmatch(path)
            if path == '/health':
                self.reply(200, {'status': 'ok', 'version': version})
                return
            if path not in ('/v1/status', '/v1/history', '/v1/assets',
                            '/v1/assets/summary', '/v1/assets/attention') \
                    and heartbeat_history is None and heartbeat_gaps is None \
                    and heartbeat_summary is None:
                self.reply(404, {'error': 'not_found'})
                return
            if not self.authorized():
                self.reply(401, {'error': 'unauthorized'}, authenticate=True)
                return
            try:
                if path == '/v1/status':
                    body = _status(database, version)
                elif path == '/v1/history':
                    body = _history(database, request.query)
                elif path == '/v1/assets':
                    body = _assets(database, request.query)
                elif path == '/v1/assets/summary':
                    body = _asset_summary(database, request.query)
                elif path == '/v1/assets/attention':
                    body = _asset_attention(database, request.query)
                elif heartbeat_history is not None:
                    raw_asset_id = heartbeat_history.group(1)
                    if len(raw_asset_id) > 19:
                        raise ValueError('Invalid asset ID')
                    asset_id = int(raw_asset_id)
                    if asset_id > 9223372036854775807:
                        raise ValueError('Invalid asset ID')
                    body = _heartbeat_history(database, asset_id, request.query)
                elif heartbeat_gaps is not None:
                    raw_asset_id = heartbeat_gaps.group(1)
                    if len(raw_asset_id) > 19:
                        raise ValueError('Invalid asset ID')
                    asset_id = int(raw_asset_id)
                    if asset_id > 9223372036854775807:
                        raise ValueError('Invalid asset ID')
                    body = _heartbeat_gaps(database, asset_id, request.query)
                else:
                    raw_asset_id = heartbeat_summary.group(1)
                    if len(raw_asset_id) > 19:
                        raise ValueError('Invalid asset ID')
                    asset_id = int(raw_asset_id)
                    if asset_id > 9223372036854775807:
                        raise ValueError('Invalid asset ID')
                    body = _heartbeat_summary(database, asset_id, request.query)
                self.reply(200, body)
            except ValueError:
                self.reply(400, {'error': 'invalid_query'})
            except sqlite3.Error:
                self.reply(503, {'error': 'database_unavailable'})

        def do_POST(self):
            request = urlsplit(self.path)
            match = HEARTBEAT_PATH.fullmatch(request.path)
            if match is None:
                self.reply(405, {'error': 'read_only'})
                return
            token = _collector_token(self.headers)
            raw_asset_id = match.group(1)
            if token is None or len(raw_asset_id) > 19:
                self.reply(401, {'error': 'unauthorized'}, authenticate=True)
                return
            asset_id = int(raw_asset_id)
            if asset_id > 9223372036854775807:
                self.reply(401, {'error': 'unauthorized'}, authenticate=True)
                return
            key = _idempotency_key(self.headers)
            if request.query or key is None or not _empty_body(self.headers):
                self.close_connection = True
                self.reply(400, {'error': 'invalid_request'})
                return
            try:
                body = _heartbeat(database, asset_id, token, key)
                self.reply(202 if body['accepted'] else 200, body)
            except PermissionError:
                self.reply(401, {'error': 'unauthorized'}, authenticate=True)
            except sqlite3.Error:
                self.reply(503, {'error': 'database_unavailable'})

        def reject_write(self):
            self.reply(405, {'error': 'read_only'})

        do_PUT = reject_write
        do_PATCH = reject_write
        do_DELETE = reject_write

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
