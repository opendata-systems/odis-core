"""Bounded offline summaries for untrusted line-oriented log files."""
import hashlib
import gzip
import json
import os
from pathlib import Path
import re
import stat
import tempfile


MAX_BYTES = 1024 * 1024 * 1024
MAX_LINE_BYTES = 1024 * 1024
CHUNK_BYTES = 64 * 1024
LEVEL_PATTERN = re.compile(
    rb'(?<![A-Za-z0-9_])(CRITICAL|FATAL|ERROR|WARN(?:ING)?|INFO|DEBUG|TRACE)'
    rb'(?![A-Za-z0-9_])', re.IGNORECASE)
SYSLOG_PRI_PATTERN = re.compile(rb'^<([0-9]{1,3})>')
ACCESS_STATUS_PATTERN = re.compile(
    rb'^[^\r\n"]*"[^"\r\n]*"\s+([1-5][0-9]{2})(?:\s|$)')
AUTH_ACCEPTED_PATTERN = re.compile(
    rb'\bAccepted (?:password|publickey|keyboard-interactive/pam) for\b',
    re.IGNORECASE)
AUTH_FAILED_PATTERN = re.compile(
    rb'(?:\bFailed (?:password|publickey|keyboard-interactive/pam) for\b|'
    rb'\bauthentication failure\b|\bincorrect password attempts?\b)',
    re.IGNORECASE)
AUTH_INVALID_PATTERN = re.compile(
    rb'(?:\bInvalid user\b|'
    rb'\bFailed (?:password|publickey|keyboard-interactive/pam) for invalid user\b)',
    re.IGNORECASE)
UFW_ACTION_PATTERN = re.compile(
    rb'\[UFW (ALLOW|BLOCK|REJECT|AUDIT)\]', re.IGNORECASE)


def _normalize_level(value):
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    if value in ('emerg', 'emergency', 'alert', 'crit', 'critical', 'fatal'):
        return 'critical'
    if value in ('err', 'error'):
        return 'error'
    if value in ('warn', 'warning'):
        return 'warning'
    if value in ('notice', 'info', 'informational'):
        return 'info'
    if value in ('debug', 'trace'):
        return 'debug'
    return None


def _priority_level(value):
    """Normalize a journald PRIORITY value without accepting booleans."""
    if isinstance(value, int) and not isinstance(value, bool):
        priority = value
    elif isinstance(value, str) and re.fullmatch(r'[0-7]', value):
        priority = int(value)
    else:
        return None
    if priority <= 2:
        return 'critical'
    if priority == 3:
        return 'error'
    if priority == 4:
        return 'warning'
    if priority <= 6:
        return 'info'
    return 'debug'


def _structured_level(line):
    if not line.lstrip().startswith(b'{'):
        return None
    try:
        record = json.loads(line)
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    candidates = [record.get('level'), record.get('severity'), record.get('log.level')]
    nested = record.get('log')
    if isinstance(nested, dict):
        candidates.append(nested.get('level'))
    for candidate in candidates:
        level = _normalize_level(candidate)
        if level is not None:
            return level
    return _priority_level(record.get('PRIORITY'))


def _syslog_level(line):
    match = SYSLOG_PRI_PATTERN.match(line)
    if match is None:
        return None
    priority = int(match.group(1))
    if priority > 191:
        return None
    severity = priority % 8
    if severity <= 2:
        return 'critical'
    if severity == 3:
        return 'error'
    if severity == 4:
        return 'warning'
    if severity <= 6:
        return 'info'
    return 'debug'


def _level(line):
    structured = _structured_level(line)
    if structured is not None:
        return structured
    syslog = _syslog_level(line)
    if syslog is not None:
        return syslog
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


def _fingerprint(metadata):
    modified_ns = getattr(
        metadata, 'st_mtime_ns', int(metadata.st_mtime * 1_000_000_000))
    return (metadata.st_dev, metadata.st_ino, metadata.st_size, modified_ns)


def _scan(path, max_bytes, consume):
    """Stream stable non-empty lines into a content-free counter callback."""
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
    total = 0
    decoded_total = 0
    lines = 0
    nonempty = 0
    pending = b''

    def record(line):
        nonlocal lines, nonempty
        if len(line) > MAX_LINE_BYTES:
            raise ValueError(f'Log line exceeds the {MAX_LINE_BYTES}-byte limit')
        lines += 1
        if line.strip():
            nonempty += 1
            consume(line)

    def decode(chunk, compressed):
        nonlocal decoded_total, pending
        decoded_total += len(chunk)
        if compressed and decoded_total > max_bytes:
            raise ValueError('Decompressed log exceeds the configured byte limit')
        parts = (pending + chunk).split(b'\n')
        pending = parts.pop()
        for line in parts:
            record(line)
        if len(pending) > MAX_LINE_BYTES:
            raise ValueError(
                f'Log line exceeds the {MAX_LINE_BYTES}-byte limit')

    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError('Log input must be a regular file')
        if metadata.st_size > max_bytes:
            raise ValueError('Log file exceeds the configured byte limit')
        fingerprint = _fingerprint(metadata)
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = -1
            compressed = stream.read(2) == b'\x1f\x8b'
            stream.seek(0)
            if compressed:
                for chunk in iter(lambda: stream.read(CHUNK_BYTES), b''):
                    total += len(chunk)
                    digest.update(chunk)
                if _fingerprint(os.fstat(stream.fileno())) != fingerprint:
                    raise ValueError('Log file changed during read')
                stream.seek(0)
                try:
                    with gzip.GzipFile(fileobj=stream, mode='rb') as decoded:
                        for chunk in iter(lambda: decoded.read(CHUNK_BYTES), b''):
                            decode(chunk, True)
                except (EOFError, OSError):
                    raise ValueError('Cannot decompress log file') from None
            else:
                for chunk in iter(lambda: stream.read(CHUNK_BYTES), b''):
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError('Log file exceeds the configured byte limit')
                    digest.update(chunk)
                    decode(chunk, False)
            if pending:
                record(pending)
            if _fingerprint(os.fstat(stream.fileno())) != fingerprint:
                raise ValueError('Log file changed during read')
    except OSError:
        raise ValueError('Cannot read log file') from None
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    result = {
        'bytes': total,
        'lines': lines,
        'nonempty_lines': nonempty,
        'sha256': digest.hexdigest(),
    }
    if compressed:
        result.update({'compressed': True, 'decoded_bytes': decoded_total})
    return result


def summarize(path, max_bytes=MAX_BYTES):
    """Return content-free severity counts with fixed-memory reading."""
    counts = {name: 0 for name in
              ('critical', 'error', 'warning', 'info', 'debug', 'unknown')}

    def consume(line):
        counts[_level(line)] += 1

    result = _scan(path, max_bytes, consume)
    return json.dumps({**result, 'levels': counts}, indent=2)


def _status_code(line):
    if line.lstrip().startswith(b'{'):
        try:
            record = json.loads(line)
        except (UnicodeDecodeError, ValueError):
            record = None
        if isinstance(record, dict):
            candidates = [record.get('status'), record.get('status_code'),
                          record.get('http.status_code')]
            http = record.get('http')
            if isinstance(http, dict):
                response = http.get('response')
                if isinstance(response, dict):
                    candidates.append(response.get('status_code'))
            for candidate in candidates:
                if isinstance(candidate, int) and not isinstance(candidate, bool):
                    code = candidate
                elif isinstance(candidate, str) and re.fullmatch(r'[1-5][0-9]{2}', candidate):
                    code = int(candidate)
                else:
                    continue
                if 100 <= code <= 599:
                    return code
    match = ACCESS_STATUS_PATTERN.match(line)
    return int(match.group(1)) if match is not None else None


def access_summary(path, max_bytes=MAX_BYTES):
    """Return only HTTP response-class counts from bounded access logs."""
    counts = {name: 0 for name in ('1xx', '2xx', '3xx', '4xx', '5xx', 'unknown')}

    def consume(line):
        code = _status_code(line)
        counts[f'{code // 100}xx' if code is not None else 'unknown'] += 1

    result = _scan(path, max_bytes, consume)
    return json.dumps({**result, 'statuses': counts}, indent=2)


def _auth_event(line):
    message = line
    if line.lstrip().startswith(b'{'):
        try:
            record = json.loads(line)
        except (UnicodeDecodeError, ValueError):
            record = None
        if isinstance(record, dict) and isinstance(record.get('MESSAGE'), str):
            message = record['MESSAGE'].encode('utf-8')
    if AUTH_INVALID_PATTERN.search(message):
        return 'invalid_user'
    if AUTH_ACCEPTED_PATTERN.search(message):
        return 'accepted'
    if AUTH_FAILED_PATTERN.search(message):
        return 'failed'
    return 'unknown'


def auth_summary(path, max_bytes=MAX_BYTES):
    """Return only coarse authentication-event counts from bounded logs."""
    counts = {name: 0 for name in
              ('accepted', 'failed', 'invalid_user', 'unknown')}

    def consume(line):
        counts[_auth_event(line)] += 1

    result = _scan(path, max_bytes, consume)
    return json.dumps({**result, 'authentication': counts}, indent=2)


def _structured_message(line):
    if not line.lstrip().startswith(b'{'):
        return line
    try:
        record = json.loads(line)
    except (UnicodeDecodeError, ValueError):
        return line
    if isinstance(record, dict) and isinstance(record.get('MESSAGE'), str):
        return record['MESSAGE'].encode('utf-8')
    return line


def firewall_summary(path, max_bytes=MAX_BYTES):
    """Return only coarse UFW action counts from bounded firewall logs."""
    counts = {name: 0 for name in
              ('allow', 'block', 'reject', 'audit', 'unknown')}

    def consume(line):
        match = UFW_ACTION_PATTERN.search(_structured_message(line))
        action = match.group(1).decode('ascii').lower() if match else 'unknown'
        counts[action] += 1

    result = _scan(path, max_bytes, consume)
    return json.dumps({**result, 'firewall': counts}, indent=2)


def compare_firewall(baseline_path, current_path, max_bytes=MAX_BYTES):
    """Compare two UFW logs using only action deltas and source metadata."""
    baseline = json.loads(firewall_summary(baseline_path, max_bytes))
    current = json.loads(firewall_summary(current_path, max_bytes))
    return json.dumps({
        'baseline_sha256': baseline['sha256'],
        'current_sha256': current['sha256'],
        'changed': baseline['sha256'] != current['sha256'],
        'bytes_delta': current['bytes'] - baseline['bytes'],
        'lines_delta': current['lines'] - baseline['lines'],
        'nonempty_lines_delta': (
            current['nonempty_lines'] - baseline['nonempty_lines']),
        'firewall_deltas': {
            name: current['firewall'][name] - baseline['firewall'][name]
            for name in baseline['firewall']
        },
    }, indent=2)


def compare_auth(baseline_path, current_path, max_bytes=MAX_BYTES):
    """Compare two auth logs using only outcome deltas and source metadata."""
    baseline = json.loads(auth_summary(baseline_path, max_bytes))
    current = json.loads(auth_summary(current_path, max_bytes))
    return json.dumps({
        'baseline_sha256': baseline['sha256'],
        'current_sha256': current['sha256'],
        'changed': baseline['sha256'] != current['sha256'],
        'bytes_delta': current['bytes'] - baseline['bytes'],
        'lines_delta': current['lines'] - baseline['lines'],
        'nonempty_lines_delta': (
            current['nonempty_lines'] - baseline['nonempty_lines']),
        'authentication_deltas': {
            name: current['authentication'][name] - baseline['authentication'][name]
            for name in baseline['authentication']
        },
    }, indent=2)


def compare_access(baseline_path, current_path, max_bytes=MAX_BYTES):
    """Compare two access logs using only response-class deltas."""
    baseline = json.loads(access_summary(baseline_path, max_bytes))
    current = json.loads(access_summary(current_path, max_bytes))
    return json.dumps({
        'baseline_sha256': baseline['sha256'],
        'current_sha256': current['sha256'],
        'changed': baseline['sha256'] != current['sha256'],
        'bytes_delta': current['bytes'] - baseline['bytes'],
        'lines_delta': current['lines'] - baseline['lines'],
        'nonempty_lines_delta': (
            current['nonempty_lines'] - baseline['nonempty_lines']),
        'status_deltas': {
            name: current['statuses'][name] - baseline['statuses'][name]
            for name in baseline['statuses']
        },
    }, indent=2)


def compare(baseline_path, current_path, max_bytes=MAX_BYTES):
    """Compare two bounded logs using only content-free summaries."""
    baseline = json.loads(summarize(baseline_path, max_bytes))
    current = json.loads(summarize(current_path, max_bytes))
    return json.dumps({
        'baseline_sha256': baseline['sha256'],
        'current_sha256': current['sha256'],
        'changed': baseline['sha256'] != current['sha256'],
        'bytes_delta': current['bytes'] - baseline['bytes'],
        'lines_delta': current['lines'] - baseline['lines'],
        'nonempty_lines_delta': (
            current['nonempty_lines'] - baseline['nonempty_lines']),
        'level_deltas': {
            name: current['levels'][name] - baseline['levels'][name]
            for name in baseline['levels']
        },
    }, indent=2)


def _file_digest(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _remove_own_link(staged, published):
    try:
        if os.path.samefile(staged, published):
            published.unlink()
    except FileNotFoundError:
        pass


def _export_report(report, output, checksum, stem, description):
    output = Path(output)
    if output.suffix.lower() != '.json':
        raise ValueError('Choose a new .json file')
    sidecar = Path(str(output) + '.sha256')
    try:
        with tempfile.TemporaryDirectory(dir=output.parent, prefix='.odis-') as folder:
            staged = Path(folder) / f'{stem}.json'
            with open(staged, 'x', encoding='utf-8',
                      opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
                json.dump(report, stream, indent=2)
                stream.write('\n')
            staged_checksum = Path(folder) / f'{stem}.json.sha256'
            if checksum:
                with open(staged_checksum, 'x', encoding='ascii',
                          opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
                    stream.write(_file_digest(staged) + '\n')
            published = False
            try:
                os.link(staged, output)
                published = True
                if checksum:
                    os.link(staged_checksum, sidecar)
            except FileExistsError:
                if published:
                    _remove_own_link(staged, output)
                raise ValueError(
                    'Destination or checksum exists. Choose a new .json file.') from None
            except OSError:
                if published:
                    _remove_own_link(staged, output)
                raise
    except ValueError:
        raise
    except OSError:
        raise ValueError(f'Cannot write {description} export') from None
    suffix = ' with SHA-256' if checksum else ''
    return f'Exported {description}{suffix}'


def export_summary(path, output, max_bytes=MAX_BYTES, checksum=False,
                   expected_sha256=None):
    """Publish a new protected content-free summary without replacing files."""
    summary = json.loads(summarize(path, max_bytes))
    if expected_sha256 is not None:
        if not re.fullmatch(r'[0-9a-f]{64}', expected_sha256):
            raise ValueError('Expected log SHA-256 must be 64 lowercase hex characters')
        if summary['sha256'] != expected_sha256:
            raise ValueError('Log file changed since review')
    return _export_report(summary, output, checksum, 'log-summary', 'log summary')


def export_access_summary(path, output, max_bytes=MAX_BYTES, checksum=False,
                          expected_sha256=None):
    """Publish protected HTTP status-class counts without request content."""
    summary = json.loads(access_summary(path, max_bytes))
    if expected_sha256 is not None:
        if not re.fullmatch(r'[0-9a-f]{64}', expected_sha256):
            raise ValueError(
                'Expected access-log SHA-256 must be 64 lowercase hex characters')
        if summary['sha256'] != expected_sha256:
            raise ValueError('Access log file changed since review')
    return _export_report(
        summary, output, checksum, 'access-log-summary', 'access log summary')


def export_auth_summary(path, output, max_bytes=MAX_BYTES, checksum=False,
                        expected_sha256=None):
    """Publish protected authentication counts without identity or content."""
    summary = json.loads(auth_summary(path, max_bytes))
    if expected_sha256 is not None:
        if not re.fullmatch(r'[0-9a-f]{64}', expected_sha256):
            raise ValueError(
                'Expected auth-log SHA-256 must be 64 lowercase hex characters')
        if summary['sha256'] != expected_sha256:
            raise ValueError('Authentication log file changed since review')
    return _export_report(
        summary, output, checksum, 'auth-log-summary',
        'authentication log summary')


def export_firewall_summary(path, output, max_bytes=MAX_BYTES, checksum=False,
                            expected_sha256=None):
    """Publish protected UFW counts without packet fields or content."""
    summary = json.loads(firewall_summary(path, max_bytes))
    if expected_sha256 is not None:
        if not re.fullmatch(r'[0-9a-f]{64}', expected_sha256):
            raise ValueError(
                'Expected firewall-log SHA-256 must be 64 lowercase hex characters')
        if summary['sha256'] != expected_sha256:
            raise ValueError('Firewall log file changed since review')
    return _export_report(
        summary, output, checksum, 'firewall-log-summary',
        'firewall log summary')


def export_firewall_comparison(baseline_path, current_path, output,
                               max_bytes=MAX_BYTES, checksum=False,
                               expected_baseline_sha256=None,
                               expected_current_sha256=None):
    """Publish protected UFW action deltas without packet content."""
    report = json.loads(compare_firewall(
        baseline_path, current_path, max_bytes))
    for expected, key, label in (
            (expected_baseline_sha256, 'baseline_sha256', 'Baseline'),
            (expected_current_sha256, 'current_sha256', 'Current')):
        if expected is None:
            continue
        if not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError(
                f'Expected {label.lower()} SHA-256 must be 64 lowercase hex characters')
        if report[key] != expected:
            raise ValueError(f'{label} firewall log changed since review')
    return _export_report(
        report, output, checksum, 'firewall-log-comparison',
        'firewall log comparison')


def export_auth_comparison(baseline_path, current_path, output,
                           max_bytes=MAX_BYTES, checksum=False,
                           expected_baseline_sha256=None,
                           expected_current_sha256=None):
    """Publish protected authentication deltas without identity or content."""
    report = json.loads(compare_auth(baseline_path, current_path, max_bytes))
    for expected, key, label in (
            (expected_baseline_sha256, 'baseline_sha256', 'Baseline'),
            (expected_current_sha256, 'current_sha256', 'Current')):
        if expected is None:
            continue
        if not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError(
                f'Expected {label.lower()} SHA-256 must be 64 lowercase hex characters')
        if report[key] != expected:
            raise ValueError(f'{label} authentication log changed since review')
    return _export_report(
        report, output, checksum, 'auth-log-comparison',
        'authentication log comparison')


def export_access_comparison(baseline_path, current_path, output,
                             max_bytes=MAX_BYTES, checksum=False,
                             expected_baseline_sha256=None,
                             expected_current_sha256=None):
    """Publish protected access-log deltas without request content."""
    report = json.loads(compare_access(
        baseline_path, current_path, max_bytes))
    for expected, key, label in (
            (expected_baseline_sha256, 'baseline_sha256', 'Baseline'),
            (expected_current_sha256, 'current_sha256', 'Current')):
        if expected is None:
            continue
        if not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError(
                f'Expected {label.lower()} SHA-256 must be 64 lowercase hex characters')
        if report[key] != expected:
            raise ValueError(f'{label} access log changed since review')
    return _export_report(
        report, output, checksum, 'access-log-comparison',
        'access log comparison')


def export_comparison(baseline_path, current_path, output,
                      max_bytes=MAX_BYTES, checksum=False,
                      expected_baseline_sha256=None,
                      expected_current_sha256=None):
    """Publish content-free comparison deltas without replacing files."""
    report = json.loads(compare(baseline_path, current_path, max_bytes))
    for expected, key, label in (
            (expected_baseline_sha256, 'baseline_sha256', 'Baseline'),
            (expected_current_sha256, 'current_sha256', 'Current')):
        if expected is None:
            continue
        if not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError(
                f'Expected {label.lower()} SHA-256 must be 64 lowercase hex characters')
        if report[key] != expected:
            raise ValueError(f'{label} log changed since review')
    return _export_report(
        report, output, checksum, 'log-comparison', 'log comparison')
