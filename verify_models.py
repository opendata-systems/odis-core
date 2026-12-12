"""Strict opt-in release checks. Only fixed labels and outcomes may be printed."""
import os
import sys
import unittest

from modules.ollama import check_model
from test_transport import LiveOllama

CHECKS = (
    ('Text', 'ODIS_TEST_LOCAL_MODEL', 'test_installed_model'),
    ('Vision', 'ODIS_TEST_LOCAL_VISION_MODEL', 'test_installed_vision_model'),
)


def main():
    ready = True
    for label, key, _ in CHECKS:
        try:
            check_model(os.getenv(key, ''))
        except ValueError:
            print(f'{label} configuration invalid. Set {key} to an installed offline model.',
                  file=sys.stderr)
            ready = False
    if not ready:
        print('No model requests sent.', file=sys.stderr)
        return 2

    passed = 0
    for label, _, method in CHECKS:
        result = unittest.TestResult()
        LiveOllama(method).run(result)
        if result.skipped:
            status = 'skipped'
        elif result.testsRun == 1 and result.wasSuccessful() and not result.expectedFailures:
            status = 'passed'
            passed += 1
        else:
            status = 'failed'
        print(f'{label} check {status}.', file=sys.stderr)
    if passed != len(CHECKS):
        print(f'Local model verification incomplete ({passed}/{len(CHECKS)}).', file=sys.stderr)
        return 1
    print('Local text and vision checks passed (2/2).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
