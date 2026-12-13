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

    def test_synthetic_red_square_is_deterministic_metadata_free_png(self):
        first = images.synthetic_red_square()
        second = images.synthetic_red_square()
        self.assertEqual((first.width, first.height), (64, 64))
        self.assertEqual(first, second)
        self.file.write_bytes(first.data)
        self.assertEqual(images.load(self.file), first)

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


class Vision(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / 'notebook'
        self.file = Path(tmp.name) / 'private.png'
        self.file.write_bytes(png(extra=images._chunk(b'tEXt', b'Author\0private')))
        self.generate = self.enterContext(patch('odis.generate', return_value='answer\n\x1b[31m'))
        self.review = self.invoke()
        self.digest = self.review['request_sha256']
        self.flags = ['--allow-local', '--approve', self.digest]
        self.generate.assert_not_called()

    def invoke(self, *flags, model='demo', question='Цвет?', code=0):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            result = odis.main(['--home', str(self.home), 'vision', str(self.file),
                                question, '--model', model, *flags])
        self.assertEqual(result, code)
        self.assertFalse(self.home.exists())
        self.assertNotIn('private', buf.getvalue())
        self.assertNotIn('\x1b', buf.getvalue())
        if not code:
            return json.loads(buf.getvalue())

    def test_payload(self):
        self.assertEqual(self.review['prompt'], 'Цвет?')
        self.assertEqual(self.review['model'], 'demo')
        self.assertEqual(self.review['image']['sha256'], hashlib.sha256(png()).hexdigest())
        self.assertEqual(self.invoke(*self.flags), {'response': 'answer\n\x1b[31m'})
        self.generate.assert_called_once_with('ollama', 'demo', 'Цвет?', image=png())

    def test_openai_adapter_is_bound_to_digest_and_dispatch(self):
        snapshot = images.load(self.file)
        ollama = snapshot.review('demo', 'Цвет?')
        openai = snapshot.review('demo', 'Цвет?', 'openai-local')
        self.assertNotIn('adapter', ollama)
        legacy = {key: ollama[key] for key in ('image', 'model', 'prompt')}
        encoded = json.dumps(
            legacy, sort_keys=True, separators=(',', ':')).encode()
        self.assertEqual(
            ollama['request_sha256'], hashlib.sha256(encoded).hexdigest())
        self.assertEqual(openai['adapter'], 'openai-local')
        self.assertNotEqual(openai['request_sha256'], ollama['request_sha256'])
        result = self.invoke(
            '--adapter', 'openai-local', '--allow-local', '--approve',
            openai['request_sha256'])
        self.assertEqual(result, {'response': 'answer\n\x1b[31m'})
        self.generate.assert_called_once_with(
            'openai-local', 'demo', 'Цвет?', image=png())

    def test_binding(self):
        self.invoke('--allow-local', code=1)
        self.invoke('--approve', self.digest, code=1)
        self.invoke('--allow-local', '--approve', self.review['image']['sha256'], code=1)
        self.invoke(*self.flags, model='other', code=1)
        self.invoke(*self.flags, question='Other?', code=1)
        self.file.write_bytes(png(rows=b'\0\0\0\0'))
        self.invoke(*self.flags, code=1)
        self.generate.assert_not_called()

    def test_input_limits(self):
        for model in [' ', 'm' * 129, 'example:cloud', 'example-cloud']:
            self.invoke(model=model, code=1)
        for question in [' ', 'я' * 16385]:
            self.invoke(question=question, code=1)
        self.generate.assert_not_called()

    def test_unavailable(self):
        self.generate.side_effect = TimeoutError('model unavailable')
        self.invoke(*self.flags, code=1)
        self.generate.assert_called_once()

    def test_opt_in_history_without_image_metadata(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            result = odis.main(['--home', str(self.home), 'vision', str(self.file), 'Цвет?',
                                '--model', 'demo', *self.flags, '--record'])
        self.assertEqual(result, 0, out.getvalue())
        response = json.loads(out.getvalue())
        self.assertEqual(response, {'response': 'answer\n\x1b[31m', 'run': 1})
        self.assertTrue(self.home.exists())
        metadata = io.StringIO()
        with redirect_stdout(metadata):
            self.assertEqual(odis.main(['--home', str(self.home), 'history']), 0)
        rows = json.loads(metadata.getvalue())
        self.assertEqual(rows[0]['kind'], 'vision')
        self.assertEqual(rows[0]['adapter'], 'ollama')
        self.assertIsNone(rows[0]['plan_id'])
        self.assertNotIn('response', rows[0])
        encoded = json.dumps(rows, ensure_ascii=False)
        for private in ('Цвет?', str(self.file), self.review['image']['sha256'], self.digest):
            self.assertNotIn(private, encoded)

        saved = self.file.parent / 'vision.json'
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            result = odis.main(['--home', str(self.home), 'vision', str(self.file), 'Цвет?',
                                '--model', 'demo', *self.flags, '--record', '--save-response'])
        self.assertEqual(result, 0, out.getvalue())
        second = json.loads(out.getvalue())
        self.assertEqual(second['run'], 2)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'export', '2',
                                        '--include-response', '--output', str(saved)]), 0)
        self.assertEqual(json.loads(saved.read_text('utf8'))[0]['response'], 'answer\n\x1b[31m')

    def test_openai_history_records_only_selected_adapter_metadata(self):
        review = images.load(self.file).review('demo', 'Цвет?', 'openai-local')
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            result = odis.main([
                '--home', str(self.home), 'vision', str(self.file), 'Цвет?',
                '--model', 'demo', '--adapter', 'openai-local', '--allow-local',
                '--approve', review['request_sha256'], '--record'])
        self.assertEqual(result, 0, out.getvalue())
        metadata = io.StringIO()
        with redirect_stdout(metadata):
            self.assertEqual(odis.main(['--home', str(self.home), 'history']), 0)
        row = json.loads(metadata.getvalue())[0]
        self.assertEqual(row['adapter'], 'openai-local')
        self.assertNotIn('response', row)

    def test_history_flags_require_success_and_explicit_consent(self):
        self.invoke(*self.flags, '--save-response', code=1)
        self.assertFalse(self.home.exists())
        self.generate.side_effect = TimeoutError('model unavailable')
        self.invoke(*self.flags, '--record', code=1)
        self.assertFalse(self.home.exists())
