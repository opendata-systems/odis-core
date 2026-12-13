"""Foreground, in-memory polling of one local append-only log."""
from datetime import datetime, timezone
import os
import stat
import time

from modules import logs


BATCH_BYTES = 4 * 1024 * 1024
ANCHOR_BYTES = 64
MAX_MISSING_POLLS = 3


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
