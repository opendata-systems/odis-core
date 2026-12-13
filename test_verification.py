import io
import os
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch

from modules import ollama
import verify_models


class Verification(unittest.TestCase):
    def verify(self, replies, expected, text='sample', vision='vision',
               text_adapter='ollama', vision_adapter='ollama'):
        environ = {
            'ODIS_TEST_LOCAL_MODEL': text,
            'ODIS_TEST_LOCAL_VISION_MODEL': vision,
            'ODIS_TEST_LOCAL_ADAPTER': text_adapter,
            'ODIS_TEST_LOCAL_VISION_ADAPTER': vision_adapter,
        }
        stream = io.StringIO()
        with patch.dict(os.environ, environ), patch('odis.generate', side_effect=replies) as generate:
            with redirect_stdout(stream), redirect_stderr(stream):
                self.assertEqual(verify_models.main(), expected)
        self.assertNotIn('sensitive', stream.getvalue())
        self.report = stream.getvalue()
        return generate

    def test_preflight_both_before_inference(self):
        for model in ('', 'remote:cloud', 'demo-CLOUD', 'demo-cloud '):
            self.verify([], 2, vision=model).assert_not_called()
        self.verify([], 2, text='').assert_not_called()
        self.verify([], 2, text_adapter='missing').assert_not_called()
        self.verify([], 2, vision_adapter='missing').assert_not_called()

    def test_required_results(self):
        for failure in (TimeoutError('sensitive'), unittest.SkipTest('sensitive'), ' '):
            self.verify(['sensitive', failure], 1)
        requests = self.verify(['sensitive', 'sensitive'], 0).call_args_list
        self.assertEqual(len(requests), 2)
        self.assertNotIn('image', requests[0].kwargs)
        self.assertTrue(requests[1].kwargs['image'].startswith(b'\x89PNG'))

    def test_each_check_uses_its_explicit_adapter(self):
        requests = self.verify(
            ['sensitive', 'sensitive'], 0,
            text_adapter='openai-local', vision_adapter='openai-local').call_args_list
        self.assertEqual(requests[0].args[:2], ('openai-local', 'sample'))
        self.assertEqual(requests[1].args[:2], ('openai-local', 'vision'))

    @patch('modules.ollama.http.client.HTTPConnection')
    def test_adapter_checks_before_connecting(self, connect):
        for model in ('demo:cloud', 'DEMO-CLOUD', 'demo:cloud ', '', 'x' * 129):
            with self.assertRaises(ValueError):
                ollama.generate(model, 'test')
        connect.assert_not_called()

    def test_missing_configuration_reports_both_without_requests(self):
        self.verify([], 2, text='', vision='sensitive:cloud').assert_not_called()
        self.assertIn('ODIS_TEST_LOCAL_MODEL', self.report)
        self.assertIn('ODIS_TEST_LOCAL_VISION_MODEL', self.report)
        self.assertIn('No model requests sent.', self.report)

    def test_per_model_report_omits_private_details(self):
        requests = self.verify([TimeoutError('sensitive'), 'sensitive'], 1,
                               text='sensitive-text', vision='sensitive-vision')
        self.assertEqual(requests.call_count, 2)
        self.assertIn('Text check failed.', self.report)
        self.assertIn('Vision check passed.', self.report)
        self.assertIn('(1/2)', self.report)
        self.verify(['sensitive', unittest.SkipTest('sensitive')], 1)
        self.assertIn('Text check passed.', self.report)
        self.assertIn('Vision check skipped.', self.report)
        self.verify(['sensitive', 'sensitive'], 0)
        self.assertIn('(2/2)', self.report)
