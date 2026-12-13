"""Strict opt-in release checks. Only fixed labels and outcomes may be printed."""
import os
import sys
import unittest

import odis
from modules import adapters, images

CHECKS = (
    ('Text', 'ODIS_TEST_LOCAL_MODEL', 'ODIS_TEST_LOCAL_ADAPTER', 'text'),
    ('Vision', 'ODIS_TEST_LOCAL_VISION_MODEL',
     'ODIS_TEST_LOCAL_VISION_ADAPTER', 'vision'),
)


def main():
    ready = True
    configured = []
    for label, key, adapter_key, modality in CHECKS:
        adapter = os.getenv(adapter_key, 'ollama')
        model = os.getenv(key, '')
        try:
            adapters.check(adapter, model)
            if not adapters.supports(adapter, modality):
                raise ValueError('Unsupported modality')
        except ValueError:
            print(f'{label} configuration invalid. Set {key} and {adapter_key} '
                  'for a supported installed offline model.',
                  file=sys.stderr)
            ready = False
        configured.append((adapter, model, modality))
    if not ready:
        print('No model requests sent.', file=sys.stderr)
        return 2

    passed = 0
    for (label, _, _, _), (adapter, model, modality) in zip(CHECKS, configured):
        try:
            if modality == 'vision':
                reply = odis.generate(
                    adapter, model, 'Name the dominant color.',
                    image=images.synthetic_red_square().data)
            else:
                reply = odis.generate(adapter, model, 'Reply with the word ODIS.')
            if not isinstance(reply, str) or not reply.strip():
                raise ValueError('Empty reply')
        except unittest.SkipTest:
            status = 'skipped'
        except Exception:
            status = 'failed'
        else:
            status = 'passed'
            passed += 1
        print(f'{label} check {status}.', file=sys.stderr)
    if passed != len(CHECKS):
        print(f'Local model verification incomplete ({passed}/{len(CHECKS)}).', file=sys.stderr)
        return 1
    print('Local text and vision checks passed (2/2).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
