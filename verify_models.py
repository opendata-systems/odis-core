"""Strict opt-in check for release maintainers. Never print model inputs or outputs."""
import os
import sys
import unittest

from modules.ollama import check_model
from test_transport import LiveOllama


def main():
    for key in ('ODIS_TEST_LOCAL_MODEL', 'ODIS_TEST_LOCAL_VISION_MODEL'):
        try:
            check_model(os.getenv(key, ''))
        except ValueError:
            print(f'Set {key} to an installed offline model before verification.', file=sys.stderr)
            return 2

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LiveOllama)
    result = unittest.TestResult()
    suite.run(result)
    if (not result.wasSuccessful() or result.skipped or result.testsRun != 2
            or result.expectedFailures):
        print('Local model verification incomplete. Check text and vision separately.',
              file=sys.stderr)
        return 1
    print('Local text and vision checks passed (2/2).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
