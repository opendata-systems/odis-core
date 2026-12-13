from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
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
