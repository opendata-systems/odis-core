"""Check the requested stable tag before publishing a GitHub release."""
from pathlib import Path
import re
import sys

from odis import VERSION


def valid(tag, version):
    return tag == 'v' + version and bool(re.fullmatch(r'v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', tag))


if __name__ == '__main__':
    if len(sys.argv) != 2 or not valid(sys.argv[1], VERSION):
        sys.exit('Expected a stable tag matching the application version')
    if not Path(__file__).with_name('LICENSE').read_text().strip():
        sys.exit('Empty license')
