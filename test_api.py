from contextlib import closing, redirect_stderr, redirect_stdout
from concurrent.futures import ThreadPoolExecutor
import http.client
import io
import json
import os
from pathlib import Path
import sqlite3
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

    def request(self, path, token=None, method='GET', *, headers=None, body=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=3)
        headers = {} if headers is None else dict(headers)
        if token is not None:
            headers['Authorization'] = 'Bearer ' + token
        connection.request(method, path, body=body, headers=headers)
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
        self.assertEqual(body['counts'], {'notes': 1, 'plans': 0, 'runs': 0, 'assets': 0})
        self.assertIsNone(body['latest_run_utc'])
        self.assertNotIn('private', json.dumps(body))

    def test_read_only_and_unknown_routes(self):
        self.assertEqual(self.request('/v1/status', self.token, 'POST')[0], 405)
        self.assertEqual(self.request('/missing')[0], 404)
        self.assertEqual(self.server.server_address[0], '127.0.0.1')

    def test_history_metadata_paging_and_filters(self):
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.executemany('''INSERT INTO runs(plan_id,model,response,kind,adapter)
                              VALUES (?,?,?,?,?)''', [
                (1, 'private-model', 'private answer', 'plan', 'ollama'),
                (0, 'vision-model', None, 'vision', 'ollama'),
                (2, 'other-model', None, 'plan', 'openai-local'),
            ])
        status, _, body = self.request('/v1/history?limit=2', self.token)
        self.assertEqual(status, 200)
        self.assertEqual([row['id'] for row in body['runs']], [3, 2])
        self.assertEqual(body['next_before'], 2)
        self.assertTrue(all('response' not in row for row in body['runs']))
        self.assertNotIn('private answer', json.dumps(body))
        status, _, body = self.request('/v1/history?limit=2&before=2&kind=plan', self.token)
        self.assertEqual(status, 200)
        self.assertEqual([row['id'] for row in body['runs']], [1])
        self.assertEqual(body['runs'][0]['adapter'], 'ollama')
        self.assertIsNone(self.request('/v1/history?before=1', self.token)[2]['next_before'])

    def test_history_query_is_strict(self):
        for query in ('limit=0', 'limit=51', 'limit=x', 'before=0', 'before=x',
                      'kind=', 'kind=other', 'limit=1&limit=2', 'unknown=1'):
            with self.subTest(query=query):
                status, _, body = self.request('/v1/history?' + query, self.token)
                self.assertEqual((status, body), (400, {'error': 'invalid_query'}))
        self.assertEqual(self.request('/v1/history?limit=1')[0], 401)

    def test_asset_state_is_authenticated_and_read_only(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add', 'server-1']), 0)
            self.assertEqual(odis.main(['--home', str(self.home), 'heartbeat', '1']), 0)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.execute("UPDATE heartbeats SET received_utc='2000-01-01 00:00:00'")
        self.assertEqual(self.request('/v1/assets')[0], 401)
        status, _, body = self.request('/v1/assets?stale_after=1', self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body['stale_after'], 1)
        self.assertEqual(body['assets'][0]['state'], 'stale')
        self.assertEqual(body['assets'][0]['name'], 'server-1')
        self.assertEqual(self.request('/v1/assets', self.token, 'POST')[0], 405)

    def test_asset_query_is_strict(self):
        for query in ('stale_after=0', 'stale_after=86401', 'stale_after=x',
                      'stale_after=', 'stale_after=1&stale_after=2', 'unknown=1'):
            with self.subTest(query=query):
                status, _, body = self.request('/v1/assets?' + query, self.token)
                self.assertEqual((status, body), (400, {'error': 'invalid_query'}))

    def test_asset_summary_is_authenticated_name_free_and_read_only(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add',
                                        'sensitive-server-name']), 0)
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add',
                                        'never-seen-server']), 0)
            self.assertEqual(odis.main(['--home', str(self.home), 'heartbeat', '1']), 0)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.execute("UPDATE heartbeats SET received_utc='2000-01-01 00:00:00'")
            before = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
        path = '/v1/assets/summary?stale_after=60'
        self.assertEqual(self.request(path)[0], 401)
        status, _, body = self.request(path, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body, {
            'stale_after': 60, 'asset_count': 2,
            'online': 0, 'stale': 1, 'never': 1,
        })
        serialized = json.dumps(body)
        self.assertNotIn('server', serialized)
        self.assertNotIn('received_utc', serialized)
        self.assertNotIn('token', serialized)
        self.assertEqual(self.request('/v1/assets/summary', self.token, 'POST')[0], 405)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            after = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
        self.assertEqual(after, before)

    def test_asset_summary_query_is_strict(self):
        for query in ('stale_after=0', 'stale_after=86401', 'stale_after=x',
                      'stale_after=', 'stale_after=1&stale_after=2', 'unknown=1'):
            with self.subTest(query=query):
                status, _, body = self.request(
                    '/v1/assets/summary?' + query, self.token)
                self.assertEqual((status, body), (400, {'error': 'invalid_query'}))

    def test_asset_attention_is_authenticated_minimal_and_read_only(self):
        with redirect_stdout(io.StringIO()):
            for name in ('sensitive-online-name', 'sensitive-stale-name',
                         'sensitive-never-name'):
                self.assertEqual(odis.main(
                    ['--home', str(self.home), 'asset-add', name]), 0)
            self.assertEqual(odis.main(['--home', str(self.home), 'heartbeat', '1']), 0)
            self.assertEqual(odis.main(['--home', str(self.home), 'heartbeat', '2']), 0)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.execute("UPDATE heartbeats SET received_utc='2000-01-01 00:00:00' "
                       "WHERE asset_id=2")
            before = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
        path = '/v1/assets/attention?stale_after=60'
        self.assertEqual(self.request(path)[0], 401)
        status, _, body = self.request(path, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body, {
            'stale_after': 60,
            'attention': [{'id': 2, 'state': 'stale'},
                          {'id': 3, 'state': 'never'}],
        })
        serialized = json.dumps(body)
        self.assertNotIn('sensitive-', serialized)
        self.assertNotIn('received', serialized)
        self.assertNotIn('token', serialized)
        self.assertEqual(self.request('/v1/assets/attention',
                                      self.token, 'POST')[0], 405)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            after = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
        self.assertEqual(after, before)

    def test_asset_attention_query_is_strict(self):
        for query in ('stale_after=0', 'stale_after=86401', 'stale_after=x',
                      'stale_after=', 'stale_after=1&stale_after=2', 'unknown=1'):
            with self.subTest(query=query):
                status, _, body = self.request(
                    '/v1/assets/attention?' + query, self.token)
                self.assertEqual((status, body), (400, {'error': 'invalid_query'}))

    def test_heartbeat_history_is_authenticated_and_paged(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add', 'server-1']), 0)
            for _ in range(3):
                self.assertEqual(odis.main(['--home', str(self.home), 'heartbeat', '1']), 0)
        self.assertEqual(self.request('/v1/assets/1/heartbeats')[0], 401)
        status, _, body = self.request('/v1/assets/1/heartbeats?limit=2', self.token)
        self.assertEqual(status, 200)
        self.assertEqual([row['id'] for row in body['heartbeats']], [3, 2])
        self.assertEqual(body['next_before'], 2)
        self.assertEqual(set(body['heartbeats'][0]), {'id', 'asset', 'received_utc'})
        self.assertNotIn('token', json.dumps(body))
        self.assertNotIn('key_hash', json.dumps(body))
        status, _, body = self.request('/v1/assets/1/heartbeats?before=2', self.token)
        self.assertEqual(status, 200)
        self.assertEqual([row['id'] for row in body['heartbeats']], [1])
        self.assertEqual(self.request('/v1/assets/1/heartbeats', self.token, 'POST')[0], 405)

    def test_heartbeat_history_query_is_strict(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add', 'server-1']), 0)
        for path in ('/v1/assets/1/heartbeats?limit=0',
                     '/v1/assets/1/heartbeats?limit=51',
                     '/v1/assets/1/heartbeats?limit=x',
                     '/v1/assets/1/heartbeats?before=0',
                     '/v1/assets/1/heartbeats?before=x',
                     '/v1/assets/1/heartbeats?before=999999999999999999999',
                     '/v1/assets/1/heartbeats?limit=1&limit=2',
                     '/v1/assets/1/heartbeats?unknown=1',
                     '/v1/assets/99/heartbeats',
                     '/v1/assets/999999999999999999999/heartbeats'):
            with self.subTest(path=path):
                status, _, body = self.request(path, self.token)
                self.assertEqual((status, body), (400, {'error': 'invalid_query'}))

    def test_heartbeat_gaps_are_authenticated_and_paged(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add', 'server-1']), 0)
            for _ in range(4):
                self.assertEqual(odis.main(['--home', str(self.home), 'heartbeat', '1']), 0)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.executemany('UPDATE heartbeats SET received_utc=? WHERE id=?', [
                ('2000-01-01 00:00:00', 1), ('2000-01-01 00:00:10', 2),
                ('2000-01-01 00:10:10', 3), ('2000-01-01 00:10:30', 4),
            ])
        path = '/v1/assets/1/heartbeat-gaps?longer_than=5&limit=2'
        self.assertEqual(self.request(path)[0], 401)
        status, _, body = self.request(path, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body['longer_than'], 5)
        self.assertEqual([row['to_id'] for row in body['gaps']], [4, 3])
        self.assertEqual(body['next_before'], 3)
        self.assertNotIn('server-1', json.dumps(body))
        self.assertNotIn('token', json.dumps(body))
        self.assertNotIn('key_hash', json.dumps(body))
        status, _, body = self.request(
            '/v1/assets/1/heartbeat-gaps?longer_than=5&before=3', self.token)
        self.assertEqual(status, 200)
        self.assertEqual([row['to_id'] for row in body['gaps']], [2])
        self.assertEqual(body['next_before'], 2)
        self.assertEqual(self.request('/v1/assets/1/heartbeat-gaps',
                                      self.token, 'POST')[0], 405)

    def test_heartbeat_gaps_query_is_strict(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add', 'server-1']), 0)
        queries = ('longer_than=0', 'longer_than=86401', 'longer_than=x',
                   'limit=0', 'limit=51', 'limit=x', 'before=0', 'before=x',
                   'before=999999999999999999999', 'limit=1&limit=2', 'unknown=1')
        for query in queries:
            with self.subTest(query=query):
                status, _, body = self.request(
                    '/v1/assets/1/heartbeat-gaps?' + query, self.token)
                self.assertEqual((status, body), (400, {'error': 'invalid_query'}))
        for path in ('/v1/assets/99/heartbeat-gaps',
                     '/v1/assets/999999999999999999999/heartbeat-gaps'):
            status, _, body = self.request(path, self.token)
            self.assertEqual((status, body), (400, {'error': 'invalid_query'}))

    def test_heartbeat_summary_is_authenticated_and_metadata_only(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add', 'server-1']), 0)
            for _ in range(4):
                self.assertEqual(odis.main(['--home', str(self.home), 'heartbeat', '1']), 0)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.executemany('UPDATE heartbeats SET received_utc=? WHERE id=?', [
                ('2000-01-01 00:00:00', 1), ('2000-01-01 00:00:10', 2),
                ('2000-01-01 00:10:10', 3), ('2000-01-01 00:10:30', 4),
            ])
        path = '/v1/assets/1/heartbeat-summary?longer_than=60'
        self.assertEqual(self.request(path)[0], 401)
        status, _, body = self.request(path, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(body, {
            'asset': 1, 'longer_than': 60, 'heartbeat_count': 4,
            'first_received_utc': '2000-01-01 00:00:00',
            'last_received_utc': '2000-01-01 00:10:30',
            'gap_count': 1, 'longest_gap_seconds': 600,
        })
        self.assertNotIn('server-1', json.dumps(body))
        self.assertNotIn('token', json.dumps(body))
        self.assertNotIn('key_hash', json.dumps(body))
        self.assertEqual(self.request('/v1/assets/1/heartbeat-summary',
                                      self.token, 'POST')[0], 405)

    def test_heartbeat_summary_query_is_strict(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add', 'server-1']), 0)
        for query in ('longer_than=0', 'longer_than=86401', 'longer_than=x',
                      'longer_than=', 'longer_than=1&longer_than=2', 'unknown=1'):
            with self.subTest(query=query):
                status, _, body = self.request(
                    '/v1/assets/1/heartbeat-summary?' + query, self.token)
                self.assertEqual((status, body), (400, {'error': 'invalid_query'}))
        for path in ('/v1/assets/99/heartbeat-summary',
                     '/v1/assets/999999999999999999999/heartbeat-summary'):
            status, _, body = self.request(path, self.token)
            self.assertEqual((status, body), (400, {'error': 'invalid_query'}))

    def enroll(self, name='server-1'):
        target = self.home.parent / (name + '.json')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'asset-add', name]), 0)
            self.assertEqual(odis.main(['--home', str(self.home), 'agent-enroll', '1',
                                        '--output', str(target)]), 0)
        return json.loads(target.read_text(encoding='utf-8'))['token']

    def submit(self, token, key, *, asset=1, path=None, body=None):
        headers = {'Authorization': 'Bearer ' + token}
        if key is not None:
            headers['Idempotency-Key'] = key
        return self.request(path or f'/v1/assets/{asset}/heartbeat', method='POST',
                            headers=headers, body=body)

    def test_authenticated_heartbeat_is_idempotent(self):
        token = self.enroll()
        key = 'event-' + 'x' * 32
        status, _, first = self.submit(token, key)
        self.assertEqual(status, 202)
        self.assertEqual(first['asset'], 1)
        self.assertEqual((first['accepted'], first['duplicate']), (True, False))
        status, _, duplicate = self.submit(token, key)
        self.assertEqual(status, 200)
        self.assertEqual((duplicate['accepted'], duplicate['duplicate']), (False, True))
        self.assertEqual(duplicate['received_utc'], first['received_utc'])
        status, _, second = self.submit(token, 'event-' + 'y' * 32)
        self.assertEqual(status, 202)
        self.assertTrue(second['accepted'])
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM heartbeats').fetchone()[0], 2)
            hashes = [row[0] for row in db.execute('SELECT key_hash FROM heartbeat_receipts')]
        self.assertEqual(len(hashes), 2)
        self.assertNotIn(key, hashes)

    def test_concurrent_retry_creates_one_heartbeat(self):
        token = self.enroll()
        key = 'event-' + 'x' * 32
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.submit(token, key)[0], range(2)))
        self.assertEqual(sorted(results), [200, 202])
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM heartbeats').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM heartbeat_receipts').fetchone()[0], 1)
        self.assertNotIn(key.encode('ascii'), (self.home / 'memory.sqlite3').read_bytes())

    def test_heartbeat_uses_asset_token_and_rotation(self):
        old_token = self.enroll()
        key = 'event-' + 'x' * 32
        for token, asset in ((None, 1), (self.token, 1), ('z' * 43, 1), (old_token, 99)):
            headers = {'Idempotency-Key': key}
            if token is not None:
                headers['Authorization'] = 'Bearer ' + token
            status, _, body = self.request(f'/v1/assets/{asset}/heartbeat', method='POST',
                                           headers=headers)
            self.assertEqual((status, body), (401, {'error': 'unauthorized'}))
        rotated = self.home.parent / 'rotated.json'
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'agent-enroll', '1',
                                        '--output', str(rotated)]), 0)
        new_token = json.loads(rotated.read_text(encoding='utf-8'))['token']
        self.assertEqual(self.submit(old_token, key)[0], 401)
        self.assertEqual(self.submit(new_token, key)[0], 202)
        self.assertEqual(self.submit(new_token, key, asset=10 ** 30)[0], 401)

    def test_heartbeat_request_is_strict_and_other_writes_stay_closed(self):
        token = self.enroll()
        valid = 'event-' + 'x' * 32
        for key, path, body in ((None, None, None), ('short', None, None),
                                (valid, '/v1/assets/1/heartbeat?x=1', None),
                                (valid, None, b'{}')):
            with self.subTest(key=key, path=path, body=body):
                status, _, response = self.submit(token, key, path=path, body=body)
                self.assertEqual((status, response), (400, {'error': 'invalid_request'}))
        self.assertEqual(self.request('/v1/status', self.token, 'POST')[0], 405)
        self.assertEqual(self.request('/v1/assets/1/heartbeat', method='PUT')[0], 405)

    def test_collector_cli_round_trip(self):
        token = self.enroll()
        credential = self.home.parent / 'server-1.json'
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(odis.main(['agent-heartbeat', str(credential),
                                        '--port', str(self.port)]), 0)
        self.assertIn('Heartbeat accepted for asset 1', output.getvalue())
        self.assertNotIn(token, output.getvalue())
        self.assertNotIn(str(credential), output.getvalue())
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM heartbeats').fetchone()[0], 1)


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
            serve.assert_called_once_with(home / 'memory.sqlite3', 8765, token, odis.VERSION)
            self.assertTrue((home / 'memory.sqlite3').is_file())
