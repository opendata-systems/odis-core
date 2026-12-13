"""Check the requested stable tag before publishing a GitHub release."""
from pathlib import Path
import re
import subprocess
import sys

import verify_models
from odis import VERSION


def valid(tag, version):
    return tag == 'v' + version and bool(re.fullmatch(r'v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', tag))


ROOT = Path(__file__).resolve().parent


def git(*args):
    return subprocess.check_output(
        ['git', *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
    ).strip()


def check(tag, prepare=False):
    if not valid(tag, VERSION):
        sys.exit('Expected a stable tag matching the application version')
    if not (ROOT / 'LICENSE').read_text().strip():
        sys.exit('Empty license')
    commit = git('rev-parse', 'HEAD')
    receipt = f'ODIS {tag} local text and vision checks passed (2/2) at {commit}'
    if prepare:
        if git('status', '--porcelain'):
            sys.exit('Run verification from a clean checkout')
        if verify_models.main() != 0:
            sys.exit('Local model verification incomplete')
        if git('status', '--porcelain') or git('rev-parse', 'HEAD') != commit:
            sys.exit('Checkout changed during verification')
        print(f"git tag -a {tag} {commit} -m '{receipt}'")
        return
    ref = 'refs/tags/' + tag
    if (git('rev-parse', ref + '^{commit}') != commit or
            git('cat-file', '-t', ref) != 'tag' or
            git('for-each-ref', '--format=%(contents:subject)', ref) != receipt):
        sys.exit('Expected the annotated tag from check_release.py --prepare')


if __name__ == '__main__':
    args = sys.argv[1:]
    prepare = len(args) == 2 and args[0] == '--prepare'
    if not prepare and len(args) != 1:
        sys.exit('Usage: python3 check_release.py [--prepare] vX.Y.Z')
    try:
        check(args[-1], prepare)
    except (OSError, subprocess.CalledProcessError):
        sys.exit('Cannot read the release checkout, license or tag')
