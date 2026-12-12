from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

import odis
from modules import images


def png(width=1, height=1, color=2, rows=b'\0\xff\0\0', extra=b''):
    def chunk(kind, body):
        return (struct.pack('>I', len(body)) + kind + body +
                struct.pack('>I', zlib.crc32(kind + body)))

    header = struct.pack('>IIBBBBB', width, height, 8, color, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + extra +
            chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


class Images(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / 'private.png'
        self.home = self.file.parent / 'notebook'

    def test_offline_cli(self):
        self.file.write_bytes(png(extra=images._chunk(b'tEXt', b'Author\0private')))
        out = io.StringIO()
        with patch('odis.generate') as generate, redirect_stdout(out):
            self.assertEqual(odis.main(['--home', str(self.home), 'image-preview', str(self.file)]), 0)
        generate.assert_not_called()
        self.assertFalse(self.home.exists())
        self.assertEqual(json.loads(out.getvalue()), dict(format='PNG', width=1, height=1,
                         bytes=len(png()), sha256=hashlib.sha256(png()).hexdigest()))
        self.assertNotIn(b'private', images.load(self.file).data)

    def test_rgba(self):
        self.file.write_bytes(png(color=6, rows=b'\0\xff\0\0\xff'))
        self.assertEqual(images.load(self.file).data, self.file.read_bytes())

    def test_invalid(self):
        for i, raw in enumerate([b'not png', png()[:-1], png() + b'junk',
                                 png()[:-1] + b'X', png(width=0), png(height=2049),
                                 png(color=3), png(rows=b'\5abc'), png(rows=b'abc'),
                                 png(rows=b'\0' * 1000000), b'A' * (images.LIMIT + 1),
                                 png(extra=images._chunk(b'acTL', b''))]):
            with self.subTest(i=i), self.assertRaises(ValueError):
                self.file.write_bytes(raw)
                images.load(self.file)

    def test_missing_path(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(odis.main(['--home', str(self.home), 'image-preview', str(self.file)]), 1)
        self.assertNotIn('private', err.getvalue())
        self.assertFalse(self.home.exists())
