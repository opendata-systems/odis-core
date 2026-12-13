import unittest
from check_release import valid


class Release(unittest.TestCase):
    def test_matches(self):
        self.assertTrue(valid('v0.1.0', '0.1.0'))

    def test_rejects_development(self):
        self.assertFalse(valid('v0.1.0-dev', '0.1.0-dev'))

    def test_rejects_mismatch(self):
        self.assertFalse(valid('v0.1.1', '0.1.0'))


class ReleaseGate(unittest.TestCase):
    def test_prepare_requires_both_checks_and_unchanged_checkout(self):
        import check_release as release
        from unittest.mock import patch
        tag = 'v' + release.VERSION
        for calls, result in [(['abc', 'dirty'], 0), (['abc', ''], 1),
                              (['abc', ''], 2), (['abc', '', '', 'def'], 0)]:
            with patch.object(release, 'git', side_effect=calls), patch.object(
                    release.verify_models, 'main', return_value=result) as verify:
                with self.assertRaises(SystemExit):
                    release.check(tag, prepare=True)
                if calls[1]:
                    verify.assert_not_called()

    def test_tag_must_match_verified_commit(self):
        import check_release as release
        from unittest.mock import patch
        tag = 'v' + release.VERSION
        receipt = f'ODIS {tag} local text and vision checks passed (2/2) at abc'
        for calls in [['abc', 'def'], ['abc', 'abc', 'commit'],
                      ['abc', 'abc', 'tag', 'unverified']]:
            with patch.object(release, 'git', side_effect=calls), self.assertRaises(SystemExit):
                release.check(tag)
        with patch.object(release, 'git', side_effect=['abc', 'abc', 'tag', receipt]):
            release.check(tag)
