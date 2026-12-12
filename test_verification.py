import io
import os
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

from modules import ollama
import verify_models


class Verification(unittest.TestCase):
    def verify(self, replies, expected, text='sample', vision='vision'):
        environ = {'ODIS_TEST_LOCAL_MODEL': text, 'ODIS_TEST_LOCAL_VISION_MODEL': vision}
        stream = io.StringIO()
        with patch.dict(os.environ, environ), patch('odis.generate', side_effect=replies) as generate:
            with redirect_stdout(stream), redirect_stderr(stream):
                self.assertEqual(verify_models.main(), expected)
        self.assertNotIn('sensitive', stream.getvalue())
        return generate

    def test_preflight_both_before_inference(self):
        for model in ('', 'remote:cloud', 'demo-CLOUD', 'demo-cloud '):
            self.verify([], 2, vision=model).assert_not_called()
        self.verify([], 2, text='').assert_not_called()

    def test_required_results(self):
        for failure in (TimeoutError('sensitive'), unittest.SkipTest('sensitive'), ' '):
            self.verify(['sensitive', failure], 1)
        requests = self.verify(['sensitive', 'sensitive'], 0).call_args_list
        self.assertEqual(len(requests), 2)
        self.assertNotIn('image', requests[0].kwargs)
        self.assertTrue(requests[1].kwargs['image'].startswith(b'\x89PNG'))

    @patch('modules.ollama.http.client.HTTPConnection')
    def test_adapter_checks_before_connecting(self, connect):
        for model in ('demo:cloud', 'DEMO-CLOUD', 'demo:cloud ', '', 'x' * 129):
            with self.assertRaises(ValueError):
                ollama.generate(model, 'test')
        connect.assert_not_called()
