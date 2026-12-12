import unittest
from check_release import valid


class Release(unittest.TestCase):
    def test_matches(self):
        self.assertTrue(valid('v0.1.0', '0.1.0'))

    def test_rejects_development(self):
        self.assertFalse(valid('v0.1.0-dev', '0.1.0-dev'))

    def test_rejects_mismatch(self):
        self.assertFalse(valid('v0.1.1', '0.1.0'))
