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
