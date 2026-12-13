import gzip
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.getenv('ODIS_GUI_TEST') == '1', 'Requires Tk and display')
class Window(unittest.TestCase):
    def test_watch_session_comparison_is_explicit_and_content_free(self):
        import desktop
        from modules import watch

        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as model:
            folder = Path(tmp)
            baseline_path = folder / 'baseline-session.json'
            current_path = folder / 'current-session.json'
            baseline = watch.Session('severity', False, {'error': 0})
            baseline.add({
                'event': 'started', 'lines': 1,
                'levels': {'critical': 0, 'error': 1, 'warning': 0,
                           'info': 0, 'debug': 0, 'unknown': 0},
            })
            watch.export_session(baseline, 'polls', baseline_path, checksum=True)
            current = watch.Session('severity', False, {'error': 0})
            current.add({
                'event': 'started', 'lines': 2,
                'levels': {'critical': 0, 'error': 2, 'warning': 0,
                           'info': 0, 'debug': 0, 'unknown': 0},
            })
            watch.export_session(current, 'alert', current_path, checksum=True)
            view = desktop.Review(root, folder / 'home')
            with patch('desktop.messagebox.askyesnocancel', return_value=True) as consent, \
                    patch('desktop.filedialog.askopenfilename',
                          side_effect=[str(baseline_path), str(current_path)]) as dialog:
                window = view.watch_session_compare()
            consent.assert_called_once()
            self.assertEqual(dialog.call_count, 2)
            root.update()
            details = window.details.get('1.0', 'end')
            report = json.loads(details)
            self.assertEqual(report['kind'], 'severity')
            self.assertTrue(report['input_checksums_verified'])
            self.assertEqual(report['lines_delta'], 1)
            self.assertEqual(report['levels_deltas']['error'], 1)
            self.assertNotIn(str(baseline_path), details)
            self.assertNotIn(str(current_path), details)
            self.assertTrue(window.verified_inputs)
            self.assertIn('content-free watch-session comparison',
                          view.output.get('1.0', 'end'))
            target = folder / 'session-comparison.json'
            window.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(target)):
                window.export_button.invoke()
            self.assertEqual(json.loads(target.read_text('utf8')), report)
            self.assertTrue(Path(str(target) + '.sha256').is_file())
            self.assertEqual(window.status.cget('text'),
                             'Exported watch session comparison with SHA-256')
            model.assert_not_called()

    def test_foreground_watch_is_explicit_bounded_and_stoppable(self):
        import desktop

        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as model:
            home = Path(tmp)
            source = home / 'private.log'
            source.write_bytes(b'{"status":500}\n')
            view = desktop.Review(root, home)
            window = view.watch_log()
            self.assertIsNone(window.source)
            with patch('desktop.filedialog.askopenfilename', return_value='') as pick:
                window.limits.insert(0, 'private=1')
                window.start_button.invoke()
                pick.assert_not_called()
                window.kind.set('access')
                window.hint(True)
                window.limits.insert(0, '5xx=0')
                window.start_button.invoke()
                self.assertIsNone(window.timer)
                pick.return_value = str(source)
                window.start_button.invoke()

            def receive():
                window.after_cancel(window.timer)
                report = window.results.get(timeout=5)
                window.results.put(report)
                window._receive()

            receive()
            first = window.table.get_children()[0]
            self.assertEqual(window.table.item(first, 'values')[2], '0')
            self.assertTrue(window.kind.instate(['disabled']))
            with source.open('ab') as stream:
                stream.write(b'{"status":503,"message":"private"}\n')
            window.after_cancel(window.timer)
            window._poll()
            receive()
            latest = window.table.get_children()[0]
            values = window.table.item(latest, 'values')
            self.assertEqual(values[2:5], ('1', '5xx=1', '5xx'))
            self.assertNotIn('private', str(values))
            self.assertEqual(window.alerts, 1)
            for i in range(100):
                window.after_cancel(window.timer)
                window.results.put({'event': 'update', 'lines': 0, 'statuses': {},
                                    'backlog_bytes': 0})
                window._receive()
            self.assertEqual(len(window.table.get_children()), 100)
            window.stop_button.invoke()
            self.assertIsNone(window.timer)
            self.assertIsNone(window.source)
            self.assertTrue(window.kind.instate(['readonly']))
            self.assertTrue(window.export_button.instate(['!disabled']))
            exported = home / 'watch-session.json'
            window.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename', return_value=str(exported)):
                window.export_button.invoke()
            report = json.loads(exported.read_text('utf8'))
            self.assertEqual(report['ended'], 'stopped')
            self.assertRegex(report['started_utc'], r'^\d{4}-\d{2}-\d{2}T')
            self.assertGreaterEqual(report['ended_utc'], report['started_utc'])
            self.assertEqual(report['kind'], 'access')
            self.assertEqual(report['polls'], 102)
            self.assertEqual(report['statuses']['5xx'], 1)
            self.assertEqual(report['alert_polls'], 1)
            self.assertNotIn('private', exported.read_text('utf8'))
            self.assertTrue(Path(str(exported) + '.sha256').is_file())
            with patch('desktop.filedialog.askopenfilename', return_value=str(source)):
                window.from_start.set(True)
                window.start_button.invoke()
                self.assertTrue(window.export_button.instate(['disabled']))
                self.assertTrue(window.from_start_button.instate(['disabled']))
                receive()
                self.assertEqual(len(window.table.get_children()), 1)
                self.assertEqual(window.alerts, 1)
                self.assertTrue(window.session.from_start)
                self.assertEqual(window.session.counts['5xx'], 2)
                source.unlink()
                window.after_cancel(window.timer)
                window._poll()
                receive()
                self.assertIn('Waiting for file', window.status.cget('text'))
                window.stop()
                self.assertTrue(window.from_start_button.instate(['!disabled']))
                window.start_button.invoke()
                receive()
                self.assertIsNone(window.source)
                self.assertTrue(window.export_button.instate(['disabled']))
                self.assertNotIn('private', window.status.cget('text'))
                source.touch()
                window.start_button.invoke()
                window.destroy()
                self.assertIsNone(window.timer)
            model.assert_not_called()

    def test_local_asset_dashboard(self):
        import desktop
        import json
        import sqlite3
        from contextlib import closing

        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as generate:
            home = Path(tmp)
            view = desktop.Review(root, home)
            self.assertIsNotNone(view.command('asset-add', 'server-1'))
            self.assertIsNotNone(view.command('asset-add', 'server-2'))
            self.assertIsNotNone(view.command('heartbeat', '1'))
            with closing(sqlite3.connect(home / 'memory.sqlite3')) as db, db:
                db.execute("UPDATE heartbeats SET received_utc='2000-01-01 00:00:00'")
            window = view.assets()
            root.update()
            self.assertEqual(window.table.get_children(), ('1', '2'))
            self.assertEqual(window.table.item('1', 'values'),
                             ('1', 'server-1', '2000-01-01 00:00:00', 'stale'))
            self.assertEqual(window.table.item('2', 'values'), ('2', 'server-2', '—', 'never'))
            self.assertEqual(window.status.cget('text'),
                             '2/2 shown · 0 online · 1 stale · 1 never')
            window.state.set('stale')
            window.filter.event_generate('<<ComboboxSelected>>')
            root.update()
            self.assertEqual(window.table.get_children(), ('1',))
            self.assertEqual(window.status.cget('text'),
                             '1/2 shown · 0 online · 1 stale · 1 never')
            window.state.set('all')
            window.filter.event_generate('<<ComboboxSelected>>')
            root.update()
            self.assertEqual(window.table.get_children(), ('1', '2'))
            snapshot = home / 'asset-state.json'
            window.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename', return_value=str(snapshot)):
                window.export_button.invoke()
            exported = json.loads(snapshot.read_text('utf8'))
            self.assertEqual(exported['stale_after'], 300)
            self.assertEqual([row['id'] for row in exported['assets']], [1, 2])
            self.assertNotIn('token', json.dumps(exported))
            self.assertTrue(Path(str(snapshot) + '.sha256').is_file())
            with patch('desktop.filedialog.askopenfilename', return_value=str(snapshot)):
                view.verify_export()
            self.assertEqual(view.output.get('1.0', 'end').strip(),
                             'Export checksum verified')
            fleet_summary = home / 'fleet-summary.json'
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(fleet_summary)):
                window.summary_export_button.invoke()
            exported_summary = json.loads(fleet_summary.read_text('utf8'))
            self.assertEqual(exported_summary, {
                'stale_after': 300, 'asset_count': 2,
                'online': 0, 'stale': 1, 'never': 1,
            })
            self.assertNotIn('server-', json.dumps(exported_summary))
            self.assertNotIn('token', json.dumps(exported_summary))
            self.assertTrue(Path(str(fleet_summary) + '.sha256').is_file())
            with patch('desktop.filedialog.askopenfilename', return_value=str(fleet_summary)):
                view.verify_export()
            self.assertEqual(view.output.get('1.0', 'end').strip(),
                             'Export checksum verified')
            window.state.set('stale')
            window.filter.event_generate('<<ComboboxSelected>>')
            root.update()
            attention = home / 'fleet-attention.json'
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(attention)):
                window.attention_export_button.invoke()
            exported_attention = json.loads(attention.read_text('utf8'))
            self.assertEqual(exported_attention, {
                'stale_after': 300,
                'attention': [{'id': 1, 'state': 'stale'},
                              {'id': 2, 'state': 'never'}],
            })
            self.assertNotIn('server-', json.dumps(exported_attention))
            self.assertNotIn('received', json.dumps(exported_attention))
            self.assertNotIn('token', json.dumps(exported_attention))
            self.assertTrue(Path(str(attention) + '.sha256').is_file())
            with patch('desktop.filedialog.askopenfilename', return_value=str(attention)):
                view.verify_export()
            self.assertEqual(view.output.get('1.0', 'end').strip(),
                             'Export checksum verified')
            window.state.set('all')
            window.filter.event_generate('<<ComboboxSelected>>')
            root.update()
            window.threshold.set('60')
            with patch('desktop.messagebox.showerror') as error, \
                    patch('desktop.filedialog.asksaveasfilename') as dialog:
                window.export_button.invoke()
                window.summary_export_button.invoke()
                window.attention_export_button.invoke()
                self.assertEqual(error.call_count, 3)
                self.assertTrue(all('Refresh' in call.args[1]
                                    for call in error.call_args_list))
                dialog.assert_not_called()
            window.threshold.set('0')
            with patch('desktop.messagebox.showerror') as error:
                window.refresh()
                error.assert_called_once()
            self.assertEqual(window.table.get_children(), ('1', '2'))
            window.threshold.set('not-a-number')
            with patch('desktop.messagebox.showerror') as error:
                window.refresh()
                error.assert_called_once()
            self.assertEqual(window.table.get_children(), ('1', '2'))
            self.assertNotIn('token', json.dumps(window.table.item('1')))
            self.assertTrue(window.history_button.instate(['disabled']))
            for _ in range(26):
                self.assertIsNotNone(view.command('heartbeat', '1'))
            with closing(sqlite3.connect(home / 'memory.sqlite3')) as db, db:
                db.execute("""UPDATE heartbeats
                              SET received_utc=datetime('2000-01-01 00:00:00',
                                  '+' || (id + CASE WHEN id >= 15 THEN 600 ELSE 0 END) ||
                                  ' seconds')
                              WHERE asset_id=1""")
            window.table.selection_set('1')
            root.update()
            self.assertTrue(window.history_button.instate(['!disabled']))
            events = window.open_history()
            root.update()
            self.assertEqual(len(events.table.get_children()), 25)
            self.assertEqual(events.table.get_children()[0], '27')
            self.assertNotIn('token', json.dumps(events.table.item('27')))
            events.summary_button.invoke()
            root.update()
            self.assertIn('27 events', events.summary.cget('text'))
            self.assertIn('1 gaps over 300s', events.summary.cget('text'))
            self.assertIn('longest 601s', events.summary.cget('text'))
            self.assertNotIn('server-1', events.summary.cget('text'))
            summary = home / 'heartbeat-summary.json'
            events.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename', return_value=str(summary)):
                events.summary_export_button.invoke()
            exported_summary = json.loads(summary.read_text('utf8'))
            self.assertEqual(exported_summary['asset'], 1)
            self.assertEqual(exported_summary['longer_than'], 300)
            self.assertEqual(exported_summary['heartbeat_count'], 27)
            self.assertEqual(exported_summary['gap_count'], 1)
            self.assertEqual(exported_summary['longest_gap_seconds'], 601)
            self.assertNotIn('server-1', json.dumps(exported_summary))
            self.assertNotIn('token', json.dumps(exported_summary))
            self.assertTrue(Path(str(summary) + '.sha256').is_file())
            with patch('desktop.filedialog.askopenfilename', return_value=str(summary)):
                view.verify_export()
            self.assertEqual(view.output.get('1.0', 'end').strip(),
                             'Export checksum verified')
            events.gap_threshold.set('60')
            with patch('desktop.messagebox.showerror') as error, \
                    patch('desktop.filedialog.asksaveasfilename') as dialog:
                events.summary_export_button.invoke()
                error.assert_called_once()
                self.assertIn('Refresh summary', error.call_args.args[1])
                dialog.assert_not_called()
            events.gap_threshold.set('300')
            gaps = events.open_gaps()
            root.update()
            self.assertEqual(gaps.table.get_children(), ('15',))
            self.assertEqual(gaps.table.item('15', 'values'),
                             ('14', '2000-01-01 00:00:14', '15',
                              '2000-01-01 00:10:15', '601'))
            self.assertIn('Over 300s', gaps.status.cget('text'))
            self.assertNotIn('token', json.dumps(gaps.table.item('15')))
            gap_report = home / 'heartbeat-gaps.json'
            gaps.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename', return_value=str(gap_report)):
                gaps.export_button.invoke()
            exported_gaps = json.loads(gap_report.read_text('utf8'))
            self.assertEqual(exported_gaps['asset'], 1)
            self.assertEqual(exported_gaps['longer_than'], 300)
            self.assertEqual([row['to_id'] for row in exported_gaps['gaps']], [15])
            self.assertNotIn('token', json.dumps(exported_gaps))
            self.assertTrue(Path(str(gap_report) + '.sha256').is_file())
            with patch('desktop.filedialog.askopenfilename', return_value=str(gap_report)):
                view.verify_export()
            self.assertEqual(view.output.get('1.0', 'end').strip(),
                             'Export checksum verified')
            events.gap_threshold.set('0')
            with patch('desktop.messagebox.showerror') as error:
                self.assertIsNone(events.open_gaps())
                error.assert_called_once()
            events.gap_threshold.set('300')
            timeline = home / 'heartbeat-timeline.json'
            events.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename', return_value=str(timeline)):
                events.export_button.invoke()
            exported_timeline = json.loads(timeline.read_text('utf8'))
            self.assertEqual(exported_timeline['asset'], 1)
            self.assertEqual([row['id'] for row in exported_timeline['heartbeats']],
                             list(range(27, 0, -1)))
            self.assertNotIn('token', json.dumps(exported_timeline))
            self.assertTrue(Path(str(timeline) + '.sha256').is_file())
            with patch('desktop.filedialog.askopenfilename', return_value=str(timeline)):
                view.verify_export()
            self.assertEqual(view.output.get('1.0', 'end').strip(),
                             'Export checksum verified')
            self.assertTrue(events.older.instate(['!disabled']))
            events.older.invoke()
            root.update()
            self.assertEqual(events.table.get_children(), ('2', '1'))
            self.assertTrue(events.older.instate(['disabled']))
            events.newer.invoke()
            root.update()
            self.assertEqual(events.table.get_children()[0], '27')
            self.assertTrue(events.newer.instate(['disabled']))
            generate.assert_not_called()

    def test_import_preview_and_history(self):
        import desktop
        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as generate:
            view = desktop.Review(root, Path(tmp))
            sample = Path(tmp) / 'example.txt'
            sample.write_text('Sample source', encoding='utf8')
            with patch('desktop.filedialog.askopenfilename', return_value=str(sample)):
                view.pick()
            view.notes.selection_set(0)
            view.adapter.set('openai-local')
            view.model.insert(0, 'demo')
            view.preview()
            root.update_idletasks()
            self.assertIn('Sample source', view.output.get('1.0', 'end'))
            self.assertIn('Plan 1', view.output.get('1.0', 'end'))
            self.assertIn('openai-local', view.output.get('1.0', 'end'))
            view.history()
            self.assertIn('No recorded runs', view.output.get('1.0', 'end'))
            generate.assert_not_called()

    def test_offline_log_summary_review_and_digest_bound_export(self):
        import desktop
        import json
        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as generate:
            folder = Path(tmp)
            view = desktop.Review(root, folder / 'notebook')
            source = folder / 'sensitive-server.log.gz'
            source_content = (
                'INFO startup for private-user\nERROR denied private-token\n'
                '192.0.2.1 - private-user [date] "GET /secret HTTP/1.1" 200 1\n'
                '192.0.2.2 - - [date] "POST /login HTTP/1.1" 500 0\n'
                'host sshd: Accepted publickey for accepted-user from 192.0.2.3\n'
                'host sshd: Failed password for invalid user hidden from 192.0.2.4\n'
                'kernel: [UFW BLOCK] SRC=192.0.2.5 DST=10.0.0.1 DPT=22\n'
                'kernel: [UFW ALLOW] SRC=192.0.2.6 DST=10.0.0.2 DPT=443\n')
            source.write_bytes(gzip.compress(source_content.encode('utf8'), mtime=0))
            with patch('desktop.filedialog.askopenfilename',
                       return_value=str(source)) as dialog:
                window = view.log_summary()
            self.assertIn('*.gz', dialog.call_args.kwargs['filetypes'][0][1])
            root.update()
            details = window.details.get('1.0', 'end')
            summary = json.loads(details)
            self.assertEqual(summary['lines'], 8)
            self.assertTrue(summary['compressed'])
            self.assertEqual(summary['decoded_bytes'], len(source_content.encode('utf8')))
            self.assertEqual(summary['levels']['info'], 1)
            self.assertEqual(summary['levels']['error'], 1)
            self.assertNotIn('private-user', details)
            self.assertNotIn('private-token', details)
            self.assertNotIn(str(source), details)
            target = folder / 'summary.json'
            window.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename', return_value=str(target)):
                window.export_button.invoke()
            self.assertEqual(json.loads(target.read_text('utf8')), summary)
            self.assertTrue(Path(str(target) + '.sha256').is_file())
            access = window.access_summary()
            root.update()
            access_details = access.details.get('1.0', 'end')
            access_summary = json.loads(access_details)
            self.assertEqual(access_summary['statuses']['2xx'], 1)
            self.assertEqual(access_summary['statuses']['5xx'], 1)
            self.assertEqual(access_summary['statuses']['unknown'], 6)
            self.assertNotIn('private-user', access_details)
            self.assertNotIn('/secret', access_details)
            access_target = folder / 'access-summary.json'
            access.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(access_target)):
                access.export_button.invoke()
            self.assertEqual(json.loads(access_target.read_text('utf8')), access_summary)
            self.assertTrue(Path(str(access_target) + '.sha256').is_file())
            auth = window.auth_summary()
            root.update()
            auth_details = auth.details.get('1.0', 'end')
            auth_summary = json.loads(auth_details)
            self.assertEqual(auth_summary['authentication']['accepted'], 1)
            self.assertEqual(auth_summary['authentication']['invalid_user'], 1)
            self.assertEqual(auth_summary['authentication']['unknown'], 6)
            self.assertNotIn('accepted-user', auth_details)
            self.assertNotIn('192.0.2.', auth_details)
            self.assertNotIn(str(source), auth_details)
            auth_target = folder / 'auth-summary.json'
            auth.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(auth_target)):
                auth.export_button.invoke()
            self.assertEqual(json.loads(auth_target.read_text('utf8')), auth_summary)
            self.assertTrue(Path(str(auth_target) + '.sha256').is_file())
            firewall = window.firewall_summary()
            root.update()
            firewall_details = firewall.details.get('1.0', 'end')
            firewall_summary = json.loads(firewall_details)
            self.assertEqual(firewall_summary['firewall']['block'], 1)
            self.assertEqual(firewall_summary['firewall']['allow'], 1)
            self.assertEqual(firewall_summary['firewall']['unknown'], 6)
            self.assertNotIn('192.0.2.', firewall_details)
            self.assertNotIn('DPT', firewall_details)
            self.assertNotIn(str(source), firewall_details)
            firewall_target = folder / 'firewall-summary.json'
            firewall.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(firewall_target)):
                firewall.export_button.invoke()
            self.assertEqual(
                json.loads(firewall_target.read_text('utf8')), firewall_summary)
            self.assertTrue(Path(str(firewall_target) + '.sha256').is_file())
            firewall_baseline = folder / 'baseline-firewall.log'
            firewall_baseline.write_text(
                'kernel: [UFW ALLOW] SRC=192.0.2.10 DPT=443\n'
                'kernel: [UFW REJECT] SRC=192.0.2.11 DPT=25\n',
                encoding='utf8')
            with patch('desktop.filedialog.askopenfilename',
                       return_value=str(firewall_baseline)) as dialog:
                firewall_comparison = firewall.compare()
            self.assertIn('*.gz', dialog.call_args.kwargs['filetypes'][0][1])
            root.update()
            firewall_comparison_details = firewall_comparison.details.get(
                '1.0', 'end')
            firewall_report = json.loads(firewall_comparison_details)
            self.assertTrue(firewall_report['changed'])
            self.assertEqual(firewall_report['firewall_deltas']['allow'], 0)
            self.assertEqual(firewall_report['firewall_deltas']['block'], 1)
            self.assertEqual(firewall_report['firewall_deltas']['reject'], -1)
            self.assertEqual(firewall_report['firewall_deltas']['unknown'], 6)
            self.assertNotIn('192.0.2.', firewall_comparison_details)
            self.assertNotIn('DPT', firewall_comparison_details)
            self.assertNotIn(str(firewall_baseline), firewall_comparison_details)
            firewall_comparison_target = folder / 'firewall-comparison.json'
            firewall_comparison.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(firewall_comparison_target)):
                firewall_comparison.export_button.invoke()
            self.assertEqual(
                json.loads(firewall_comparison_target.read_text('utf8')),
                firewall_report)
            self.assertTrue(
                Path(str(firewall_comparison_target) + '.sha256').is_file())
            auth_baseline = folder / 'baseline-auth.log'
            auth_baseline.write_text(
                'host sshd: Accepted publickey for baseline-user from 192.0.2.8\n'
                'host sshd: Failed password for known-user from 192.0.2.9\n',
                encoding='utf8')
            with patch('desktop.filedialog.askopenfilename',
                       return_value=str(auth_baseline)) as dialog:
                auth_comparison = auth.compare()
            self.assertIn('*.gz', dialog.call_args.kwargs['filetypes'][0][1])
            root.update()
            auth_comparison_details = auth_comparison.details.get('1.0', 'end')
            auth_report = json.loads(auth_comparison_details)
            self.assertTrue(auth_report['changed'])
            self.assertEqual(auth_report['authentication_deltas']['accepted'], 0)
            self.assertEqual(auth_report['authentication_deltas']['failed'], -1)
            self.assertEqual(auth_report['authentication_deltas']['invalid_user'], 1)
            self.assertEqual(auth_report['authentication_deltas']['unknown'], 6)
            self.assertNotIn('baseline-user', auth_comparison_details)
            self.assertNotIn('accepted-user', auth_comparison_details)
            self.assertNotIn('192.0.2.', auth_comparison_details)
            auth_comparison_target = folder / 'auth-comparison.json'
            auth_comparison.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(auth_comparison_target)):
                auth_comparison.export_button.invoke()
            self.assertEqual(
                json.loads(auth_comparison_target.read_text('utf8')),
                auth_report)
            self.assertTrue(
                Path(str(auth_comparison_target) + '.sha256').is_file())
            access_baseline = folder / 'baseline-access.log'
            access_baseline.write_text(
                '192.0.2.3 - baseline-user [date] "GET /ok HTTP/1.1" 200 1\n'
                '192.0.2.4 - - [date] "GET /old HTTP/1.1" 404 0\n',
                encoding='utf8')
            with patch('desktop.filedialog.askopenfilename',
                       return_value=str(access_baseline)) as dialog:
                access_comparison = access.compare()
            self.assertIn('*.gz', dialog.call_args.kwargs['filetypes'][0][1])
            root.update()
            access_comparison_details = access_comparison.details.get('1.0', 'end')
            access_report = json.loads(access_comparison_details)
            self.assertTrue(access_report['changed'])
            self.assertEqual(access_report['status_deltas']['2xx'], 0)
            self.assertEqual(access_report['status_deltas']['4xx'], -1)
            self.assertEqual(access_report['status_deltas']['5xx'], 1)
            self.assertEqual(access_report['status_deltas']['unknown'], 6)
            self.assertNotIn('baseline-user', access_comparison_details)
            self.assertNotIn('/secret', access_comparison_details)
            self.assertNotIn(str(access_baseline), access_comparison_details)
            access_comparison_target = folder / 'access-comparison.json'
            access_comparison.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(access_comparison_target)):
                access_comparison.export_button.invoke()
            self.assertEqual(
                json.loads(access_comparison_target.read_text('utf8')),
                access_report)
            self.assertTrue(
                Path(str(access_comparison_target) + '.sha256').is_file())
            baseline = folder / 'baseline.log'
            baseline.write_text('INFO baseline\nWARNING old warning\n', encoding='utf8')
            with patch('desktop.filedialog.askopenfilename',
                       return_value=str(baseline)) as dialog:
                comparison = window.compare()
            self.assertIn('*.gz', dialog.call_args.kwargs['filetypes'][0][1])
            root.update()
            comparison_details = comparison.details.get('1.0', 'end')
            report = json.loads(comparison_details)
            self.assertTrue(report['changed'])
            self.assertEqual(report['level_deltas']['error'], 1)
            self.assertNotIn(str(baseline), comparison_details)
            self.assertNotIn(str(source), comparison_details)
            comparison_target = folder / 'comparison.json'
            comparison.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(comparison_target)):
                comparison.export_button.invoke()
            self.assertEqual(json.loads(comparison_target.read_text('utf8')), report)
            self.assertTrue(Path(str(comparison_target) + '.sha256').is_file())
            source.write_text('WARNING changed after review\n', encoding='utf8')
            changed = folder / 'changed.json'
            with patch('desktop.filedialog.asksaveasfilename', return_value=str(changed)), \
                    patch('desktop.messagebox.showerror') as error:
                window.export_button.invoke()
                error.assert_called_once()
                self.assertIn('changed since review', error.call_args.args[1])
            self.assertFalse(changed.exists())
            changed_comparison = folder / 'changed-comparison.json'
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(changed_comparison)), \
                    patch('desktop.messagebox.showerror') as error:
                comparison.export_button.invoke()
                error.assert_called_once()
                self.assertIn('Current log changed since review', error.call_args.args[1])
            self.assertFalse(changed_comparison.exists())
            changed_access = folder / 'changed-access.json'
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(changed_access)), \
                    patch('desktop.messagebox.showerror') as error:
                access.export_button.invoke()
                error.assert_called_once()
                self.assertIn('changed since review', error.call_args.args[1])
            self.assertFalse(changed_access.exists())
            changed_auth = folder / 'changed-auth.json'
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(changed_auth)), \
                    patch('desktop.messagebox.showerror') as error:
                auth.export_button.invoke()
                error.assert_called_once()
                self.assertIn(
                    'Authentication log file changed since review',
                    error.call_args.args[1])
            self.assertFalse(changed_auth.exists())
            changed_firewall = folder / 'changed-firewall.json'
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(changed_firewall)), \
                    patch('desktop.messagebox.showerror') as error:
                firewall.export_button.invoke()
                error.assert_called_once()
                self.assertIn(
                    'Firewall log file changed since review',
                    error.call_args.args[1])
            self.assertFalse(changed_firewall.exists())
            changed_firewall_comparison = folder / 'changed-firewall-comparison.json'
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(changed_firewall_comparison)), \
                    patch('desktop.messagebox.showerror') as error:
                firewall_comparison.export_button.invoke()
                error.assert_called_once()
                self.assertIn(
                    'Current firewall log changed since review',
                    error.call_args.args[1])
            self.assertFalse(changed_firewall_comparison.exists())
            changed_auth_comparison = folder / 'changed-auth-comparison.json'
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(changed_auth_comparison)), \
                    patch('desktop.messagebox.showerror') as error:
                auth_comparison.export_button.invoke()
                error.assert_called_once()
                self.assertIn(
                    'Current authentication log changed since review',
                    error.call_args.args[1])
            self.assertFalse(changed_auth_comparison.exists())
            changed_access_comparison = folder / 'changed-access-comparison.json'
            with patch('desktop.filedialog.asksaveasfilename',
                       return_value=str(changed_access_comparison)), \
                    patch('desktop.messagebox.showerror') as error:
                access_comparison.export_button.invoke()
                error.assert_called_once()
                self.assertIn(
                    'Current access log changed since review',
                    error.call_args.args[1])
            self.assertFalse(changed_access_comparison.exists())
            generate.assert_not_called()

    def test_png_preview(self):
        import desktop
        from test_images import png
        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as generate:
            view = desktop.Review(root, Path(tmp))
            sample = Path(tmp) / 'sample.png'
            sample.write_bytes(png())
            with patch('desktop.filedialog.askopenfilename', return_value=str(sample)):
                view.image()
            self.assertEqual(view.thumbnail.width(), 1)
            self.assertIn('sha256', view.output.get('1.0', 'end'))
            self.assertEqual(view.ids, [])
            view.history()
            self.assertIsNone(view.thumbnail)
            generate.assert_not_called()

    def test_history_pages_and_consent(self):
        import desktop
        import json
        import sqlite3
        from contextlib import closing

        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as generate:
            home = Path(tmp)
            view = desktop.Review(root, home)
            with closing(sqlite3.connect(home / 'memory.sqlite3')) as db, db:
                db.executemany('INSERT INTO runs(plan_id,model,response) VALUES (1,?,?)',
                               [('demo', f'answer {i}') for i in range(1, 28)])
            history = view.history()
            root.update()
            self.assertEqual(len(history.table.get_children()), 25)
            self.assertTrue(history.save.instate(['disabled']))
            history.table.selection_set('27', '26')
            root.update()
            self.assertTrue(history.save.instate(['!disabled']))
            history.include.set(True)
            history.older.invoke()
            root.update()
            self.assertEqual(history.table.get_children(), ('2', '1'))
            self.assertTrue(history.older.instate(['disabled']))
            self.assertFalse(history.table.selection())
            self.assertFalse(history.include.get())
            history.table.selection_set('1')
            root.update()
            metadata = home / 'metadata.json'
            history.checksum.set(True)
            with patch('desktop.filedialog.asksaveasfilename', return_value=str(metadata)):
                history.save.invoke()
            rows = json.loads(metadata.read_text('utf8'))
            self.assertEqual([row['id'] for row in rows], [1])
            self.assertNotIn('response', rows[0])
            self.assertTrue(Path(str(metadata) + '.sha256').is_file())
            with patch('desktop.filedialog.askopenfilename', return_value=str(metadata)):
                view.verify_export()
            self.assertEqual(view.output.get('1.0', 'end').strip(), 'Export checksum verified')
            history.include.set(True)
            with patch('desktop.messagebox.askyesno', return_value=False), \
                    patch('desktop.filedialog.asksaveasfilename') as dialog:
                history.export()
                dialog.assert_not_called()
            self.assertFalse(history.include.get())
            history.include.set(True)
            answers = home / 'answers.json'
            with patch('desktop.messagebox.askyesno', return_value=True), \
                    patch('desktop.filedialog.asksaveasfilename', return_value=str(answers)):
                history.export()
            self.assertEqual(json.loads(answers.read_text('utf8'))[0]['response'], 'answer 1')
            self.assertFalse(history.include.get())
            history.newer.invoke()
            root.update()
            self.assertEqual(history.table.get_children()[0], '27')
            self.assertTrue(history.newer.instate(['disabled']))
            history.kind.set('vision')
            history.filter.event_generate('<<ComboboxSelected>>')
            root.update()
            self.assertEqual(history.table.get_children(), ())
            self.assertIn('0 runs', history.status.cget('text'))
            history.kind.set('plan')
            history.filter.event_generate('<<ComboboxSelected>>')
            root.update()
            self.assertEqual(len(history.table.get_children()), 25)
            generate.assert_not_called()

    def test_clear_only_confirmed_saved_answers(self):
        import desktop
        import json
        import sqlite3
        from contextlib import closing

        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as generate:
            home = Path(tmp)
            view = desktop.Review(root, home)
            with closing(sqlite3.connect(home / 'memory.sqlite3')) as db, db:
                db.executemany("INSERT INTO runs(plan_id,model,response) VALUES (1,'demo',?)",
                               [('first',), (None,), ('third',)])
            window = view.history()
            self.assertTrue(window.clear.instate(['disabled']))

            def answers():
                rows = json.loads(view.command('export', '1', '2', '3', '--include-response'))
                return [row['response'] for row in rows]

            window.table.selection_set('1', '2')
            root.update()
            window.include.set(True)
            with patch('desktop.messagebox.askyesno', return_value=False) as ask:
                window.clear.invoke()
                self.assertIn('runs 1?', ask.call_args.args[1])
                self.assertNotIn('first', ask.call_args.args[1])
                self.assertEqual(ask.call_args.kwargs['default'], 'no')
                self.assertFalse(window.include.get())
                self.assertEqual(answers(), ['first', None, 'third'])
                ask.return_value = True
                window.clear.invoke()
                root.update()
                self.assertEqual(answers(), [None, None, 'third'])
                self.assertTrue(window.clear.instate(['disabled']))
                window.table.selection_set('1', '2')
                root.update()
                window.clear.invoke()
                self.assertEqual(ask.call_count, 2)
                self.assertEqual(len(window.table.get_children()), 3)
            generate.assert_not_called()

    def test_offline_question_uses_displayed_snapshot(self):
        import desktop
        import json
        from test_images import png

        root = desktop.tk.Tk()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as tmp, patch('odis.generate') as generate:
            home = Path(tmp)
            view = desktop.Review(root, home)
            self.assertTrue(view.vision.instate(['disabled']))
            sample = home / 'sample.png'
            sample.write_bytes(png())
            with patch('desktop.filedialog.askopenfilename', return_value=str(sample)):
                view.image()
            self.assertTrue(view.vision.instate(['!disabled']))
            view.adapter.set('openai-local')
            view.adapter.event_generate('<<ComboboxSelected>>')
            root.update()
            self.assertTrue(view.vision.instate(['!disabled']))
            with patch('desktop.messagebox.showerror') as error:
                view.vision.invoke()
                error.assert_called_once()
            view.model.insert(0, 'demo')
            question = 'Какой цвет?'
            expected = json.loads(view.command(
                'vision', str(sample), question, '--model', 'demo',
                '--adapter', 'openai-local'))
            sample.write_bytes(png(rows=b'\0\0\0\0'))
            with patch('desktop.simpledialog.askstring', return_value=question):
                view.vision.invoke()
            output = view.output.get('1.0', 'end')
            self.assertEqual(json.loads(output), expected)
            self.assertIsNotNone(view.thumbnail)
            with patch('desktop.simpledialog.askstring', return_value=None):
                view.vision.invoke()
            self.assertEqual(view.output.get('1.0', 'end'), output)
            self.assertNotIn('vision', view.command('audit'))
            self.assertEqual(json.loads(view.command('history')), [])
            view.refresh()
            self.assertIsNone(view.snapshot)
            self.assertTrue(view.vision.instate(['disabled']))
            generate.assert_not_called()
