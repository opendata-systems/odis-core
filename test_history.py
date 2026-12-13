import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from unittest.mock import patch

import odis


class History(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.target = self.home / 'выборка.json'
        self.db = self.enterContext(closing(sqlite3.connect(self.home / 'memory.sqlite3')))
        odis.history.initialize(self.db)
        with self.db:
            self.db.executemany('INSERT INTO runs(id,plan_id,model,response) VALUES (?,1,?,?)',
                                [(i, 'local', f'ответ {i}') for i in range(1, 122, 2)])

    def cli(self, *args, code=0):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            result = odis.main(['--home', str(self.home), *map(str, args)])
        self.assertEqual(result, code, buf.getvalue())
        return buf.getvalue()

    def test_pages_stable_after_insert(self):
        first = json.loads(self.cli('history'))
        self.assertEqual(len(first), 50)
        with self.db:
            self.db.execute("INSERT INTO runs(plan_id,model) VALUES (1,'new')")
        second = json.loads(self.cli('history', '--before', first[-1]['id'], '--limit', 10))
        last = json.loads(self.cli('history', '--before', second[-1]['id']))
        self.assertEqual([r['id'] for r in first + second + last], list(range(121, 0, -2)))
        self.assertTrue(all('response' not in r for r in first + second + last))
        self.assertEqual(json.loads(self.cli('history', '--before', 1)), [])

    def test_legacy_schema_adds_plan_kind(self):
        legacy = self.home / 'legacy.sqlite3'
        with closing(sqlite3.connect(legacy)) as db:
            db.execute('''CREATE TABLE runs(
                id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL, model TEXT NOT NULL,
                created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, response TEXT)''')
            db.execute("INSERT INTO runs(plan_id,model) VALUES (7,'local')")
            odis.history.initialize(db)
            row = json.loads(odis.history.records(db))[0]
        self.assertEqual(row['kind'], 'plan')
        self.assertEqual(row['plan_id'], 7)

    def test_page_bounds(self):
        for flag, value in [('--limit', 0), ('--limit', 51), ('--before', 0), ('--before', -2)]:
            self.cli('history', flag, value, code=1)

    def test_filter_by_run_type_with_cursor(self):
        with self.db:
            first = odis.history.record_vision(self.db, 'vision-local')
            second = odis.history.record_vision(self.db, 'vision-local')
        vision = json.loads(self.cli('history', '--kind', 'vision', '--limit', 1))
        self.assertEqual([row['id'] for row in vision], [second])
        older = json.loads(self.cli('history', '--kind', 'vision', '--before', second))
        self.assertEqual([row['id'] for row in older], [first])
        plans = json.loads(self.cli('history', '--kind', 'plan'))
        self.assertEqual(len(plans), 50)
        self.assertTrue(all(row['kind'] == 'plan' for row in plans))

    def test_opt_in_and_new_file(self):
        result = self.cli('export', 5, 1, '--output', self.target)
        self.assertNotIn('ответ', result)
        self.assertEqual(json.loads(self.target.read_text('utf8')), json.loads(self.cli('export', 1, 5)))
        if os.name == 'posix':
            self.assertEqual(self.target.stat().st_mode & 0o077, 0)
        other = self.home / 'answers.json'
        self.cli('export', 1, '--include-response', '--output', other)
        self.assertEqual(json.loads(other.read_text('utf8'))[0]['response'], 'ответ 1')
        self.assertNotIn('ответ', self.cli('audit'))
        self.assertNotIn(self.target.name, self.cli('audit'))

    def test_no_overwrite(self):
        self.target.write_text('keep', encoding='utf8')
        self.cli('export', 1, '--include-response', '--output', self.target, code=1)
        self.assertEqual(self.target.read_text('utf8'), 'keep')

    def test_no_partial_or_invalid_files(self):
        for ids in [(1, 2), (1, 1), tuple(range(1, 102, 2))]:
            self.cli('export', *ids, '--output', self.target, code=1)
        self.cli('export', 1, '--output', self.home / 'file.txt', code=1)
        with patch('modules.history.os.link', side_effect=OSError('failed')):
            self.cli('export', 1, '--output', self.target, code=1)
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.home.glob('.odis-*')))
        self.assertFalse((self.home / 'file.txt').exists())
