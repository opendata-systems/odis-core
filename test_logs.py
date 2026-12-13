from contextlib import redirect_stderr, redirect_stdout
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import odis


class LogSummary(unittest.TestCase):
    def cli(self, home, *args, code=0):
        stream = io.StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            self.assertEqual(odis.main(['--home', str(home), *map(str, args)]), code)
        return stream.getvalue()

    def test_summary_is_bounded_content_free_and_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused-notebook'
            path = folder / 'sensitive-server.log'
            content = (b'2026-01-01 INFO service started\n'
                       b'2026-01-01 warning disk high\n'
                       b'2026-01-01 ERROR login failed for private-user\n'
                       b'FATAL database unavailable\n'
                       b'debug retry scheduled\n'
                       b'TRACE socket closed\n'
                       b'no recognized level\n\n')
            path.write_bytes(content)
            result = json.loads(self.cli(home, 'log-summary', path))
            self.assertEqual(result, {
                'bytes': len(content),
                'lines': 8,
                'nonempty_lines': 7,
                'levels': {
                    'critical': 1, 'error': 1, 'warning': 1,
                    'info': 1, 'debug': 2, 'unknown': 1,
                },
                'sha256': hashlib.sha256(content).hexdigest(),
            })
            serialized = json.dumps(result)
            self.assertNotIn('private-user', serialized)
            self.assertNotIn(str(path), serialized)
            self.assertFalse(home.exists())

    def test_binary_unknown_and_first_level_per_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'binary.log'
            path.write_bytes(b'INFO before ERROR\n\x00\xff payload\nerror_code is not a level')
            result = json.loads(self.cli(folder / 'unused', 'log-summary', path))
            self.assertEqual(result['lines'], 3)
            self.assertEqual(result['levels']['info'], 1)
            self.assertEqual(result['levels']['error'], 0)
            self.assertEqual(result['levels']['unknown'], 2)

    def test_chunked_reader_handles_boundaries_with_fixed_line_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'chunked.log'
            prefix = b'x' * (64 * 1024 - 3)
            content = prefix + b' ERROR split across chunk boundary\nINFO next\n'
            path.write_bytes(content)
            result = json.loads(self.cli(folder / 'unused', 'log-summary', path))
            self.assertEqual(result['bytes'], len(content))
            self.assertEqual(result['lines'], 2)
            self.assertEqual(result['levels']['error'], 1)
            self.assertEqual(result['levels']['info'], 1)
            self.assertEqual(result['sha256'], hashlib.sha256(content).hexdigest())
            oversized = folder / 'oversized-line.log'
            oversized.write_bytes(b'x' * (1024 * 1024 + 1))
            output = self.cli(folder / 'unused', 'log-summary', oversized, code=1)
            self.assertIn('line exceeds', output)
            self.assertNotIn(str(oversized), output)

    def test_gzip_logs_are_bounded_and_keep_source_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'rotated-private.log.gz'
            content = (
                b'INFO startup for private-user\n'
                b'ERROR rejected private-token\n'
                b'host - - [date] "GET /private HTTP/1.1" 503 0\n'
                + b'x' * 1024 + b'\n')
            compressed = gzip.compress(content, mtime=0)
            path.write_bytes(compressed)
            output = self.cli(folder / 'unused', 'log-summary', path)
            result = json.loads(output)
            self.assertEqual(result['bytes'], len(compressed))
            self.assertEqual(result['decoded_bytes'], len(content))
            self.assertTrue(result['compressed'])
            self.assertEqual(result['sha256'], hashlib.sha256(compressed).hexdigest())
            self.assertEqual(result['levels']['info'], 1)
            self.assertEqual(result['levels']['error'], 1)
            self.assertNotIn('private-user', output)
            access = json.loads(self.cli(
                folder / 'unused', 'access-log-summary', path))
            self.assertEqual(access['statuses']['5xx'], 1)
            self.assertEqual(access['statuses']['unknown'], 3)
            limited = self.cli(
                folder / 'unused', 'log-summary', path,
                '--max-bytes', len(compressed), code=1)
            self.assertEqual(
                limited, 'Decompressed log exceeds the configured byte limit\n')
            malformed = folder / 'malformed.log'
            malformed.write_bytes(b'\x1f\x8bnot-a-valid-gzip')
            output = self.cli(
                folder / 'unused', 'log-summary', malformed, code=1)
            self.assertEqual(output, 'Cannot decompress log file\n')
            self.assertNotIn(str(malformed), output)

    def test_json_lines_prefer_explicit_string_severity(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'structured.jsonl'
            content = (
                b'{"level":"info","message":"ERROR text is not the level"}\n'
                b'{"severity":"ERR","message":"private-user"}\n'
                b'{"log":{"level":"warning"},"message":"FATAL quoted text"}\n'
                b'{"log.level":"trace","message":"private-token"}\n'
                b'{"level":7,"message":"ERROR lexical fallback"}\n'
                b'{broken JSON ERROR fallback}\n')
            path.write_bytes(content)
            output = self.cli(folder / 'unused', 'log-summary', path)
            result = json.loads(output)
            self.assertEqual(result['levels'], {
                'critical': 0, 'error': 3, 'warning': 1,
                'info': 1, 'debug': 1, 'unknown': 0,
            })
            self.assertNotIn('private-user', output)
            self.assertNotIn('private-token', output)
            self.assertNotIn(str(path), output)

    def test_journald_json_priority_precedes_message_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'journal-private.jsonl'
            content = (
                b'{"PRIORITY":"2","MESSAGE":"INFO private-user"}\n'
                b'{"PRIORITY":3,"MESSAGE":"ordinary private-token"}\n'
                b'{"PRIORITY":"4","MESSAGE":"FATAL text"}\n'
                b'{"PRIORITY":"6","MESSAGE":"ERROR text"}\n'
                b'{"PRIORITY":7,"MESSAGE":"WARNING text"}\n'
                b'{"PRIORITY":"8","MESSAGE":"ERROR fallback"}\n'
                b'{"PRIORITY":8,"MESSAGE":"ERROR fallback"}\n'
                b'{"PRIORITY":-1,"MESSAGE":"INFO fallback"}\n'
                b'{"PRIORITY":true,"MESSAGE":"INFO fallback"}\n')
            path.write_bytes(content)
            output = self.cli(folder / 'unused', 'log-summary', path)
            result = json.loads(output)
            self.assertEqual(result['levels'], {
                'critical': 1, 'error': 3, 'warning': 1,
                'info': 3, 'debug': 1, 'unknown': 0,
            })
            self.assertNotIn('private-user', output)
            self.assertNotIn('private-token', output)
            self.assertNotIn(str(path), output)

    def test_malformed_records_do_not_interrupt_summaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'private.log'
            path.write_bytes(b'{"nested":' + b'[' * 3000 + b'\n'
                             b'{"MESSAGE":"\\ud800 private"}\nINFO next\n')
            for command in ('log-summary', 'auth-log-summary', 'access-log-summary',
                            'firewall-log-summary'):
                output = self.cli(Path(tmp) / 'unused', command, path)
                self.assertEqual(json.loads(output)['lines'], 3)
                self.assertNotIn('private', output)
            path.write_bytes(b'\x1f\x8b\x08' + bytes(7) + b'\x07' + bytes(8))
            self.assertEqual(self.cli(Path(tmp) / 'unused', 'log-summary', path, code=1),
                             'Cannot decompress log file\n')

    def test_auth_summary_counts_outcomes_without_identity_or_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'private-auth.log'
            content = (
                b'host sshd[1]: Accepted publickey for private-user from 192.0.2.1\n'
                b'host sshd[2]: Failed password for private-user from 192.0.2.2\n'
                b'host sshd[3]: Failed password for invalid user hidden from 192.0.2.3\n'
                b'{"PRIORITY":"3","MESSAGE":"authentication failure; user=secret"}\n'
                b'{"MESSAGE":"Accepted keyboard-interactive/pam for json-user"}\n'
                b'ordinary private authentication note\n')
            path.write_bytes(content)
            output = self.cli(folder / 'unused', 'auth-log-summary', path)
            result = json.loads(output)
            self.assertEqual(result, {
                'bytes': len(content), 'lines': 6, 'nonempty_lines': 6,
                'sha256': hashlib.sha256(content).hexdigest(),
                'authentication': {
                    'accepted': 2, 'failed': 2,
                    'invalid_user': 1, 'unknown': 1,
                },
            })
            self.assertNotIn('private-user', output)
            self.assertNotIn('json-user', output)
            self.assertNotIn('192.0.2.', output)
            self.assertNotIn(str(path), output)
            limited = self.cli(
                folder / 'unused', 'auth-log-summary', path,
                '--max-bytes', 4, code=1)
            self.assertIn('exceeds', limited)
            self.assertNotIn(str(path), limited)

    def test_firewall_summary_counts_ufw_actions_without_packet_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'private-firewall.log'
            content = (
                b'kernel: [UFW BLOCK] IN=eth0 SRC=192.0.2.1 DST=10.0.0.1 DPT=22\n'
                b'kernel: [UFW ALLOW] IN=eth0 SRC=192.0.2.2 DST=10.0.0.2 DPT=443\n'
                b'kernel: [UFW REJECT] IN=eth0 SRC=192.0.2.3 DST=10.0.0.3\n'
                b'{"PRIORITY":"6","MESSAGE":"[UFW AUDIT] IN=eth0 SRC=secret"}\n'
                b'{"MESSAGE":"[ufw block] IN=eth1 SRC=private-json"}\n'
                b'iptables custom-prefix SRC=private-unknown\n')
            path.write_bytes(content)
            output = self.cli(folder / 'unused', 'firewall-log-summary', path)
            result = json.loads(output)
            self.assertEqual(result, {
                'bytes': len(content), 'lines': 6, 'nonempty_lines': 6,
                'sha256': hashlib.sha256(content).hexdigest(),
                'firewall': {
                    'allow': 1, 'block': 2, 'reject': 1,
                    'audit': 1, 'unknown': 1,
                },
            })
            self.assertNotIn('192.0.2.', output)
            self.assertNotIn('private-json', output)
            self.assertNotIn('DPT', output)
            self.assertNotIn(str(path), output)
            limited = self.cli(
                folder / 'unused', 'firewall-log-summary', path,
                '--max-bytes', 4, code=1)
            self.assertIn('exceeds', limited)
            self.assertNotIn(str(path), limited)

    def test_firewall_summary_export_is_protected_and_digest_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            source = folder / 'private-firewall.log'
            source.write_bytes(
                b'kernel: [UFW BLOCK] SRC=192.0.2.1 DST=10.0.0.1 DPT=22\n'
                b'kernel: [UFW ALLOW] SRC=192.0.2.2 DST=10.0.0.2 DPT=443\n')
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            target = folder / 'firewall-summary.json'
            output = self.cli(
                home, 'firewall-log-summary-export', source,
                '--output', target, '--expect-sha256', digest, '--checksum')
            self.assertEqual(
                output, 'Exported firewall log summary with SHA-256\n')
            report = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(report['firewall']['block'], 1)
            self.assertEqual(report['firewall']['allow'], 1)
            serialized = target.read_text(encoding='utf-8')
            self.assertNotIn('192.0.2.', serialized)
            self.assertNotIn('DPT', serialized)
            self.assertNotIn(str(source), serialized)
            self.assertEqual(
                self.cli(home, 'verify-export', target),
                'Export checksum verified\n')
            if os.name == 'posix':
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                self.assertEqual(
                    Path(str(target) + '.sha256').stat().st_mode & 0o777,
                    0o600)
            before = target.read_bytes()
            self.cli(home, 'firewall-log-summary-export', source,
                     '--output', target, code=1)
            self.assertEqual(target.read_bytes(), before)
            source.write_bytes(b'kernel: [UFW REJECT] SRC=changed\n')
            changed = folder / 'changed.json'
            output = self.cli(
                home, 'firewall-log-summary-export', source,
                '--output', changed, '--expect-sha256', digest, code=1)
            self.assertEqual(output, 'Firewall log file changed since review\n')
            self.assertFalse(changed.exists())
            invalid = folder / 'invalid.json'
            output = self.cli(
                home, 'firewall-log-summary-export', source,
                '--output', invalid, '--expect-sha256', 'ABC', code=1)
            self.assertIn('lowercase hex', output)
            self.assertFalse(invalid.exists())
            self.assertFalse(home.exists())

    def test_firewall_log_check_requires_explicit_action_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            path = folder / 'private-firewall.log'
            path.write_bytes(
                b'kernel: [UFW BLOCK] SRC=192.0.2.1 DPT=22\n'
                b'kernel: [UFW ALLOW] SRC=192.0.2.2 DPT=443\n')
            output = self.cli(home, 'firewall-log-check', path, code=1)
            self.assertEqual(output, 'Choose at least one UFW action limit\n')
            output = self.cli(
                home, 'firewall-log-check', path, '--max-block', 0, code=2)
            self.assertNotIn('192.0.2.', output)
            self.assertNotIn('DPT', output)
            allowed = json.loads(self.cli(
                home, 'firewall-log-check', path,
                '--max-block', 1, '--max-allow', 1))
            self.assertEqual(allowed['firewall']['block'], 1)
            self.assertEqual(allowed['firewall']['allow'], 1)
            output = self.cli(
                home, 'firewall-log-check', path,
                '--max-reject', -1, code=1)
            self.assertEqual(output, 'UFW action limits must be non-negative\n')
            self.assertNotIn(str(path), output)
            self.assertFalse(home.exists())

    def test_firewall_log_compare_returns_only_action_deltas_and_digests(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'private-baseline-firewall.log'
            current = folder / 'private-current-firewall.log'
            baseline_content = (
                b'kernel: [UFW BLOCK] SRC=192.0.2.1 DPT=22\n'
                b'kernel: [UFW ALLOW] SRC=192.0.2.2 DPT=443\n')
            current_content = (
                b'kernel: [UFW BLOCK] SRC=192.0.2.3 DPT=22\n'
                b'kernel: [UFW BLOCK] SRC=192.0.2.4 DPT=23\n'
                b'kernel: [UFW REJECT] SRC=192.0.2.5 DPT=25\n')
            baseline.write_bytes(baseline_content)
            current.write_bytes(current_content)
            output = self.cli(
                home, 'firewall-log-compare', baseline, current)
            report = json.loads(output)
            self.assertEqual(report, {
                'baseline_sha256': hashlib.sha256(baseline_content).hexdigest(),
                'current_sha256': hashlib.sha256(current_content).hexdigest(),
                'changed': True,
                'bytes_delta': len(current_content) - len(baseline_content),
                'lines_delta': 1,
                'nonempty_lines_delta': 1,
                'firewall_deltas': {
                    'allow': -1, 'block': 1, 'reject': 1,
                    'audit': 0, 'unknown': 0,
                },
            })
            self.assertNotIn('192.0.2.', output)
            self.assertNotIn('DPT', output)
            self.assertNotIn(str(baseline), output)
            same = json.loads(self.cli(
                home, 'firewall-log-compare', current, current))
            self.assertFalse(same['changed'])
            self.assertTrue(all(
                value == 0 for value in same['firewall_deltas'].values()))
            self.assertFalse(home.exists())

    def test_firewall_log_comparison_export_is_protected_and_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'baseline.log'
            current = folder / 'current.log'
            baseline.write_bytes(b'kernel: [UFW ALLOW] SRC=private-one\n')
            current.write_bytes(b'kernel: [UFW BLOCK] SRC=private-two\n')
            baseline_digest = hashlib.sha256(baseline.read_bytes()).hexdigest()
            current_digest = hashlib.sha256(current.read_bytes()).hexdigest()
            target = folder / 'firewall-comparison.json'
            output = self.cli(
                home, 'firewall-log-compare-export', baseline, current,
                '--output', target, '--checksum',
                '--expect-baseline-sha256', baseline_digest,
                '--expect-current-sha256', current_digest)
            self.assertEqual(
                output, 'Exported firewall log comparison with SHA-256\n')
            report = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(report['firewall_deltas']['allow'], -1)
            self.assertEqual(report['firewall_deltas']['block'], 1)
            serialized = target.read_text(encoding='utf-8')
            self.assertNotIn('private-', serialized)
            self.assertNotIn(str(baseline), serialized)
            self.assertEqual(
                self.cli(home, 'verify-export', target),
                'Export checksum verified\n')
            if os.name == 'posix':
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            current.write_bytes(b'kernel: [UFW REJECT] SRC=changed\n')
            changed = folder / 'changed.json'
            output = self.cli(
                home, 'firewall-log-compare-export', baseline, current,
                '--output', changed,
                '--expect-baseline-sha256', baseline_digest,
                '--expect-current-sha256', current_digest, code=1)
            self.assertEqual(
                output, 'Current firewall log changed since review\n')
            self.assertFalse(changed.exists())
            self.assertFalse(home.exists())

    def test_firewall_compare_check_requires_explicit_increase_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'baseline.log'
            current = folder / 'current.log'
            baseline.write_bytes(
                b'kernel: [UFW BLOCK] SRC=192.0.2.1\n'
                b'kernel: [UFW ALLOW] SRC=192.0.2.2\n')
            current.write_bytes(
                b'kernel: [UFW BLOCK] SRC=192.0.2.3\n'
                b'kernel: [UFW ALLOW] SRC=192.0.2.4\n')
            output = self.cli(
                home, 'firewall-log-compare-check', baseline, current, code=1)
            self.assertEqual(
                output, 'Choose at least one UFW action increase limit\n')
            result = json.loads(self.cli(
                home, 'firewall-log-compare-check', baseline, current,
                '--max-block-increase', 0))
            self.assertEqual(result['firewall_deltas']['block'], 0)
            current.write_bytes(
                b'kernel: [UFW BLOCK] SRC=192.0.2.5\n'
                b'kernel: [UFW BLOCK] SRC=private-source\n')
            output = self.cli(
                home, 'firewall-log-compare-check', baseline, current,
                '--max-block-increase', 0, code=2)
            self.assertNotIn('192.0.2.', output)
            self.assertNotIn('private-source', output)
            allowed = json.loads(self.cli(
                home, 'firewall-log-compare-check', baseline, current,
                '--max-block-increase', 1))
            self.assertEqual(allowed['firewall_deltas']['block'], 1)
            output = self.cli(
                home, 'firewall-log-compare-check', baseline, current,
                '--max-reject-increase', -1, code=1)
            self.assertEqual(
                output, 'UFW action increase limits must be non-negative\n')
            self.assertFalse(home.exists())

    def test_auth_summary_export_is_protected_and_digest_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            source = folder / 'private-auth.log'
            source.write_bytes(
                b'host sshd: Accepted publickey for private-user from 192.0.2.1\n'
                b'host sshd: Failed password for invalid user secret from 192.0.2.2\n')
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            target = folder / 'auth-summary.json'
            output = self.cli(
                home, 'auth-log-summary-export', source,
                '--output', target, '--expect-sha256', digest, '--checksum')
            self.assertEqual(
                output,
                'Exported authentication log summary with SHA-256\n')
            report = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(report['authentication']['accepted'], 1)
            self.assertEqual(report['authentication']['invalid_user'], 1)
            serialized = target.read_text(encoding='utf-8')
            self.assertNotIn('private-user', serialized)
            self.assertNotIn('192.0.2.', serialized)
            self.assertNotIn(str(source), serialized)
            self.assertEqual(
                self.cli(home, 'verify-export', target),
                'Export checksum verified\n')
            if os.name == 'posix':
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                self.assertEqual(
                    Path(str(target) + '.sha256').stat().st_mode & 0o777,
                    0o600)
            before = target.read_bytes()
            self.cli(home, 'auth-log-summary-export', source,
                     '--output', target, code=1)
            self.assertEqual(target.read_bytes(), before)
            source.write_bytes(b'host sshd: Failed password for changed\n')
            changed = folder / 'changed.json'
            output = self.cli(
                home, 'auth-log-summary-export', source,
                '--output', changed, '--expect-sha256', digest, code=1)
            self.assertEqual(
                output, 'Authentication log file changed since review\n')
            self.assertFalse(changed.exists())
            invalid = folder / 'invalid.json'
            output = self.cli(
                home, 'auth-log-summary-export', source,
                '--output', invalid, '--expect-sha256', 'ABC', code=1)
            self.assertIn('lowercase hex', output)
            self.assertFalse(invalid.exists())
            self.assertFalse(home.exists())

    def test_auth_log_check_uses_explicit_outcome_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            path = folder / 'private-auth.log'
            path.write_bytes(
                b'host sshd: Accepted publickey for private-user from 192.0.2.1\n')
            result = json.loads(self.cli(home, 'auth-log-check', path))
            self.assertEqual(result['authentication']['accepted'], 1)
            output = self.cli(
                home, 'auth-log-check', path, '--max-accepted', 0, code=2)
            self.assertNotIn('private-user', output)
            self.assertNotIn('192.0.2.1', output)
            path.write_bytes(
                b'host sshd: Failed password for private-user from 192.0.2.2\n')
            self.cli(home, 'auth-log-check', path, code=2)
            allowed = json.loads(self.cli(
                home, 'auth-log-check', path, '--max-failed', 1))
            self.assertEqual(allowed['authentication']['failed'], 1)
            path.write_bytes(
                b'host sshd: Failed password for invalid user hidden from 192.0.2.3\n')
            self.cli(home, 'auth-log-check', path, code=2)
            allowed = json.loads(self.cli(
                home, 'auth-log-check', path, '--max-invalid-user', 1))
            self.assertEqual(allowed['authentication']['invalid_user'], 1)
            output = self.cli(
                home, 'auth-log-check', path, '--max-failed', -1, code=1)
            self.assertEqual(
                output,
                'Authentication outcome limits must be non-negative\n')
            self.assertNotIn(str(path), output)
            self.assertFalse(home.exists())

    def test_auth_log_compare_returns_only_outcome_deltas_and_digests(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'private-baseline-auth.log'
            current = folder / 'private-current-auth.log'
            baseline_content = (
                b'host sshd: Accepted publickey for baseline-user from 192.0.2.1\n'
                b'host sshd: Failed password for known-user from 192.0.2.2\n')
            current_content = (
                b'host sshd: Accepted publickey for current-user from 192.0.2.3\n'
                b'host sshd: Failed password for known-user from 192.0.2.4\n'
                b'host sshd: Failed password for invalid user hidden from 192.0.2.5\n')
            baseline.write_bytes(baseline_content)
            current.write_bytes(current_content)
            output = self.cli(home, 'auth-log-compare', baseline, current)
            report = json.loads(output)
            self.assertEqual(report, {
                'baseline_sha256': hashlib.sha256(baseline_content).hexdigest(),
                'current_sha256': hashlib.sha256(current_content).hexdigest(),
                'changed': True,
                'bytes_delta': len(current_content) - len(baseline_content),
                'lines_delta': 1,
                'nonempty_lines_delta': 1,
                'authentication_deltas': {
                    'accepted': 0, 'failed': 0,
                    'invalid_user': 1, 'unknown': 0,
                },
            })
            self.assertNotIn('baseline-user', output)
            self.assertNotIn('current-user', output)
            self.assertNotIn('192.0.2.', output)
            self.assertNotIn(str(baseline), output)
            same = json.loads(self.cli(
                home, 'auth-log-compare', current, current))
            self.assertFalse(same['changed'])
            self.assertTrue(all(
                value == 0
                for value in same['authentication_deltas'].values()))
            self.assertFalse(home.exists())

    def test_auth_log_comparison_export_is_protected_and_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'baseline.log'
            current = folder / 'current.log'
            baseline.write_bytes(
                b'host sshd: Accepted publickey for private-user\n')
            current.write_bytes(
                b'host sshd: Failed password for private-user\n')
            baseline_digest = hashlib.sha256(baseline.read_bytes()).hexdigest()
            current_digest = hashlib.sha256(current.read_bytes()).hexdigest()
            target = folder / 'auth-comparison.json'
            output = self.cli(
                home, 'auth-log-compare-export', baseline, current,
                '--output', target, '--checksum',
                '--expect-baseline-sha256', baseline_digest,
                '--expect-current-sha256', current_digest)
            self.assertEqual(
                output,
                'Exported authentication log comparison with SHA-256\n')
            report = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(report['authentication_deltas']['accepted'], -1)
            self.assertEqual(report['authentication_deltas']['failed'], 1)
            serialized = target.read_text(encoding='utf-8')
            self.assertNotIn('private-user', serialized)
            self.assertNotIn(str(baseline), serialized)
            self.assertEqual(
                self.cli(home, 'verify-export', target),
                'Export checksum verified\n')
            if os.name == 'posix':
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            current.write_bytes(b'host sshd: authentication failure; changed\n')
            changed = folder / 'changed.json'
            output = self.cli(
                home, 'auth-log-compare-export', baseline, current,
                '--output', changed,
                '--expect-baseline-sha256', baseline_digest,
                '--expect-current-sha256', current_digest, code=1)
            self.assertEqual(
                output,
                'Current authentication log changed since review\n')
            self.assertFalse(changed.exists())
            self.assertFalse(home.exists())

    def test_auth_log_compare_check_uses_explicit_increase_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'baseline.log'
            current = folder / 'current.log'
            baseline.write_bytes(
                b'host sshd: Failed password for known-user\n'
                b'host sshd: Failed password for invalid user known\n')
            current.write_bytes(
                b'host sshd: Failed password for private-user\n'
                b'host sshd: Failed password for invalid user hidden\n')
            result = json.loads(self.cli(
                home, 'auth-log-compare-check', baseline, current))
            self.assertEqual(result['authentication_deltas']['failed'], 0)
            self.assertEqual(result['authentication_deltas']['invalid_user'], 0)
            current.write_bytes(
                b'host sshd: Failed password for one\n'
                b'host sshd: Failed password for private-user\n'
                b'host sshd: Failed password for invalid user hidden\n')
            output = self.cli(
                home, 'auth-log-compare-check', baseline, current, code=2)
            self.assertNotIn('private-user', output)
            allowed = json.loads(self.cli(
                home, 'auth-log-compare-check', baseline, current,
                '--max-failed-increase', 1))
            self.assertEqual(allowed['authentication_deltas']['failed'], 1)
            current.write_bytes(
                b'host sshd: Failed password for known\n'
                b'host sshd: Failed password for invalid user one\n'
                b'host sshd: Failed password for invalid user two\n')
            self.cli(
                home, 'auth-log-compare-check', baseline, current,
                '--max-invalid-user-increase', 0, code=2)
            output = self.cli(
                home, 'auth-log-compare-check', baseline, current,
                '--max-failed-increase', -1, code=1)
            self.assertEqual(
                output,
                'Authentication outcome increase limits must be non-negative\n')
            self.assertFalse(home.exists())

    def test_rfc_syslog_priority_precedes_message_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'syslog.log'
            content = (
                b'<2>1 host app - - - critical by PRI\n'
                b'<11>1 host app - - - ordinary text\n'
                b'<12>1 host app - - - warning by PRI\n'
                b'<14>1 host app - - - ERROR text but informational PRI\n'
                b'<15>1 host app - - - debug by PRI\n'
                b'<999> invalid PRI INFO lexical fallback\n')
            path.write_bytes(content)
            output = self.cli(folder / 'unused', 'log-summary', path)
            result = json.loads(output)
            self.assertEqual(result['levels'], {
                'critical': 1, 'error': 1, 'warning': 1,
                'info': 2, 'debug': 1, 'unknown': 0,
            })
            self.assertNotIn('host app', output)
            self.assertNotIn(str(path), output)

    def test_file_change_during_read_is_rejected_without_partial_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'changing-private.log'
            path.write_bytes(b'INFO stable-looking content\n')
            real = path.stat()
            initial = SimpleNamespace(
                st_mode=real.st_mode, st_dev=real.st_dev, st_ino=real.st_ino,
                st_size=real.st_size, st_mtime_ns=real.st_mtime_ns,
                st_mtime=real.st_mtime)
            changed = SimpleNamespace(
                st_mode=real.st_mode, st_dev=real.st_dev, st_ino=real.st_ino,
                st_size=real.st_size + 1, st_mtime_ns=real.st_mtime_ns + 1,
                st_mtime=real.st_mtime)
            with patch('modules.logs.os.fstat', side_effect=[initial, changed]):
                output = self.cli(folder / 'unused', 'log-summary', path, code=1)
            self.assertEqual(output, 'Log file changed during read\n')
            self.assertNotIn(str(path), output)
            self.assertNotIn('stable-looking', output)

    def test_access_log_summary_counts_only_http_status_classes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'private-access.log'
            content = (
                b'192.0.2.1 - private-user [date] "GET /private HTTP/1.1" 200 12\n'
                b'192.0.2.2 - - [date] "POST /login HTTP/1.1" 404 4\n'
                b'192.0.2.3 - - [date] "GET /health HTTP/1.1" 503 0\n'
                b'{"status_code":201,"url":"/secret","client":"private-ip"}\n'
                b'{"http":{"response":{"status_code":"302"}},"message":"private"}\n'
                b'{"status":true,"message":"not a numeric status"}\n'
                b'malformed private access line\n\n')
            path.write_bytes(content)
            output = self.cli(folder / 'unused', 'access-log-summary', path)
            result = json.loads(output)
            self.assertEqual(result, {
                'bytes': len(content), 'lines': 8, 'nonempty_lines': 7,
                'sha256': hashlib.sha256(content).hexdigest(),
                'statuses': {
                    '1xx': 0, '2xx': 2, '3xx': 1,
                    '4xx': 1, '5xx': 1, 'unknown': 2,
                },
            })
            self.assertNotIn('private-user', output)
            self.assertNotIn('/secret', output)
            self.assertNotIn('private-ip', output)
            self.assertNotIn(str(path), output)
            self.assertFalse((folder / 'unused').exists())

    def test_access_log_summary_inherits_reader_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / 'access.log'
            path.write_bytes(b'host - - [date] "GET / HTTP/1.1" 200 1\n')
            output = self.cli(folder / 'unused', 'access-log-summary', path,
                              '--max-bytes', 4, code=1)
            self.assertIn('exceeds', output)
            self.assertNotIn(str(path), output)

    def test_access_log_check_uses_explicit_error_class_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            path = folder / 'private-access.log'
            path.write_bytes(
                b'host - private-user [date] "GET /missing HTTP/1.1" 404 0\n')
            result = json.loads(self.cli(home, 'access-log-check', path))
            self.assertEqual(result['statuses']['4xx'], 1)
            self.assertEqual(result['statuses']['5xx'], 0)
            output = self.cli(home, 'access-log-check', path,
                              '--max-4xx', 0, code=2)
            self.assertNotIn('private-user', output)
            self.assertNotIn('/missing', output)
            path.write_bytes(
                b'host - - [date] "GET /private HTTP/1.1" 500 0\n')
            self.cli(home, 'access-log-check', path, code=2)
            within = json.loads(self.cli(home, 'access-log-check', path, '--max-5xx', 1))
            self.assertEqual(within['statuses']['5xx'], 1)
            output = self.cli(home, 'access-log-check', path,
                              '--max-5xx', -1, code=1)
            self.assertEqual(output, 'HTTP status thresholds must be non-negative\n')
            self.assertNotIn(str(path), output)
            self.assertFalse(home.exists())

    def test_access_summary_export_is_protected_and_digest_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            source = folder / 'private-access.log'
            source.write_bytes(
                b'192.0.2.1 - private-user [date] "GET /secret HTTP/1.1" 200 1\n'
                b'192.0.2.2 - - [date] "POST /login HTTP/1.1" 500 0\n')
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            target = folder / 'access-summary.json'
            output = self.cli(
                home, 'access-log-summary-export', source,
                '--output', target, '--expect-sha256', digest, '--checksum')
            self.assertEqual(output, 'Exported access log summary with SHA-256\n')
            data = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(data['statuses']['2xx'], 1)
            self.assertEqual(data['statuses']['5xx'], 1)
            serialized = target.read_text(encoding='utf-8')
            self.assertNotIn('private-user', serialized)
            self.assertNotIn('/secret', serialized)
            self.assertNotIn(str(source), serialized)
            self.assertEqual(
                self.cli(home, 'verify-export', target),
                'Export checksum verified\n')
            if os.name == 'posix':
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                self.assertEqual(
                    Path(str(target) + '.sha256').stat().st_mode & 0o777, 0o600)
            source.write_bytes(
                b'192.0.2.3 - - [date] "GET /changed HTTP/1.1" 404 0\n')
            changed = folder / 'changed.json'
            output = self.cli(
                home, 'access-log-summary-export', source,
                '--output', changed, '--expect-sha256', digest, code=1)
            self.assertEqual(output, 'Access log file changed since review\n')
            self.assertFalse(changed.exists())
            before = target.read_bytes()
            self.cli(home, 'access-log-summary-export', source,
                     '--output', target, code=1)
            self.assertEqual(target.read_bytes(), before)
            self.assertFalse(home.exists())

    def test_access_log_compare_returns_only_status_deltas_and_digests(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'private-baseline-access.log'
            current = folder / 'private-current-access.log'
            baseline_content = (
                b'host - private-user [date] "GET /old HTTP/1.1" 200 1\n'
                b'host - - [date] "GET /missing HTTP/1.1" 404 1\n')
            current_content = (
                b'host - other-user [date] "GET /new HTTP/1.1" 200 1\n'
                b'host - - [date] "GET /failed HTTP/1.1" 500 1\n'
                b'malformed private request\n')
            baseline.write_bytes(baseline_content)
            current.write_bytes(current_content)
            output = self.cli(
                home, 'access-log-compare', baseline, current)
            result = json.loads(output)
            self.assertEqual(result, {
                'baseline_sha256': hashlib.sha256(baseline_content).hexdigest(),
                'current_sha256': hashlib.sha256(current_content).hexdigest(),
                'changed': True,
                'bytes_delta': len(current_content) - len(baseline_content),
                'lines_delta': 1,
                'nonempty_lines_delta': 1,
                'status_deltas': {
                    '1xx': 0, '2xx': 0, '3xx': 0, '4xx': -1,
                    '5xx': 1, 'unknown': 1,
                },
            })
            self.assertNotIn('private-user', output)
            self.assertNotIn('/failed', output)
            self.assertNotIn(str(baseline), output)
            same = json.loads(self.cli(
                home, 'access-log-compare', current, current))
            self.assertFalse(same['changed'])
            self.assertTrue(all(
                value == 0 for value in same['status_deltas'].values()))
            self.assertFalse(home.exists())

    def test_access_log_comparison_export_is_protected_and_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'baseline.log'
            current = folder / 'current.log'
            baseline.write_bytes(
                b'host - private-user [date] "GET /ok HTTP/1.1" 200 1\n')
            current.write_bytes(
                b'host - private-user [date] "GET /bad HTTP/1.1" 500 1\n')
            baseline_digest = hashlib.sha256(baseline.read_bytes()).hexdigest()
            current_digest = hashlib.sha256(current.read_bytes()).hexdigest()
            target = folder / 'access-comparison.json'
            output = self.cli(
                home, 'access-log-compare-export', baseline, current,
                '--output', target, '--checksum',
                '--expect-baseline-sha256', baseline_digest,
                '--expect-current-sha256', current_digest)
            self.assertEqual(
                output, 'Exported access log comparison with SHA-256\n')
            report = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(report['status_deltas']['2xx'], -1)
            self.assertEqual(report['status_deltas']['5xx'], 1)
            serialized = target.read_text(encoding='utf-8')
            self.assertNotIn('private-user', serialized)
            self.assertNotIn('/bad', serialized)
            self.assertEqual(
                self.cli(home, 'verify-export', target),
                'Export checksum verified\n')
            if os.name == 'posix':
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            current.write_bytes(
                b'host - - [date] "GET /changed HTTP/1.1" 503 1\n')
            changed = folder / 'changed.json'
            output = self.cli(
                home, 'access-log-compare-export', baseline, current,
                '--output', changed,
                '--expect-baseline-sha256', baseline_digest,
                '--expect-current-sha256', current_digest, code=1)
            self.assertEqual(
                output, 'Current access log changed since review\n')
            self.assertFalse(changed.exists())
            self.assertFalse(home.exists())

    def test_access_log_compare_check_uses_explicit_increase_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'baseline.log'
            current = folder / 'current.log'
            baseline.write_bytes(
                b'host - - [date] "GET /known HTTP/1.1" 500 1\n'
                b'host - - [date] "GET /old HTTP/1.1" 404 1\n')
            current.write_bytes(
                b'host - private-user [date] "GET /known HTTP/1.1" 500 1\n'
                b'host - - [date] "GET /new HTTP/1.1" 404 1\n')
            result = json.loads(self.cli(
                home, 'access-log-compare-check', baseline, current))
            self.assertEqual(result['status_deltas']['5xx'], 0)
            self.assertEqual(result['status_deltas']['4xx'], 0)
            current.write_bytes(
                b'host - - [date] "GET /one HTTP/1.1" 500 1\n'
                b'host - private-user [date] "GET /two HTTP/1.1" 503 1\n')
            output = self.cli(
                home, 'access-log-compare-check', baseline, current, code=2)
            self.assertNotIn('private-user', output)
            self.assertNotIn('/two', output)
            allowed = json.loads(self.cli(
                home, 'access-log-compare-check', baseline, current,
                '--max-5xx-increase', 1))
            self.assertEqual(allowed['status_deltas']['5xx'], 1)
            current.write_bytes(
                b'host - - [date] "GET /one HTTP/1.1" 404 1\n'
                b'host - - [date] "GET /two HTTP/1.1" 404 1\n')
            self.cli(home, 'access-log-compare-check', baseline, current,
                     '--max-4xx-increase', 0, code=2)
            output = self.cli(
                home, 'access-log-compare-check', baseline, current,
                '--max-5xx-increase', -1, code=1)
            self.assertEqual(
                output,
                'HTTP status increase limits must be non-negative\n')
            self.assertFalse(home.exists())

    def test_limit_and_input_fail_without_disclosing_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            path = folder / 'private-name.log'
            path.write_bytes(b'ERROR too large\n')
            output = self.cli(home, 'log-summary', path, '--max-bytes', 4, code=1)
            self.assertIn('exceeds', output)
            self.assertNotIn(str(path), output)
            output = self.cli(home, 'log-summary', path, '--max-bytes', 0, code=1)
            self.assertIn('limit', output)
            self.assertNotIn(str(path), output)
            output = self.cli(home, 'log-summary', path,
                              '--max-bytes', 1024 * 1024 * 1024 + 1, code=1)
            self.assertIn('limit', output)
            self.assertNotIn(str(path), output)
            output = self.cli(home, 'log-summary', folder / 'missing.log', code=1)
            self.assertEqual(output, 'Cannot read log file\n')
            self.assertFalse(home.exists())

    def test_export_is_protected_content_free_and_verifiable(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            source = folder / 'sensitive-source.log'
            source.write_bytes(b'INFO startup for private-user\nERROR rejected private-token\n')
            target = folder / 'summary.json'
            output = self.cli(home, 'log-summary-export', source,
                              '--output', target, '--checksum')
            self.assertEqual(output, 'Exported log summary with SHA-256\n')
            data = json.loads(target.read_text(encoding='utf-8'))
            self.assertEqual(data['lines'], 2)
            self.assertEqual(data['levels']['info'], 1)
            self.assertEqual(data['levels']['error'], 1)
            serialized = target.read_text(encoding='utf-8')
            self.assertNotIn('private-user', serialized)
            self.assertNotIn('private-token', serialized)
            self.assertNotIn(str(source), serialized)
            self.assertEqual(
                self.cli(home, 'verify-export', target),
                'Export checksum verified\n')
            if os.name == 'posix':
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                self.assertEqual(
                    Path(str(target) + '.sha256').stat().st_mode & 0o777, 0o600)
            self.assertFalse(home.exists())

    def test_export_never_overwrites_and_rolls_back_sidecar_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            source = folder / 'source.log'
            source.write_bytes(b'WARNING synthetic\n')
            target = folder / 'summary.json'
            self.cli(home, 'log-summary-export', source, '--output', target)
            before = target.read_bytes()
            output = self.cli(home, 'log-summary-export', source,
                              '--output', target, code=1)
            self.assertIn('exists', output)
            self.assertEqual(target.read_bytes(), before)
            blocked = folder / 'blocked.json'
            sidecar = Path(str(blocked) + '.sha256')
            sidecar.write_text('existing', encoding='ascii')
            self.cli(home, 'log-summary-export', source, '--output', blocked,
                     '--checksum', code=1)
            self.assertFalse(blocked.exists())
            self.assertEqual(sidecar.read_text(encoding='ascii'), 'existing')
            output = self.cli(home, 'log-summary-export', source,
                              '--output', folder / 'summary.txt', code=1)
            self.assertIn('.json', output)
            self.assertFalse(home.exists())

    def test_export_can_be_bound_to_reviewed_source_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / 'source.log'
            source.write_bytes(b'INFO reviewed\n')
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            target = folder / 'bound.json'
            self.cli(folder / 'unused', 'log-summary-export', source,
                     '--output', target, '--expect-sha256', digest)
            self.assertTrue(target.is_file())
            source.write_bytes(b'ERROR changed\n')
            changed = folder / 'changed.json'
            output = self.cli(folder / 'unused', 'log-summary-export', source,
                              '--output', changed, '--expect-sha256', digest, code=1)
            self.assertEqual(output, 'Log file changed since review\n')
            self.assertFalse(changed.exists())
            invalid = folder / 'invalid.json'
            output = self.cli(folder / 'unused', 'log-summary-export', source,
                              '--output', invalid, '--expect-sha256', 'ABC', code=1)
            self.assertIn('lowercase hex', output)
            self.assertFalse(invalid.exists())

    def test_log_check_distinguishes_attention_from_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            routine = folder / 'routine.log'
            routine.write_bytes(b'INFO started\nWARNING synthetic warning\n')
            result = json.loads(self.cli(home, 'log-check', routine))
            self.assertEqual(result['levels']['critical'], 0)
            self.assertEqual(result['levels']['error'], 0)
            attention = folder / 'attention.log'
            attention.write_bytes(
                b'INFO started\nERROR private-user rejected\nFATAL private-token hidden\n')
            output = self.cli(home, 'log-check', attention, code=2)
            result = json.loads(output)
            self.assertEqual(result['levels']['critical'], 1)
            self.assertEqual(result['levels']['error'], 1)
            self.assertNotIn('private-user', output)
            self.assertNotIn('private-token', output)
            self.assertNotIn(str(attention), output)
            output = self.cli(home, 'log-check', attention, '--max-bytes', 4, code=1)
            self.assertIn('exceeds', output)
            self.assertNotIn(str(attention), output)
            self.assertFalse(home.exists())

    def test_log_compare_returns_only_deltas_and_digests(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'private-baseline.log'
            current = folder / 'private-current.log'
            baseline_content = b'INFO started for private-user\nWARNING disk high\n'
            current_content = (b'INFO started for other-user\nERROR login rejected\n'
                               b'FATAL service stopped with private-token\n')
            baseline.write_bytes(baseline_content)
            current.write_bytes(current_content)
            output = self.cli(home, 'log-compare', baseline, current)
            result = json.loads(output)
            self.assertEqual(result, {
                'baseline_sha256': hashlib.sha256(baseline_content).hexdigest(),
                'current_sha256': hashlib.sha256(current_content).hexdigest(),
                'changed': True,
                'bytes_delta': len(current_content) - len(baseline_content),
                'lines_delta': 1,
                'nonempty_lines_delta': 1,
                'level_deltas': {
                    'critical': 1, 'error': 1, 'warning': -1,
                    'info': 0, 'debug': 0, 'unknown': 0,
                },
            })
            self.assertNotIn('private-user', output)
            self.assertNotIn('private-token', output)
            self.assertNotIn(str(baseline), output)
            self.assertNotIn(str(current), output)
            same = json.loads(self.cli(home, 'log-compare', current, current))
            self.assertFalse(same['changed'])
            self.assertTrue(all(value == 0 for value in same['level_deltas'].values()))
            self.assertFalse(home.exists())

    def test_log_compare_preserves_bounded_generic_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            present = folder / 'present.log'
            present.write_bytes(b'INFO synthetic\n')
            missing = folder / 'sensitive-missing.log'
            output = self.cli(folder / 'unused', 'log-compare', present, missing, code=1)
            self.assertEqual(output, 'Cannot read log file\n')
            self.assertNotIn(str(missing), output)
            output = self.cli(folder / 'unused', 'log-compare', present, present,
                              '--max-bytes', 4, code=1)
            self.assertIn('exceeds', output)
            self.assertNotIn(str(present), output)

    def test_log_compare_check_signals_only_increased_severe_levels(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'baseline.log'
            current = folder / 'current.log'
            baseline.write_bytes(b'ERROR known failure\nWARNING old warning\n')
            current.write_bytes(b'ERROR known failure\nINFO recovered\n')
            result = json.loads(self.cli(
                home, 'log-compare-check', baseline, current))
            self.assertEqual(result['level_deltas']['error'], 0)
            self.assertEqual(result['level_deltas']['warning'], -1)
            current.write_bytes(
                b'ERROR known failure\nERROR new private-user failure\nFATAL stopped\n')
            output = self.cli(
                home, 'log-compare-check', baseline, current, code=2)
            result = json.loads(output)
            self.assertEqual(result['level_deltas']['error'], 1)
            self.assertEqual(result['level_deltas']['critical'], 1)
            self.assertNotIn('private-user', output)
            self.assertNotIn(str(baseline), output)
            self.assertNotIn(str(current), output)
            output = self.cli(home, 'log-compare-check', baseline, current,
                              '--max-bytes', 4, code=1)
            self.assertIn('exceeds', output)
            self.assertFalse(home.exists())

    def test_log_comparison_export_is_protected_and_verifiable(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            home = folder / 'unused'
            baseline = folder / 'private-baseline.log'
            current = folder / 'private-current.log'
            baseline.write_bytes(b'INFO private-user started\n')
            current.write_bytes(b'ERROR private-token rejected\n')
            target = folder / 'comparison.json'
            output = self.cli(
                home, 'log-compare-export', baseline, current,
                '--output', target, '--checksum')
            self.assertEqual(output, 'Exported log comparison with SHA-256\n')
            data = json.loads(target.read_text(encoding='utf-8'))
            self.assertTrue(data['changed'])
            self.assertEqual(data['level_deltas']['info'], -1)
            self.assertEqual(data['level_deltas']['error'], 1)
            serialized = target.read_text(encoding='utf-8')
            self.assertNotIn('private-user', serialized)
            self.assertNotIn('private-token', serialized)
            self.assertNotIn(str(baseline), serialized)
            self.assertNotIn(str(current), serialized)
            self.assertEqual(
                self.cli(home, 'verify-export', target),
                'Export checksum verified\n')
            if os.name == 'posix':
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
                self.assertEqual(
                    Path(str(target) + '.sha256').stat().st_mode & 0o777, 0o600)
            before = target.read_bytes()
            self.cli(home, 'log-compare-export', baseline, current,
                     '--output', target, code=1)
            self.assertEqual(target.read_bytes(), before)
            self.assertFalse(home.exists())

    def test_comparison_export_can_bind_both_reviewed_digests(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            baseline = folder / 'baseline.log'
            current = folder / 'current.log'
            baseline.write_bytes(b'INFO baseline\n')
            current.write_bytes(b'ERROR current\n')
            baseline_digest = hashlib.sha256(baseline.read_bytes()).hexdigest()
            current_digest = hashlib.sha256(current.read_bytes()).hexdigest()
            target = folder / 'bound-comparison.json'
            self.cli(folder / 'unused', 'log-compare-export', baseline, current,
                     '--output', target,
                     '--expect-baseline-sha256', baseline_digest,
                     '--expect-current-sha256', current_digest)
            self.assertTrue(target.is_file())
            current.write_bytes(b'WARNING changed\n')
            changed = folder / 'changed.json'
            output = self.cli(folder / 'unused', 'log-compare-export', baseline, current,
                              '--output', changed,
                              '--expect-baseline-sha256', baseline_digest,
                              '--expect-current-sha256', current_digest, code=1)
            self.assertEqual(output, 'Current log changed since review\n')
            self.assertFalse(changed.exists())
            baseline.write_bytes(b'DEBUG changed too\n')
            changed = folder / 'baseline-changed.json'
            output = self.cli(folder / 'unused', 'log-compare-export', baseline, current,
                              '--output', changed,
                              '--expect-baseline-sha256', baseline_digest, code=1)
            self.assertEqual(output, 'Baseline log changed since review\n')
            self.assertFalse(changed.exists())

    @unittest.skipUnless(hasattr(os, 'O_NOFOLLOW'), 'No no-follow file flag')
    def test_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            target = folder / 'target.log'
            target.write_bytes(b'INFO hidden\n')
            link = folder / 'link.log'
            link.symlink_to(target)
            output = self.cli(folder / 'unused', 'log-summary', link, code=1)
            self.assertEqual(output, 'Cannot read log file\n')
            self.assertNotIn(str(link), output)
