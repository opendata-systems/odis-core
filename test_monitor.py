from contextlib import closing, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import odis


class Monitor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'notebook'

    def cli(self, *args, code=0):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            self.assertEqual(odis.main(['--home', str(self.home), *map(str, args)]), code)
        return stream.getvalue()

    def test_never_online_stale_and_recovered(self):
        asset = json.loads(self.cli('asset-add', 'сервер бухгалтерии'))
        self.assertEqual(asset, {'asset': 1, 'name': 'сервер бухгалтерии'})
        rows = json.loads(self.cli('assets'))
        self.assertEqual(rows[0]['state'], 'never')
        heartbeat = json.loads(self.cli('heartbeat', 1))
        self.assertEqual(heartbeat['asset'], 1)
        self.assertEqual(json.loads(self.cli('assets'))[0]['state'], 'online')
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.execute("UPDATE heartbeats SET received_utc='2000-01-01 00:00:00'")
        self.assertEqual(json.loads(self.cli('assets', '--stale-after', 1))[0]['state'], 'stale')
        self.cli('heartbeat', 1)
        self.assertEqual(json.loads(self.cli('assets', '--stale-after', 1))[0]['state'], 'online')

    def test_asset_summary_counts_states_without_names(self):
        self.cli('asset-add', 'sensitive-online-name')
        self.cli('asset-add', 'sensitive-stale-name')
        self.cli('asset-add', 'sensitive-never-name')
        self.cli('heartbeat', 1)
        self.cli('heartbeat', 2)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.execute("UPDATE heartbeats SET received_utc='2000-01-01 00:00:00' "
                       "WHERE asset_id=2")
            before = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
        summary = json.loads(self.cli('asset-summary', '--stale-after', 60))
        self.assertEqual(summary, {
            'stale_after': 60, 'asset_count': 3,
            'online': 1, 'stale': 1, 'never': 1,
        })
        serialized = json.dumps(summary)
        self.assertNotIn('sensitive-', serialized)
        self.assertNotIn('token', serialized)
        self.assertNotIn('key', serialized)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            after = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
        self.assertEqual(after, before)
        self.cli('asset-summary', '--stale-after', 0, code=1)
        self.cli('asset-summary', '--stale-after', 86401, code=1)

    def test_asset_check_has_machine_readable_attention_exit(self):
        self.cli('asset-add', 'sensitive-online-name')
        self.cli('heartbeat', 1)
        healthy = json.loads(self.cli('asset-check', '--stale-after', 60))
        self.assertEqual(healthy, {
            'stale_after': 60, 'asset_count': 1,
            'online': 1, 'stale': 0, 'never': 0,
        })
        self.cli('asset-add', 'sensitive-never-name')
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            before = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
        attention = json.loads(self.cli('asset-check', '--stale-after', 60, code=2))
        self.assertEqual(attention, {
            'stale_after': 60, 'asset_count': 2,
            'online': 1, 'stale': 0, 'never': 1,
        })
        serialized = json.dumps(attention)
        self.assertNotIn('sensitive-', serialized)
        self.assertNotIn('token', serialized)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            after = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
            audit = db.execute(
                'SELECT action,result FROM audit ORDER BY rowid DESC LIMIT 1').fetchone()
        self.assertEqual(after, before)
        self.assertEqual(audit, ('asset-check', 'attention'))
        self.cli('asset-check', '--stale-after', 0, code=1)

    def test_asset_attention_is_minimal_and_name_free(self):
        for name in ('sensitive-online-name', 'sensitive-stale-name',
                     'sensitive-never-name'):
            self.cli('asset-add', name)
        self.cli('heartbeat', 1)
        self.cli('heartbeat', 2)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.execute("UPDATE heartbeats SET received_utc='2000-01-01 00:00:00' "
                       "WHERE asset_id=2")
            before = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
        result = json.loads(self.cli('asset-attention', '--stale-after', 60))
        self.assertEqual(result, {
            'stale_after': 60,
            'attention': [{'id': 2, 'state': 'stale'},
                          {'id': 3, 'state': 'never'}],
        })
        serialized = json.dumps(result)
        self.assertNotIn('sensitive-', serialized)
        self.assertNotIn('received', serialized)
        self.assertNotIn('token', serialized)
        self.assertNotIn('key', serialized)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            after = tuple(db.execute(
                'SELECT COUNT(*) FROM assets UNION ALL SELECT COUNT(*) FROM heartbeats'))
        self.assertEqual(after, before)
        self.cli('asset-attention', '--stale-after', 0, code=1)
        self.cli('asset-attention', '--stale-after', 86401, code=1)

    def test_heartbeat_history_is_stable_and_metadata_only(self):
        self.cli('asset-add', 'server-1')
        self.cli('asset-add', 'server-2')
        self.cli('heartbeat', 1)
        self.cli('heartbeat', 2)
        self.cli('heartbeat', 1)
        self.cli('heartbeat', 1)
        first = json.loads(self.cli('asset-heartbeats', 1, '--limit', 2))
        self.assertEqual([row['id'] for row in first], [4, 3])
        self.assertEqual(set(first[0]), {'id', 'asset', 'received_utc'})
        self.assertTrue(all(row['asset'] == 1 for row in first))
        serialized = json.dumps(first)
        self.assertNotIn('token', serialized)
        self.assertNotIn('key', serialized)
        self.cli('heartbeat', 1)
        second = json.loads(self.cli('asset-heartbeats', 1, '--before', 3, '--limit', 2))
        self.assertEqual([row['id'] for row in second], [1])
        self.assertEqual(json.loads(self.cli('asset-heartbeats', 2))[0]['id'], 2)
        for args in ((99,), (1, '--limit', 0), (1, '--limit', 51),
                     (1, '--before', 0), (1, '--before', 10 ** 30), (10 ** 30,)):
            self.cli('asset-heartbeats', *args, code=1)

    def test_heartbeat_gaps_are_thresholded_stable_and_metadata_only(self):
        self.cli('asset-add', 'server-1')
        for _ in range(4):
            self.cli('heartbeat', 1)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.executemany('UPDATE heartbeats SET received_utc=? WHERE id=?', [
                ('2000-01-01 00:00:00', 1), ('2000-01-01 00:00:10', 2),
                ('2000-01-01 00:10:10', 3), ('2000-01-01 00:10:30', 4),
            ])
        gaps = json.loads(self.cli('asset-gaps', 1, '--longer-than', 60))
        self.assertEqual(gaps, [{
            'asset': 1, 'from_id': 2, 'from_utc': '2000-01-01 00:00:10',
            'to_id': 3, 'to_utc': '2000-01-01 00:10:10', 'gap_seconds': 600,
        }])
        first = json.loads(self.cli('asset-gaps', 1, '--longer-than', 5, '--limit', 2))
        self.assertEqual([row['to_id'] for row in first], [4, 3])
        self.assertEqual([row['gap_seconds'] for row in first], [20, 600])
        second = json.loads(self.cli('asset-gaps', 1, '--longer-than', 5,
                                     '--before', 3, '--limit', 2))
        self.assertEqual([row['to_id'] for row in second], [2])
        self.assertNotIn('token', json.dumps(first))
        self.assertNotIn('key', json.dumps(first))
        for args in ((99,), (1, '--longer-than', 0), (1, '--longer-than', 86401),
                     (1, '--limit', 0), (1, '--limit', 51), (1, '--before', 0),
                     (1, '--before', 10 ** 30), (10 ** 30,)):
            self.cli('asset-gaps', *args, code=1)

    def test_heartbeat_summary_is_thresholded_and_metadata_only(self):
        self.cli('asset-add', 'sensitive-server-name')
        self.cli('asset-add', 'empty-server')
        for _ in range(4):
            self.cli('heartbeat', 1)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.executemany('UPDATE heartbeats SET received_utc=? WHERE id=?', [
                ('2000-01-01 00:00:00', 1), ('2000-01-01 00:00:10', 2),
                ('2000-01-01 00:10:10', 3), ('2000-01-01 00:10:30', 4),
            ])
        summary = json.loads(self.cli(
            'asset-heartbeat-summary', 1, '--longer-than', 60))
        self.assertEqual(summary, {
            'asset': 1, 'longer_than': 60, 'heartbeat_count': 4,
            'first_received_utc': '2000-01-01 00:00:00',
            'last_received_utc': '2000-01-01 00:10:30',
            'gap_count': 1, 'longest_gap_seconds': 600,
        })
        self.assertEqual(json.loads(self.cli(
            'asset-heartbeat-summary', 1, '--longer-than', 600))['gap_count'], 0)
        empty = json.loads(self.cli('asset-heartbeat-summary', 2))
        self.assertEqual(empty['heartbeat_count'], 0)
        self.assertIsNone(empty['first_received_utc'])
        self.assertIsNone(empty['last_received_utc'])
        self.assertIsNone(empty['longest_gap_seconds'])
        serialized = json.dumps(summary)
        self.assertNotIn('sensitive-server-name', serialized)
        self.assertNotIn('token', serialized)
        self.assertNotIn('key', serialized)
        for args in ((99,), (1, '--longer-than', 0),
                     (1, '--longer-than', 86401), (10 ** 30,)):
            self.cli('asset-heartbeat-summary', *args, code=1)

    @patch('odis.generate')
    def test_validation_and_no_model_requests(self, generate):
        for name in ('', ' leading', 'trailing ', 'line\nbreak', 'x' * 129):
            self.cli('asset-add', name, code=1)
        self.cli('asset-add', 'server-1')
        self.cli('asset-add', 'server-1', code=1)
        self.cli('heartbeat', 99, code=1)
        for value in (0, 86401):
            self.cli('assets', '--stale-after', value, code=1)
        generate.assert_not_called()
        audit = self.cli('audit')
        self.assertNotIn('server-1', audit)
        self.assertNotIn('line', audit)

    def test_agent_enrollment_writes_one_protected_secret(self):
        self.cli('asset-add', 'server-1')
        target = self.home.parent / 'collector.json'
        output = self.cli('agent-enroll', 1, '--output', target)
        self.assertEqual(output, 'Enrolled asset 1\n')
        credential = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(credential['asset'], 1)
        self.assertGreaterEqual(len(credential['token']), 32)
        if os.name == 'posix':
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            stored, created = db.execute(
                'SELECT token_hash,token_created_utc FROM assets WHERE id=1').fetchone()
        self.assertEqual(stored, hashlib.sha256(credential['token'].encode('ascii')).hexdigest())
        self.assertIsNotNone(created)
        self.assertNotIn(credential['token'], output)
        self.assertNotIn(str(target), self.cli('audit'))
        self.assertNotIn(credential['token'].encode('ascii'),
                         (self.home / 'memory.sqlite3').read_bytes())

    def test_agent_enrollment_rotates_and_never_overwrites(self):
        self.cli('asset-add', 'server-1')
        first = self.home.parent / 'first.json'
        second = self.home.parent / 'second.json'
        self.cli('agent-enroll', 1, '--output', first)
        first_token = json.loads(first.read_text(encoding='utf-8'))['token']
        self.cli('agent-enroll', 1, '--output', second)
        second_token = json.loads(second.read_text(encoding='utf-8'))['token']
        self.assertNotEqual(first_token, second_token)
        before = second.read_bytes()
        self.cli('agent-enroll', 1, '--output', second, code=1)
        self.assertEqual(second.read_bytes(), before)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            stored = db.execute('SELECT token_hash FROM assets WHERE id=1').fetchone()[0]
        self.assertEqual(stored, hashlib.sha256(second_token.encode('ascii')).hexdigest())

    def test_agent_enrollment_validation_and_legacy_migration(self):
        self.home.mkdir()
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.execute('''CREATE TABLE assets(
                id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
                created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')
        self.cli('assets')
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            columns = {row[1] for row in db.execute('PRAGMA table_info(assets)')}
        self.assertIn('token_hash', columns)
        self.assertIn('token_created_utc', columns)
        self.cli('agent-enroll', 99, '--output', self.home.parent / 'missing.json', code=1)
        self.cli('asset-add', 'server-1')
        self.cli('agent-enroll', 1, '--output', self.home.parent / 'secret.txt', code=1)

    def test_asset_snapshot_export_is_secret_free_and_verifiable(self):
        self.cli('asset-add', 'сервер-1')
        self.cli('asset-add', 'server-2')
        self.cli('heartbeat', 1)
        credential = self.home.parent / 'credential.json'
        self.cli('agent-enroll', 1, '--output', credential)
        token = json.loads(credential.read_text(encoding='utf-8'))['token']
        target = self.home.parent / 'assets.json'
        output = self.cli('asset-export', '--output', target, '--stale-after', 60, '--checksum')
        self.assertEqual(output, 'Exported 2 asset(s) with SHA-256\n')
        data = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(set(data), {'stale_after', 'assets'})
        self.assertEqual(data['stale_after'], 60)
        self.assertEqual([row['id'] for row in data['assets']], [1, 2])
        serialized = target.read_text(encoding='utf-8')
        self.assertNotIn(token, serialized)
        self.assertNotIn('token_hash', serialized)
        self.assertNotIn('key_hash', serialized)
        self.assertEqual(self.cli('verify-export', target), 'Export checksum verified\n')
        if os.name == 'posix':
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(str(target) + '.sha256').stat().st_mode & 0o777, 0o600)
        self.assertNotIn(str(target), self.cli('audit'))

    def test_asset_snapshot_export_never_overwrites(self):
        self.cli('asset-add', 'server-1')
        target = self.home.parent / 'assets.json'
        self.cli('asset-export', '--output', target)
        before = target.read_bytes()
        self.cli('asset-export', '--output', target, code=1)
        self.assertEqual(target.read_bytes(), before)
        blocked = self.home.parent / 'blocked.json'
        sidecar = Path(str(blocked) + '.sha256')
        sidecar.write_text('existing', encoding='ascii')
        self.cli('asset-export', '--output', blocked, '--checksum', code=1)
        self.assertFalse(blocked.exists())
        self.assertEqual(sidecar.read_text(encoding='ascii'), 'existing')
        self.cli('asset-export', '--output', self.home.parent / 'assets.txt', code=1)
        self.cli('asset-export', '--output', self.home.parent / 'invalid.json',
                 '--stale-after', 0, code=1)

    def test_asset_summary_export_is_protected_name_free_and_verifiable(self):
        self.cli('asset-add', 'sensitive-online-name')
        self.cli('asset-add', 'sensitive-stale-name')
        self.cli('asset-add', 'sensitive-never-name')
        self.cli('heartbeat', 1)
        self.cli('heartbeat', 2)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.execute("UPDATE heartbeats SET received_utc='2000-01-01 00:00:00' "
                       "WHERE asset_id=2")
        credential = self.home.parent / 'fleet-credential.json'
        self.cli('agent-enroll', 1, '--output', credential)
        token = json.loads(credential.read_text(encoding='utf-8'))['token']
        target = self.home.parent / 'asset-summary.json'
        output = self.cli('asset-summary-export', '--output', target,
                          '--stale-after', 60, '--checksum')
        self.assertEqual(output, 'Exported asset summary with SHA-256\n')
        data = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(data, {
            'stale_after': 60, 'asset_count': 3,
            'online': 1, 'stale': 1, 'never': 1,
        })
        serialized = target.read_text(encoding='utf-8')
        self.assertNotIn('sensitive-', serialized)
        self.assertNotIn(token, serialized)
        self.assertNotIn('token_hash', serialized)
        self.assertNotIn('key_hash', serialized)
        self.assertEqual(self.cli('verify-export', target), 'Export checksum verified\n')
        if os.name == 'posix':
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(str(target) + '.sha256').stat().st_mode & 0o777, 0o600)
        before = target.read_bytes()
        self.cli('asset-summary-export', '--output', target, code=1)
        self.assertEqual(target.read_bytes(), before)
        blocked = self.home.parent / 'blocked-asset-summary.json'
        sidecar = Path(str(blocked) + '.sha256')
        sidecar.write_text('existing', encoding='ascii')
        self.cli('asset-summary-export', '--output', blocked, '--checksum', code=1)
        self.assertFalse(blocked.exists())
        self.assertEqual(sidecar.read_text(encoding='ascii'), 'existing')
        self.cli('asset-summary-export', '--output', self.home.parent / 'summary.txt', code=1)
        self.cli('asset-summary-export', '--output', self.home.parent / 'invalid-summary.json',
                 '--stale-after', 0, code=1)

    def test_asset_attention_export_is_protected_minimal_and_verifiable(self):
        self.cli('asset-add', 'sensitive-stale-name')
        self.cli('asset-add', 'sensitive-never-name')
        self.cli('heartbeat', 1)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.execute("UPDATE heartbeats SET received_utc='2000-01-01 00:00:00'")
        credential = self.home.parent / 'attention-credential.json'
        self.cli('agent-enroll', 1, '--output', credential)
        token = json.loads(credential.read_text(encoding='utf-8'))['token']
        target = self.home.parent / 'asset-attention.json'
        output = self.cli('asset-attention-export', '--output', target,
                          '--stale-after', 60, '--checksum')
        self.assertEqual(output, 'Exported asset attention queue with SHA-256\n')
        data = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(data, {
            'stale_after': 60,
            'attention': [{'id': 1, 'state': 'stale'},
                          {'id': 2, 'state': 'never'}],
        })
        serialized = target.read_text(encoding='utf-8')
        self.assertNotIn('sensitive-', serialized)
        self.assertNotIn('received', serialized)
        self.assertNotIn(token, serialized)
        self.assertNotIn('token_hash', serialized)
        self.assertNotIn('key_hash', serialized)
        self.assertEqual(self.cli('verify-export', target), 'Export checksum verified\n')
        if os.name == 'posix':
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(str(target) + '.sha256').stat().st_mode & 0o777, 0o600)
        before = target.read_bytes()
        self.cli('asset-attention-export', '--output', target, code=1)
        self.assertEqual(target.read_bytes(), before)
        blocked = self.home.parent / 'blocked-asset-attention.json'
        sidecar = Path(str(blocked) + '.sha256')
        sidecar.write_text('existing', encoding='ascii')
        self.cli('asset-attention-export', '--output', blocked, '--checksum', code=1)
        self.assertFalse(blocked.exists())
        self.assertEqual(sidecar.read_text(encoding='ascii'), 'existing')
        self.cli('asset-attention-export', '--output', self.home.parent / 'attention.txt',
                 code=1)
        self.cli('asset-attention-export', '--output',
                 self.home.parent / 'invalid-attention.json', '--stale-after', 0, code=1)

    def test_heartbeat_export_is_protected_secret_free_and_verifiable(self):
        self.cli('asset-add', 'sensitive-server-name')
        self.cli('heartbeat', 1)
        self.cli('heartbeat', 1)
        credential = self.home.parent / 'credential.json'
        self.cli('agent-enroll', 1, '--output', credential)
        token = json.loads(credential.read_text(encoding='utf-8'))['token']
        target = self.home.parent / 'heartbeats.json'
        output = self.cli('asset-heartbeat-export', 1, '--output', target, '--checksum')
        self.assertEqual(output, 'Exported 2 heartbeat(s) with SHA-256\n')
        data = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(set(data), {'asset', 'heartbeats'})
        self.assertEqual(data['asset'], 1)
        self.assertEqual([row['id'] for row in data['heartbeats']], [2, 1])
        self.assertTrue(all(set(row) == {'id', 'asset', 'received_utc'}
                            for row in data['heartbeats']))
        serialized = target.read_text(encoding='utf-8')
        self.assertNotIn('sensitive-server-name', serialized)
        self.assertNotIn(token, serialized)
        self.assertNotIn('token_hash', serialized)
        self.assertNotIn('key_hash', serialized)
        self.assertEqual(self.cli('verify-export', target), 'Export checksum verified\n')
        if os.name == 'posix':
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(str(target) + '.sha256').stat().st_mode & 0o777, 0o600)
        before = target.read_bytes()
        self.cli('asset-heartbeat-export', 1, '--output', target, code=1)
        self.assertEqual(target.read_bytes(), before)
        self.cli('asset-heartbeat-export', 99, '--output',
                 self.home.parent / 'missing.json', code=1)
        self.cli('asset-heartbeat-export', 1, '--output',
                 self.home.parent / 'heartbeats.txt', code=1)

    def test_heartbeat_gap_export_is_protected_complete_and_verifiable(self):
        self.cli('asset-add', 'sensitive-server-name')
        for _ in range(4):
            self.cli('heartbeat', 1)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.executemany('UPDATE heartbeats SET received_utc=? WHERE id=?', [
                ('2000-01-01 00:00:00', 1), ('2000-01-01 00:00:10', 2),
                ('2000-01-01 00:10:10', 3), ('2000-01-01 00:10:30', 4),
            ])
        credential = self.home.parent / 'gap-credential.json'
        self.cli('agent-enroll', 1, '--output', credential)
        token = json.loads(credential.read_text(encoding='utf-8'))['token']
        target = self.home.parent / 'heartbeat-gaps.json'
        output = self.cli('asset-gap-export', 1, '--output', target,
                          '--longer-than', 60, '--checksum')
        self.assertEqual(output, 'Exported 1 heartbeat gap(s) with SHA-256\n')
        data = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(set(data), {'asset', 'longer_than', 'gaps'})
        self.assertEqual(data['asset'], 1)
        self.assertEqual(data['longer_than'], 60)
        self.assertEqual(data['gaps'], [{
            'asset': 1, 'from_id': 2, 'from_utc': '2000-01-01 00:00:10',
            'to_id': 3, 'to_utc': '2000-01-01 00:10:10', 'gap_seconds': 600,
        }])
        serialized = target.read_text(encoding='utf-8')
        self.assertNotIn('sensitive-server-name', serialized)
        self.assertNotIn(token, serialized)
        self.assertNotIn('token_hash', serialized)
        self.assertNotIn('key_hash', serialized)
        self.assertEqual(self.cli('verify-export', target), 'Export checksum verified\n')
        if os.name == 'posix':
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(str(target) + '.sha256').stat().st_mode & 0o777, 0o600)
        before = target.read_bytes()
        self.cli('asset-gap-export', 1, '--output', target, code=1)
        self.assertEqual(target.read_bytes(), before)
        blocked = self.home.parent / 'blocked-gaps.json'
        sidecar = Path(str(blocked) + '.sha256')
        sidecar.write_text('existing', encoding='ascii')
        self.cli('asset-gap-export', 1, '--output', blocked, '--checksum', code=1)
        self.assertFalse(blocked.exists())
        self.assertEqual(sidecar.read_text(encoding='ascii'), 'existing')
        for args in ((99, '--output', self.home.parent / 'missing-gaps.json'),
                     (1, '--output', self.home.parent / 'gaps.txt'),
                     (1, '--output', self.home.parent / 'invalid-gaps.json',
                      '--longer-than', 0)):
            self.cli('asset-gap-export', *args, code=1)

    def test_heartbeat_summary_export_is_protected_and_verifiable(self):
        self.cli('asset-add', 'sensitive-server-name')
        for _ in range(4):
            self.cli('heartbeat', 1)
        with closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db, db:
            db.executemany('UPDATE heartbeats SET received_utc=? WHERE id=?', [
                ('2000-01-01 00:00:00', 1), ('2000-01-01 00:00:10', 2),
                ('2000-01-01 00:10:10', 3), ('2000-01-01 00:10:30', 4),
            ])
        credential = self.home.parent / 'summary-credential.json'
        self.cli('agent-enroll', 1, '--output', credential)
        token = json.loads(credential.read_text(encoding='utf-8'))['token']
        target = self.home.parent / 'heartbeat-summary.json'
        output = self.cli('asset-heartbeat-summary-export', 1, '--output', target,
                          '--longer-than', 60, '--checksum')
        self.assertEqual(output, 'Exported heartbeat summary with SHA-256\n')
        data = json.loads(target.read_text(encoding='utf-8'))
        self.assertEqual(data, {
            'asset': 1, 'longer_than': 60, 'heartbeat_count': 4,
            'first_received_utc': '2000-01-01 00:00:00',
            'last_received_utc': '2000-01-01 00:10:30',
            'gap_count': 1, 'longest_gap_seconds': 600,
        })
        serialized = target.read_text(encoding='utf-8')
        self.assertNotIn('sensitive-server-name', serialized)
        self.assertNotIn(token, serialized)
        self.assertNotIn('token_hash', serialized)
        self.assertNotIn('key_hash', serialized)
        self.assertEqual(self.cli('verify-export', target), 'Export checksum verified\n')
        if os.name == 'posix':
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(str(target) + '.sha256').stat().st_mode & 0o777, 0o600)
        before = target.read_bytes()
        self.cli('asset-heartbeat-summary-export', 1, '--output', target, code=1)
        self.assertEqual(target.read_bytes(), before)
        blocked = self.home.parent / 'blocked-summary.json'
        sidecar = Path(str(blocked) + '.sha256')
        sidecar.write_text('existing', encoding='ascii')
        self.cli('asset-heartbeat-summary-export', 1, '--output', blocked,
                 '--checksum', code=1)
        self.assertFalse(blocked.exists())
        self.assertEqual(sidecar.read_text(encoding='ascii'), 'existing')
        for args in ((99, '--output', self.home.parent / 'missing-summary.json'),
                     (1, '--output', self.home.parent / 'summary.txt'),
                     (1, '--output', self.home.parent / 'invalid-summary.json',
                      '--longer-than', 0)):
            self.cli('asset-heartbeat-summary-export', *args, code=1)
