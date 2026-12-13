"""Bounded offline summaries for untrusted line-oriented log files."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat


MAX_BYTES = 64 * 1024 * 1024
LEVEL_PATTERN = re.compile(
    rb'(?<![A-Za-z0-9_])(CRITICAL|FATAL|ERROR|WARN(?:ING)?|INFO|DEBUG|TRACE)'
    rb'(?![A-Za-z0-9_])', re.IGNORECASE)


def _level(line):
    match = LEVEL_PATTERN.search(line)
    if match is None:
        return 'unknown'
    value = match.group(1).lower()
    if value in (b'critical', b'fatal'):
        return 'critical'
    if value == b'error':
        return 'error'
    if value in (b'warn', b'warning'):
        return 'warning'
    if value == b'info':
        return 'info'
    return 'debug'


def summarize(path, max_bytes=MAX_BYTES):
    """Return content-free counts and a digest without retaining log lines."""
    if not 1 <= max_bytes <= MAX_BYTES:
        raise ValueError(f'Log byte limit must be 1–{MAX_BYTES}')
    flags = os.O_RDONLY
    if hasattr(os, 'O_NOFOLLOW'):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(Path(path), flags)
    except OSError:
        raise ValueError('Cannot read log file') from None
    digest = hashlib.sha256()
    counts = {name: 0 for name in
              ('critical', 'error', 'warning', 'info', 'debug', 'unknown')}
    total = 0
    lines = 0
    nonempty = 0
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError('Log input must be a regular file')
        if metadata.st_size > max_bytes:
            raise ValueError('Log file exceeds the configured byte limit')
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = -1
            for line in stream:
                total += len(line)
                if total > max_bytes:
                    raise ValueError('Log file exceeds the configured byte limit')
                digest.update(line)
                lines += 1
                if line.strip():
                    nonempty += 1
                    counts[_level(line)] += 1
    except OSError:
        raise ValueError('Cannot read log file') from None
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    return json.dumps({
        'bytes': total,
        'lines': lines,
        'nonempty_lines': nonempty,
        'levels': counts,
        'sha256': digest.hexdigest(),
    }, indent=2)
