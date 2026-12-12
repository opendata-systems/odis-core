import io
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import tempfile
import unittest
import sqlite3

from odis import main


class Documents(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.file = self.home / 'source.md'
        self.file.write_text('One\nДанные\nДанные 100%\n', encoding='utf8')

    def call(self, *args, code=0):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            self.assertEqual(main(['--home', str(self.home), *map(str, args)]), code)
        return buf.getvalue()

    def test_unicode_and_lines(self):
        self.call('import', self.file)
        self.assertEqual(self.call('search', 'ДАННЫЕ', '--limit', 1).strip(), '[1] source.md:2  Данные')
        self.assertIn('source.md:3', self.call('search', '%'))
        self.assertIn('words', self.call('analyze', 1))

    def test_snapshot(self):
        self.call('import', self.file)
        self.assertIn('Already', self.call('import', self.file))
        self.file.write_text('Changed', encoding='utf8')
        self.assertIn('note 2', self.call('import', self.file))
        self.file.unlink()
        self.assertIn('[1]', self.call('search', 'one'))

    def test_limits(self):
        for invalid in [b'', b'\xff', b'A\0B', b'a' * 2097153]:
            self.file.write_bytes(invalid)
            self.call('import', self.file, code=1)
        self.call('search', ' ', code=1)
        self.call('search', 'x', '--limit', 101, code=1)
        self.assertEqual(self.call('list').strip(), '')

    def test_no_data_in_audit(self):
        self.call('import', self.file)
        self.call('search', 'secret')
        log = self.call('audit')
        for private in ['secret', 'source.md', 'Данные']:
            self.assertNotIn(private, log)

    def test_legacy_database(self):
        db = sqlite3.connect(self.home / 'memory.sqlite3')
        db.executescript("CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT NOT NULL); INSERT INTO notes(body) VALUES ('legacy');")
        db.close()
        self.assertIn('[1] note:1', self.call('search', 'legacy'))
        self.assertIn('note 2', self.call('import', self.file))
