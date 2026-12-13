from contextlib import redirect_stderr, redirect_stdout
import gzip
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import odis
from modules import logs, watch


class LogWatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'private.log'
        self.home = self.path.parent / 'unused'
        self.path.touch()

    def append(self, data):
        with self.path.open('ab') as stream:
            stream.write(data)

    def cli(self, *flags, code=0, finite=True):
        output = io.StringIO()
        args = ['--home', str(self.home), 'log-watch', str(self.path)]
        if finite:
            args.extend(('--polls', '1'))
        args.extend(map(str, flags))
        with redirect_stdout(output), redirect_stderr(output), patch('odis.generate') as model:
            actual = odis.main(args)
        self.assertEqual(actual, code, output.getvalue())
        model.assert_not_called()
        self.assertFalse(self.home.exists())
        self.assertNotIn('private', output.getvalue())
        return output.getvalue()

    def test_default_skips_existing_and_finishes_new_lines_once(self):
        self.append(b'ERROR old\nFAT')
        source = watch.Watch(self.path)
        first = source.poll()
        self.assertEqual(first['event'], 'started')
        self.assertEqual(first['lines'], 0)
        self.append(b'AL old\nER')
        self.assertEqual(source.poll()['lines'], 0)
        self.append(b'ROR new\r\n\nINFO next\n')
        report = source.poll()
        self.assertEqual(report['lines'], 3)
        self.assertEqual(report['levels']['error'], 1)
        self.assertEqual(report['levels']['info'], 1)
        self.assertEqual(source.poll()['lines'], 0)

    def test_rotation_and_truncate_regrow_discard_partial(self):
        source = watch.Watch(self.path)
        source.poll()
        self.append(b'FAT')
        source.poll()
        self.path.rename(self.path.with_suffix('.old'))
        self.path.write_bytes(b'AL\nINFO\nERR')
        report = source.poll()
        self.assertEqual(report['event'], 'replaced')
        self.assertEqual(report['levels']['unknown'], 1)
        self.path.write_bytes(b'OR\nWARNING longer\n')
        report = source.poll()
        self.assertEqual(report['event'], 'reset')
        self.assertEqual(report['levels']['error'], 0)
        self.assertEqual(report['levels']['warning'], 1)
        self.path.write_bytes(b'')
        self.assertEqual(source.poll()['event'], 'reset')

    def test_delayed_replacement_and_same_file_resume(self):
        source = watch.Watch(self.path)
        source.poll()
        self.append(b'ER')
        source.poll()
        old = self.path.with_suffix('.old')
        self.path.rename(old)
        for _ in range(3):
            gap = source.poll({'error': 0})
            self.assertEqual(gap['event'], 'missing')
            self.assertIsNone(gap['backlog_bytes'])
            self.assertEqual(gap['exceeded'], [])
        old.rename(self.path)
        self.append(b'ROR\nFAT')
        report = source.poll()
        self.assertEqual(report['event'], 'resumed')
        self.assertEqual(report['levels']['error'], 1)
        self.path.rename(old)
        self.assertEqual(source.poll()['event'], 'missing')
        self.path.write_bytes(b'AL\nERROR\n')
        report = source.poll({'error': 0})
        self.assertEqual(report['event'], 'replaced')
        self.assertEqual(report['levels']['critical'], 0)
        self.assertEqual(report['exceeded'], ['error'])

    def test_rotation_grace_is_bounded_and_incomplete_run_fails(self):
        source = watch.Watch(self.path)
        source.poll()
        self.path.unlink()
        for _ in range(3):
            self.assertEqual(source.poll()['event'], 'missing')
        with self.assertRaises(logs.MissingLog):
            source.poll()
        self.path.touch()
        with patch('modules.watch.time.sleep', side_effect=lambda _: self.path.unlink()):
            output = self.cli('--polls', '2', code=1)
        self.assertIn('unavailable at final poll', output)

    def test_session_summary_aggregates_without_source_details(self):
        self.append(b'ERROR private\nWARNING private\n')
        output = self.path.parent / 'session.json'
        with patch('modules.watch.time.sleep',
                   side_effect=lambda _: self.append(b'ERROR private\n')):
            stream = self.cli('--from-start', '--polls', '2', '--max', 'error=0',
                              '--summary-output', output, code=2)
        rows = stream.splitlines()
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1], 'Exported log watch session')
        report = json.loads(output.read_text('utf8'))
        started = report.pop('started_utc')
        ended = report.pop('ended_utc')
        duration = report.pop('duration_ms')
        self.assertRegex(started, r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')
        self.assertGreaterEqual(ended, started)
        self.assertGreaterEqual(duration, 0)
        self.assertEqual(report, {
            'format': watch.SESSION_FORMAT,
            'kind': 'severity', 'from_start': True, 'ended': 'polls',
            'polls': 2, 'lines': 3, 'alert_polls': 2,
            'limits': {'error': 0},
            'events': {'started': 1, 'update': 1, 'reset': 0, 'replaced': 0,
                       'resumed': 0, 'missing': 0},
            'levels': {'critical': 0, 'error': 2, 'warning': 1,
                       'info': 0, 'debug': 0, 'unknown': 0},
        })
        serialized = output.read_text('utf8')
        self.assertNotIn('private', serialized)
        self.assertNotIn(str(self.path), serialized)
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)

    def test_session_export_on_alert_is_verifiable_and_never_overwrites(self):
        self.append(b'{"status":503,"private":"secret"}\n')
        output = self.path.parent / 'session.json'
        stream = self.cli('--kind', 'access', '--from-start', '--polls', '4',
                          '--max', '5xx=0', '--stop-on-alert',
                          '--summary-output', output, '--checksum', code=2)
        self.assertIn('Exported log watch session with SHA-256', stream)
        self.assertEqual(json.loads(output.read_text('utf8'))['ended'], 'alert')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main(['--home', str(self.home), 'verify-export',
                                        str(output)]), 0)
        before = output.read_bytes()
        self.cli('--kind', 'access', '--from-start', '--max', '5xx=0',
                 '--stop-on-alert', '--summary-output', output, code=1)
        self.assertEqual(output.read_bytes(), before)

    def test_session_export_options_fail_before_reading(self):
        output = self.path.parent / 'session.json'
        with patch('modules.logs.open_log') as opened:
            self.cli('--summary-output', output, code=1, finite=False)
            self.cli('--checksum', code=1)
            self.cli('--summary-output', output.with_suffix('.txt'), code=1)
            output.write_text('existing', encoding='utf8')
            self.cli('--summary-output', output, code=1)
            output.unlink()
            Path(str(output) + '.sha256').write_text('existing', encoding='ascii')
            self.cli('--summary-output', output, '--checksum', code=1)
        opened.assert_not_called()

    def test_session_time_bounds_are_frozen_at_completion(self):
        with patch('modules.watch._utc', side_effect=[
                '2026-12-13T10:00:00Z', '2026-12-13T09:59:00Z']) as clock, \
                patch('modules.watch.time.monotonic_ns', side_effect=[
                    1_000_000_000, 61_234_567_890]) as monotonic:
            session = watch.Session('severity', False, {})
            session.add({'event': 'started', 'lines': 0,
                         'levels': dict.fromkeys(logs.KINDS['severity'][1], 0),
                         'backlog_bytes': 0})
            session.finish('stopped')
            first = session.report()
            session.finish('stopped')
            second = session.report()
        self.assertEqual(first, second)
        self.assertEqual(first['started_utc'], '2026-12-13T10:00:00Z')
        self.assertEqual(first['ended_utc'], '2026-12-13T09:59:00Z')
        self.assertEqual(first['duration_ms'], 60_234)
        self.assertEqual(clock.call_count, 2)
        self.assertEqual(monotonic.call_count, 2)

    def test_session_comparison_accepts_only_strict_content_free_exports(self):
        baseline_path = self.path.parent / 'baseline.json'
        current_path = self.path.parent / 'current.json'
        baseline = watch.Session('severity', False, {'error': 0})
        baseline.add({'event': 'started', 'lines': 1,
                      'levels': {'critical': 0, 'error': 1, 'warning': 0,
                                 'info': 0, 'debug': 0, 'unknown': 0}})
        watch.export_session(baseline, 'polls', baseline_path, checksum=True)
        current = watch.Session('severity', True, {'error': 0})
        current.add({'event': 'started', 'lines': 2,
                     'levels': {'critical': 0, 'error': 2, 'warning': 0,
                                'info': 0, 'debug': 0, 'unknown': 0}})
        current.add({'event': 'update', 'lines': 1,
                     'levels': {'critical': 0, 'error': 0, 'warning': 1,
                                'info': 0, 'debug': 0, 'unknown': 0},
                     'exceeded': []})
        watch.export_session(current, 'alert', current_path, checksum=True)
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output), patch('odis.generate') as model:
            code = odis.main(['--home', str(self.home), 'watch-session-compare',
                              str(baseline_path), str(current_path)])
        self.assertEqual(code, 0, output.getvalue())
        report = json.loads(output.getvalue())
        self.assertEqual(report['format'], watch.COMPARISON_FORMAT)
        self.assertFalse(report['input_checksums_verified'])
        self.assertEqual(report['kind'], 'severity')
        self.assertTrue(report['from_start_changed'])
        self.assertEqual(report['polls_delta'], 1)
        self.assertEqual(report['lines_delta'], 2)
        self.assertEqual(report['event_deltas']['update'], 1)
        self.assertEqual(report['levels_deltas']['error'], 1)
        self.assertIn('duration_ms_delta', report)
        self.assertRegex(report['baseline_sha256'], r'^[0-9a-f]{64}$')
        self.assertRegex(report['current_sha256'], r'^[0-9a-f]{64}$')
        model.assert_not_called()
        self.assertFalse(self.home.exists())
        verified = json.loads(watch.compare_sessions(
            baseline_path, current_path, require_checksums=True))
        self.assertTrue(verified['input_checksums_verified'])
        self.assertEqual({**verified, 'input_checksums_verified': False}, report)
        current_sidecar = Path(str(current_path) + '.sha256')
        current_sidecar.write_text('0' * 64 + '\n', encoding='ascii')
        with self.assertRaisesRegex(ValueError, 'checksum does not match'):
            watch.compare_sessions(
                baseline_path, current_path, require_checksums=True)
        current_sidecar.write_text(report['current_sha256'] + '\n', encoding='ascii')

        target = self.path.parent / 'comparison.json'
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = odis.main([
                '--home', str(self.home), 'watch-session-compare-export',
                str(baseline_path), str(current_path), '--output', str(target),
                '--checksum', '--expect-baseline-sha256', report['baseline_sha256'],
                '--expect-current-sha256', report['current_sha256']])
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(output.getvalue(),
                         'Exported watch session comparison with SHA-256\n')
        self.assertEqual(json.loads(target.read_text('utf8')), report)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(odis.main([
                '--home', str(self.home), 'verify-export', str(target)]), 0)
        with self.assertRaisesRegex(ValueError, 'Current watch-session export changed'):
            changed = json.loads(current_path.read_text('utf8'))
            changed['ended'] = 'stopped'
            current_path.write_text(json.dumps(changed), encoding='utf8')
            watch.export_session_comparison(
                baseline_path, current_path, self.path.parent / 'changed.json',
                expected_current_sha256=report['current_sha256'])

        invalid = self.path.parent / 'invalid.json'
        payload = json.loads(baseline_path.read_text('utf8'))
        payload.pop('started_utc')
        payload.pop('ended_utc')
        payload.pop('duration_ms')
        payload['private'] = 'secret'
        invalid.write_text(json.dumps(payload), encoding='utf8')
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = odis.main(['--home', str(self.home), 'watch-session-compare',
                              str(invalid), str(current_path)])
        self.assertEqual(code, 1)
        self.assertEqual(output.getvalue(), 'Invalid watch session report\n')

        legacy = self.path.parent / 'legacy.json'
        payload.pop('private')
        payload.pop('format')
        legacy.write_text(json.dumps(payload), encoding='utf8')
        legacy_report = json.loads(watch.compare_sessions(legacy, baseline_path))
        self.assertEqual(legacy_report['format'], watch.COMPARISON_FORMAT)
        invalid_format = self.path.parent / 'invalid-format.json'
        payload['format'] = 'future-or-untrusted'
        invalid_format.write_text(json.dumps(payload), encoding='utf8')
        with self.assertRaisesRegex(ValueError, '^Invalid watch session report$'):
            watch.compare_sessions(invalid_format, baseline_path)

        def check(*options, code):
            output = io.StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                actual = odis.main([
                    '--home', str(self.home), 'watch-session-compare-check',
                    str(baseline_path), str(current_path), *options])
            self.assertEqual(actual, code, output.getvalue())
            return output.getvalue()

        attention = check('--max-lines-increase', '1',
                          '--max-counter-increase', 'error=0', code=2)
        self.assertEqual(json.loads(attention)['lines_delta'], 2)
        passed = check('--max-lines-increase', '2',
                       '--max-counter-increase', 'error=1', code=0)
        self.assertEqual(json.loads(passed)['levels_deltas']['error'], 1)
        self.assertEqual(check(code=1),
                         'Choose at least one watch-session increase limit\n')
        self.assertEqual(check('--max-counter-increase', '5xx=0', code=1),
                         'Counter limits do not match the watch-session kind\n')

    def test_permission_error_is_not_a_rotation_gap(self):
        source = watch.Watch(self.path)
        source.poll()
        with patch('modules.logs.os.open', side_effect=PermissionError('private')):
            with self.assertRaisesRegex(ValueError, '^Cannot read log file$'):
                source.poll()

    def test_bounded_backlog_and_line_length(self):
        self.append(b'ERROR\nINFO\n')
        source = watch.Watch(self.path, from_start=True)
        with patch.object(watch, 'BATCH_BYTES', 4):
            reports = [source.poll() for _ in range(3)]
        self.assertEqual([r['backlog_bytes'] for r in reports], [7, 3, 0])
        self.assertEqual([r['lines'] for r in reports], [0, 1, 1])
        self.append(b'x' * (logs.MAX_LINE_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'line exceeds'):
            source.poll()

    def test_all_kinds_match_offline_counts(self):
        self.append(b'{"PRIORITY":3,"MESSAGE":"private"}\n{"status":503}\n'
                    b'Failed password for private\n[UFW BLOCK] private\n')
        for kind, summary in [('severity', logs.summarize), ('access', logs.access_summary),
                              ('auth', logs.auth_summary), ('firewall', logs.firewall_summary)]:
            with self.subTest(kind=kind):
                report = json.loads(self.cli('--kind', kind, '--from-start'))
                field = logs.KINDS[kind][0]
                self.assertEqual(report[field], json.loads(summary(self.path))[field])
                self.assertEqual(report['lines'], 4)

    def test_foreground_polling_and_interrupt(self):
        with patch('modules.watch.time.sleep', side_effect=lambda _: self.append(b'ERROR\n')) as wait:
            rows = self.cli('--polls', '2', '--interval', '3').splitlines()
        wait.assert_called_once_with(3)
        self.assertEqual([json.loads(x)['levels']['error'] for x in rows], [0, 1])
        with patch('modules.watch.time.sleep', side_effect=KeyboardInterrupt):
            self.cli('--polls', '2', code=130)

    def test_thresholds_are_opt_in_and_strictly_greater(self):
        self.append(b'FATAL private\nERROR private\nERROR private\n')
        self.assertNotIn('exceeded', json.loads(self.cli('--from-start')))
        equal = self.cli('--from-start', '--max', 'critical=1', '--max', 'error=2')
        self.assertEqual(json.loads(equal)['exceeded'], [])
        with patch('modules.watch.time.sleep') as wait:
            result = self.cli('--polls', '3', '--from-start', '--max', 'error=1',
                              '--max', 'critical=0', '--stop-on-alert', code=2)
        wait.assert_not_called()
        self.assertEqual(json.loads(result)['exceeded'], ['error', 'critical'])

    def test_finish_remembers_alert_but_counters_reset_every_poll(self):
        self.append(b'{"status":503}\n')
        with patch('modules.watch.time.sleep') as wait:
            result = self.cli('--kind', 'access', '--from-start', '--max', '5xx=0',
                              '--polls', '2', code=2)
        self.assertEqual([json.loads(x)['exceeded'] for x in result.splitlines()],
                         [['5xx'], []])
        wait.assert_called_once()

    def test_limits_match_the_selected_kind(self):
        self.append(b'Failed password for private\n[UFW BLOCK] private\n')
        for kind, key in [('auth', 'failed'), ('firewall', 'block')]:
            result = self.cli('--kind', kind, '--from-start', '--max', key + '=0', code=2)
            self.assertEqual(json.loads(result)['exceeded'], [key])

    def test_invalid_limits_fail_before_open_and_omit_input(self):
        with patch('modules.logs.open_log') as opened:
            for spec in ('5xx=0', 'private=0', 'error=-1', 'error=', 'error=0.5',
                         'error=+1', 'error=１２', 'error=12345678901', 'error'):
                self.cli('--max', spec, code=1)
            self.cli('--max', 'error=1', '--max', 'error=0', code=1)
            self.cli('--stop-on-alert', code=1)
        opened.assert_not_called()

    def test_reject_invalid_sources_and_options(self):
        for option, value in [('--interval', '0'), ('--interval', '3601'), ('--polls', '0')]:
            self.cli(option, value, code=1)
        self.path.write_bytes(gzip.compress(b'private\n'))
        self.assertIn('uncompressed', self.cli(code=1))
        self.path.unlink()
        self.assertIn('Cannot read', self.cli(code=1))
        if hasattr(os, 'O_NOFOLLOW'):
            self.path.symlink_to(Path(__file__).resolve())
            self.assertIn('Cannot read', self.cli(code=1))
            self.path.unlink()
        if hasattr(os, 'mkfifo') and hasattr(os, 'O_NONBLOCK'):
            os.mkfifo(self.path)
            self.assertIn('regular file', self.cli(code=1))
