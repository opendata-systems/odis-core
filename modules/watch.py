"""Foreground, in-memory polling of one local append-only log."""
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
import time

from modules import logs


BATCH_BYTES = 4 * 1024 * 1024
ANCHOR_BYTES = 64
MAX_MISSING_POLLS = 3
MAX_SESSION_BYTES = 64 * 1024
SESSION_EVENTS = ('started', 'update', 'reset', 'replaced', 'resumed', 'missing')
UTC_PATTERN = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z')
SESSION_FORMAT = 'odis-watch-session-v1'
COMPARISON_FORMAT = 'odis-watch-session-comparison-v1'


def _utc():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _anchor(stream, offset):
    size = min(ANCHOR_BYTES, offset)
    stream.seek(offset - size)
    return stream.read(size)


class Watch:
    def __init__(self, path, kind='severity', from_start=False):
        self.path = path
        self.field, self.labels, self.classify = logs.KINDS[kind]
        self.identity = None
        self.offset = 0
        self.anchor = b''
        self.pending = b''
        self.skip_partial = False
        self.from_start = from_start
        self.missing = 0

    def poll(self, limits=None):
        try:
            with os.fdopen(logs.open_log(self.path), 'rb', buffering=0) as stream:
                report = self._read(stream)
        except logs.MissingLog:
            if self.identity is None or self.missing >= MAX_MISSING_POLLS:
                raise
            self.missing += 1
            report = {'event': 'missing', 'lines': 0, self.field: dict.fromkeys(self.labels, 0),
                      'backlog_bytes': None}
        except OSError:
            raise ValueError('Cannot read log file') from None
        else:
            if self.missing and report['event'] == 'update':
                report['event'] = 'resumed'
            self.missing = 0
        if limits:
            counts = report[self.field]
            report['exceeded'] = [name for name, limit in limits.items()
                                  if counts[name] > limit]
        return report

    def _read(self, stream):
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError('Log input must be a regular file')
        if stream.read(2) == b'\x1f\x8b':
            raise ValueError('Watch requires an uncompressed log')
        identity = (metadata.st_dev, metadata.st_ino)
        size = metadata.st_size
        event = 'update'
        if self.identity is None:
            event = 'started'
            if not self.from_start:
                self.offset = size
                self.anchor = _anchor(stream, size)
                self.skip_partial = bool(size and not self.anchor.endswith(b'\n'))
        elif identity != self.identity:
            event = 'replaced'
        elif size < self.offset or _anchor(stream, self.offset) != self.anchor:
            event = 'reset'
        if event in ('reset', 'replaced'):
            self.offset = 0
            self.pending = b''
            self.skip_partial = False
            self.anchor = b''
        self.identity = identity
        stream.seek(self.offset)
        target = min(size, self.offset + BATCH_BYTES)
        counts = dict.fromkeys(self.labels, 0)
        lines = 0
        while self.offset < target:
            chunk = stream.read(min(logs.CHUNK_BYTES, target - self.offset))
            if not chunk:
                raise ValueError('Log changed during watch read')
            self.offset += len(chunk)
            self.anchor = (self.anchor + chunk)[-ANCHOR_BYTES:]
            if self.skip_partial:
                _, newline, chunk = chunk.partition(b'\n')
                self.skip_partial = not newline
            parts = (self.pending + chunk).split(b'\n')
            if any(len(part) > logs.MAX_LINE_BYTES for part in parts):
                raise ValueError(f'Log line exceeds the {logs.MAX_LINE_BYTES}-byte limit')
            self.pending = parts.pop()
            lines += len(parts)
            for line in parts:
                if line.strip():
                    counts[self.classify(line)] += 1
        if _anchor(stream, self.offset) != self.anchor:
            raise ValueError('Log changed during watch read')
        return {'event': event, 'lines': lines, self.field: counts,
                'backlog_bytes': size - self.offset}


def parse_limits(kind, options):
    """Validate every counter before opening the source."""
    labels = logs.KINDS[kind][1]
    limits = {}
    for option in options:
        name, _, value = option.partition('=')
        if (name not in labels or name in limits or not value.isascii()
                or not value.isdecimal() or len(value) > 10):
            raise ValueError('Use distinct --max COUNTER=COUNT values (0–9999999999). '
                             'Available counters are ' + ', '.join(labels))
        limits[name] = int(value)
    return limits


def parse_increase_limits(options):
    """Validate content-free comparison limits before reading either report."""
    labels = set().union(*(definition[1] for definition in logs.KINDS.values()))
    limits = {}
    for option in options:
        name, _, value = option.partition('=')
        if (name not in labels or name in limits or not value.isascii()
                or not value.isdecimal() or len(value) > 10):
            raise ValueError(
                'Use distinct --max-counter-increase COUNTER=COUNT values '
                '(0–9999999999)')
        limits[name] = int(value)
    return limits


class Session:
    """Aggregate content-free poll metadata without retaining source details."""

    def __init__(self, kind, from_start, limits):
        field, labels, _ = logs.KINDS[kind]
        self.kind = kind
        self.field = field
        self.from_start = from_start
        self.limits = dict(limits)
        self.polls = 0
        self.lines = 0
        self.alert_polls = 0
        self.events = dict.fromkeys(
            ('started', 'update', 'reset', 'replaced', 'resumed', 'missing'), 0)
        self.counts = dict.fromkeys(labels, 0)
        self.started_utc = _utc()
        self.started_monotonic_ns = time.monotonic_ns()
        self.ended_utc = None
        self.duration_ms = None
        self.ended = None

    def add(self, report):
        self.polls += 1
        self.lines += report['lines']
        self.events[report['event']] += 1
        self.alert_polls += bool(report.get('exceeded'))
        for name, count in report[self.field].items():
            self.counts[name] += count

    def finish(self, ended):
        if self.ended is None:
            self.ended = ended
            self.ended_utc = _utc()
            self.duration_ms = max(
                0, (time.monotonic_ns() - self.started_monotonic_ns) // 1_000_000)
        elif self.ended != ended:
            raise ValueError('Watch session already has a different completion reason')

    def report(self):
        if self.ended is None:
            raise ValueError('Stop the watch session before export')
        return {
            'format': SESSION_FORMAT,
            'kind': self.kind,
            'from_start': self.from_start,
            'started_utc': self.started_utc,
            'ended_utc': self.ended_utc,
            'duration_ms': self.duration_ms,
            'ended': self.ended,
            'polls': self.polls,
            'lines': self.lines,
            'alert_polls': self.alert_polls,
            'limits': self.limits,
            'events': self.events,
            self.field: self.counts,
        }


def export_session(session, ended, output, checksum=False):
    session.finish(ended)
    return logs._export_report(
        session.report(), output, checksum,
        'log-watch-session', 'log watch session')


def validate_session_output(output, checksum=False):
    if output is not None and output.suffix.lower() != '.json':
        raise ValueError('Choose a new .json file')
    if output is not None:
        sidecar = str(output) + '.sha256'
        if os.path.lexists(output) or (checksum and os.path.lexists(sidecar)):
            raise ValueError('Destination or checksum exists. Choose a new .json file.')


def _session_report(path):
    """Read one small, stable export and accept only the public session schema."""
    descriptor = -1
    try:
        descriptor = logs.open_log(path)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_SESSION_BYTES:
            raise ValueError
        fingerprint = logs._fingerprint(metadata)
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = -1
            content = stream.read(MAX_SESSION_BYTES + 1)
            if (len(content) != metadata.st_size
                    or logs._fingerprint(os.fstat(stream.fileno())) != fingerprint):
                raise ValueError

        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError
                result[key] = value
            return result

        report = json.loads(content.decode('utf-8'), object_pairs_hook=unique_object)
        if not isinstance(report, dict) or report.get('kind') not in logs.KINDS:
            raise ValueError
        kind = report['kind']
        field, labels, _ = logs.KINDS[kind]
        required = {
            'kind', 'from_start', 'ended', 'polls', 'lines', 'alert_polls',
            'limits', 'events', field,
        }
        optional = {'format', 'started_utc', 'ended_utc', 'duration_ms'}
        if not required <= report.keys() or report.keys() - required - optional:
            raise ValueError
        if 'format' in report and report['format'] != SESSION_FORMAT:
            raise ValueError
        if type(report['from_start']) is not bool or report['ended'] not in (
                'polls', 'alert', 'stopped'):
            raise ValueError

        def count(value, maximum=None):
            return (type(value) is int and value >= 0
                    and (maximum is None or value <= maximum))

        if not all(count(report[name]) for name in ('polls', 'lines', 'alert_polls')):
            raise ValueError
        if report['polls'] < 1 or report['alert_polls'] > report['polls']:
            raise ValueError
        if (not isinstance(report['events'], dict)
                or set(report['events']) != set(SESSION_EVENTS)
                or not all(count(value) for value in report['events'].values())
                or sum(report['events'].values()) != report['polls']):
            raise ValueError
        if (not isinstance(report[field], dict)
                or set(report[field]) != set(labels)
                or not all(count(value) for value in report[field].values())
                or sum(report[field].values()) > report['lines']):
            raise ValueError
        if (not isinstance(report['limits'], dict)
                or not set(report['limits']) <= set(labels)
                or not all(count(value, 9_999_999_999)
                           for value in report['limits'].values())):
            raise ValueError
        has_start = 'started_utc' in report
        if has_start != ('ended_utc' in report):
            raise ValueError
        if has_start and not all(
                isinstance(report[name], str) and UTC_PATTERN.fullmatch(report[name])
                for name in ('started_utc', 'ended_utc')):
            raise ValueError
        if ('duration_ms' in report
                and (not has_start or not count(report['duration_ms']))):
            raise ValueError
        return report, hashlib.sha256(content).hexdigest()
    except (OSError, ValueError, UnicodeError, RecursionError, logs.MissingLog):
        raise ValueError('Invalid watch session report') from None
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _verify_session_checksum(path, digest):
    """Verify the sidecar without following links or reopening the session export."""
    descriptor = -1
    try:
        descriptor = logs.open_log(Path(str(path) + '.sha256'))
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or not 64 <= metadata.st_size <= 65:
            raise ValueError
        fingerprint = logs._fingerprint(metadata)
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = -1
            content = stream.read(66)
            if (len(content) != metadata.st_size
                    or logs._fingerprint(os.fstat(stream.fileno())) != fingerprint):
                raise ValueError
        expected = content.decode('ascii').strip()
        if not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError
        if not hmac.compare_digest(digest, expected):
            raise ValueError('Watch session checksum does not match')
    except logs.MissingLog:
        raise ValueError('Choose watch session exports with .sha256 files') from None
    except (OSError, UnicodeError, RecursionError):
        raise ValueError('Invalid watch session checksum') from None
    except ValueError as exc:
        if str(exc) == 'Watch session checksum does not match':
            raise
        raise ValueError('Invalid watch session checksum') from None
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def compare_sessions(baseline_path, current_path, require_checksums=False):
    """Compare two strict content-free session exports without reading source logs."""
    baseline, baseline_sha256 = _session_report(baseline_path)
    current, current_sha256 = _session_report(current_path)
    if require_checksums:
        _verify_session_checksum(baseline_path, baseline_sha256)
        _verify_session_checksum(current_path, current_sha256)
    if baseline['kind'] != current['kind']:
        raise ValueError('Watch session kinds do not match')
    field, _, _ = logs.KINDS[baseline['kind']]
    result = {
        'format': COMPARISON_FORMAT,
        'kind': baseline['kind'],
        'input_checksums_verified': require_checksums,
        'baseline_sha256': baseline_sha256,
        'current_sha256': current_sha256,
        'from_start_changed': baseline['from_start'] != current['from_start'],
        'baseline_ended': baseline['ended'],
        'current_ended': current['ended'],
        'limits_changed': baseline['limits'] != current['limits'],
        'polls_delta': current['polls'] - baseline['polls'],
        'lines_delta': current['lines'] - baseline['lines'],
        'alert_polls_delta': current['alert_polls'] - baseline['alert_polls'],
        'event_deltas': {
            name: current['events'][name] - baseline['events'][name]
            for name in SESSION_EVENTS
        },
        field + '_deltas': {
            name: current[field][name] - baseline[field][name]
            for name in baseline[field]
        },
    }
    if 'duration_ms' in baseline and 'duration_ms' in current:
        result['duration_ms_delta'] = current['duration_ms'] - baseline['duration_ms']
    return json.dumps(result, indent=2)


def export_session_comparison(baseline_path, current_path, output, checksum=False,
                              expected_baseline_sha256=None,
                              expected_current_sha256=None,
                              require_checksums=False):
    """Publish strict session deltas bound to both reviewed export files."""
    validate_session_output(output, checksum)
    report = json.loads(compare_sessions(
        baseline_path, current_path, require_checksums))
    for expected, key, label in (
            (expected_baseline_sha256, 'baseline_sha256', 'Baseline'),
            (expected_current_sha256, 'current_sha256', 'Current')):
        if expected is None:
            continue
        if not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError(
                f'Expected {label.lower()} SHA-256 must be 64 lowercase hex characters')
        if report[key] != expected:
            raise ValueError(f'{label} watch-session export changed since review')
    return logs._export_report(
        report, output, checksum, 'watch-session-comparison',
        'watch session comparison')


def reports(path, kind, from_start, interval, polls, limits=None):
    if not 1 <= interval <= 3600 or (polls is not None and polls < 1):
        raise ValueError('Use an interval of 1–3600 seconds and a positive poll count')
    source = Watch(path, kind, from_start)
    while True:
        report = source.poll(limits)
        yield report
        if polls is not None:
            polls -= 1
            if not polls:
                if report['event'] == 'missing':
                    raise ValueError('Log file unavailable at final poll')
                return
        time.sleep(interval)
