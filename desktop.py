"""ODIS desktop review. The UI never starts inference."""
import argparse
import os
import contextlib
import io
import json
import sqlite3
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from tkinter.scrolledtext import ScrolledText

import odis
from modules import adapters, logs, watch
from modules.ollama import check_model


class HistoryWindow(tk.Toplevel):
    """Run selection with separate consent for export and answer removal."""

    PAGE_SIZE = 25

    def __init__(self, parent, command, rows):
        super().__init__(parent)
        self.title('ODIS · Recorded runs')
        self.minsize(760, 360)
        self.command = command
        self.cursors = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        nav = ttk.Frame(self, padding=10)
        nav.grid(row=0, columnspan=2, sticky='ew')
        self.newer = ttk.Button(nav, text='Newer', command=self.previous)
        self.newer.pack(side='left')
        self.older = ttk.Button(nav, text='Older', command=self.next_page)
        self.older.pack(side='left', padx=6)
        ttk.Label(nav, text='Type').pack(side='left', padx=(12, 4))
        self.kind = tk.StringVar(self, 'all')
        self.filter = ttk.Combobox(nav, textvariable=self.kind, state='readonly', width=8,
                                   values=('all', 'plan', 'vision'))
        self.filter.pack(side='left')
        self.filter.bind('<<ComboboxSelected>>', self.filter_changed)
        self.status = ttk.Label(nav)
        self.status.pack(side='right')
        self.table = ttk.Treeview(self, columns=('id', 'kind', 'adapter', 'plan', 'model', 'utc'),
                                  show='headings', selectmode='extended', height=14)
        for key, label, width in [('id', 'Run', 60), ('kind', 'Type', 70),
                                  ('adapter', 'Adapter', 100), ('plan', 'Plan', 60),
                                  ('model', 'Model', 180), ('utc', 'UTC', 170)]:
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=60)
        self.table.grid(row=1, column=0, sticky='nsew', padx=(10, 0))
        scroll = ttk.Scrollbar(self, orient='vertical', command=self.table.yview)
        scroll.grid(row=1, column=1, sticky='ns', padx=(0, 10))
        self.table.configure(yscrollcommand=scroll.set)
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=2, columnspan=2, sticky='ew')
        self.include = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Include saved answers in plaintext',
                        variable=self.include).pack(side='left')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left', padx=12)
        self.save = ttk.Button(actions, text='Export selection…', command=self.export)
        self.save.pack(side='right')
        self.clear = ttk.Button(actions, text='Clear answers…', command=self.clear_answers)
        self.clear.pack(side='right', padx=8)
        self.table.bind('<<TreeviewSelect>>', self.selection_changed)
        self.render(rows)

    def selection_changed(self, event=None):
        self.include.set(False)
        state = 'normal' if self.table.selection() else 'disabled'
        self.save.configure(state=state)
        self.clear.configure(state=state)

    def clear_answers(self):
        ids = self.table.selection()
        self.include.set(False)
        if not ids:
            return
        preview = self.command('clear-responses', *ids)
        if not preview:
            return
        affected = [str(key) for key in json.loads(preview)['run_ids']]
        if not affected:
            self.status.configure(text='No saved answers in selection.')
            return
        if not messagebox.askyesno('Clear saved answers?',
                                   'Remove answers from runs ' + ', '.join(affected) +
                                   '? Run metadata and existing exports will remain. '
                                   'This cannot be undone.', parent=self, default='no'):
            return
        result = self.command('clear-responses', *affected, '--confirm')
        if result:
            count = len(json.loads(result)['run_ids'])
            self.status.configure(text=f'Answers cleared: {count}')
            self.table.selection_remove(*ids)

    def render(self, rows):
        self.table.delete(*self.table.get_children())
        self.page = rows[:self.PAGE_SIZE]
        for row in self.page:
            self.table.insert('', 'end', iid=str(row['id']),
                              values=(row['id'], row['kind'], row['adapter'], row['plan_id'] or '—',
                                      row['model'], row['created_utc']))
        self.table.yview_moveto(0)
        self.newer.configure(state='normal' if self.cursors else 'disabled')
        self.older.configure(state='normal' if len(rows) > self.PAGE_SIZE else 'disabled')
        self.status.configure(text=f'Page {len(self.cursors) + 1} · {len(self.page)} runs')
        self.selection_changed()

    def fetch(self, before=None):
        args = ['history', '--limit', str(self.PAGE_SIZE + 1)]
        if before is not None:
            args.extend(('--before', str(before)))
        if self.kind.get() != 'all':
            args.extend(('--kind', self.kind.get()))
        data = self.command(*args)
        return json.loads(data) if data else []

    def filter_changed(self, event=None):
        self.cursors.clear()
        self.render(self.fetch())

    def next_page(self):
        rows = self.fetch(self.page[-1]['id'])
        if rows:
            self.cursors.append(self.page[0]['id'] + 1)
            self.render(rows)

    def previous(self):
        rows = self.fetch(self.cursors[-1])
        if rows:
            self.cursors.pop()
            self.render(rows)

    def export(self):
        ids = self.table.selection()
        if not ids:
            return
        extra = []
        if self.include.get():
            self.include.set(False)
            if not messagebox.askyesno('Include saved answers?',
                                       'Answers may quote notes. Save plaintext for runs ' +
                                       ', '.join(ids) + '?', parent=self, default='no'):
                return
            extra.append('--include-response')
        if self.checksum.get():
            extra.append('--checksum')
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json', filetypes=[('JSON', '*.json')])
        if path:
            result = self.command('export', *ids, *extra, '--output', path)
            if result:
                self.status.configure(text=result)


class HeartbeatGapWindow(tk.Toplevel):
    """Read-only, manually paged heartbeat gaps for one asset."""

    PAGE_SIZE = 25

    def __init__(self, parent, command, asset_id, threshold, rows):
        super().__init__(parent)
        self.title(f'ODIS · Asset {asset_id} heartbeat gaps')
        self.minsize(760, 320)
        self.command = command
        self.asset_id = asset_id
        self.threshold = threshold
        self.cursors = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        nav = ttk.Frame(self, padding=10)
        nav.grid(row=0, columnspan=2, sticky='ew')
        self.newer = ttk.Button(nav, text='Newer', command=self.previous)
        self.newer.pack(side='left')
        self.older = ttk.Button(nav, text='Older', command=self.next_page)
        self.older.pack(side='left', padx=6)
        self.status = ttk.Label(nav)
        self.status.pack(side='right')
        columns = ('from', 'from_utc', 'to', 'to_utc', 'seconds')
        self.table = ttk.Treeview(self, columns=columns, show='headings',
                                  selectmode='browse', height=12)
        for key, label, width in [('from', 'From event', 80),
                                  ('from_utc', 'From UTC', 165),
                                  ('to', 'To event', 80),
                                  ('to_utc', 'To UTC', 165),
                                  ('seconds', 'Gap seconds', 95)]:
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=60)
        self.table.grid(row=1, column=0, sticky='nsew', padx=(10, 0), pady=(0, 10))
        scroll = ttk.Scrollbar(self, orient='vertical', command=self.table.yview)
        scroll.grid(row=1, column=1, sticky='ns', padx=(0, 10), pady=(0, 10))
        self.table.configure(yscrollcommand=scroll.set)
        actions = ttk.Frame(self, padding=(10, 0, 10, 10))
        actions.grid(row=2, columnspan=2, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.export_button = ttk.Button(actions, text='Export full gap report…',
                                        command=self.export)
        self.export_button.pack(side='right')
        self.render(rows)

    def fetch(self, before=None):
        args = ['asset-gaps', str(self.asset_id), '--longer-than', str(self.threshold),
                '--limit', str(self.PAGE_SIZE + 1)]
        if before is not None:
            args.extend(('--before', str(before)))
        data = self.command(*args)
        return json.loads(data) if data is not None else None

    def render(self, rows):
        self.table.delete(*self.table.get_children())
        self.page = rows[:self.PAGE_SIZE]
        for row in self.page:
            self.table.insert('', 'end', iid=str(row['to_id']),
                              values=(row['from_id'], row['from_utc'], row['to_id'],
                                      row['to_utc'], row['gap_seconds']))
        self.table.yview_moveto(0)
        self.newer.configure(state='normal' if self.cursors else 'disabled')
        self.older.configure(state='normal' if len(rows) > self.PAGE_SIZE else 'disabled')
        self.status.configure(text=(f'Asset {self.asset_id} · Over {self.threshold}s · '
                                    f'Page {len(self.cursors) + 1} · {len(self.page)} gaps'))

    def next_page(self):
        if not self.page:
            return
        rows = self.fetch(self.page[-1]['to_id'])
        if rows:
            self.cursors.append(self.page[0]['to_id'] + 1)
            self.render(rows)

    def previous(self):
        if not self.cursors:
            return
        rows = self.fetch(self.cursors[-1])
        if rows is not None:
            self.cursors.pop()
            self.render(rows)

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json',
                                            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command('asset-gap-export', str(self.asset_id), '--output', path,
                              '--longer-than', str(self.threshold), *extra)
        if result:
            self.status.configure(text=result)


class HeartbeatHistoryWindow(tk.Toplevel):
    """Read-only, manually paged heartbeat metadata for one asset."""

    PAGE_SIZE = 25

    def __init__(self, parent, command, asset_id, rows):
        super().__init__(parent)
        self.title(f'ODIS · Asset {asset_id} heartbeats')
        self.minsize(900, 360)
        self.command = command
        self.asset_id = asset_id
        self.cursors = []
        self.loaded_summary_threshold = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        nav = ttk.Frame(self, padding=10)
        nav.grid(row=0, columnspan=2, sticky='ew')
        self.newer = ttk.Button(nav, text='Newer', command=self.previous)
        self.newer.pack(side='left')
        self.older = ttk.Button(nav, text='Older', command=self.next_page)
        self.older.pack(side='left', padx=6)
        self.status = ttk.Label(nav)
        self.status.pack(side='right')
        self.table = ttk.Treeview(self, columns=('id', 'utc'), show='headings',
                                  selectmode='browse', height=12)
        self.table.heading('id', text='Event')
        self.table.column('id', width=90, minwidth=60)
        self.table.heading('utc', text='Received UTC')
        self.table.column('utc', width=260, minwidth=160)
        self.table.grid(row=1, column=0, sticky='nsew', padx=(10, 0), pady=(0, 10))
        scroll = ttk.Scrollbar(self, orient='vertical', command=self.table.yview)
        scroll.grid(row=1, column=1, sticky='ns', padx=(0, 10), pady=(0, 10))
        self.table.configure(yscrollcommand=scroll.set)
        actions = ttk.Frame(self, padding=(10, 0, 10, 10))
        actions.grid(row=2, columnspan=2, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        ttk.Label(actions, text='Gap over (seconds)').pack(side='left', padx=(14, 4))
        self.gap_threshold = tk.StringVar(self, '300')
        self.gap_seconds = ttk.Spinbox(actions, from_=1, to=86400, width=8,
                                       textvariable=self.gap_threshold)
        self.gap_seconds.pack(side='left')
        self.gaps_button = ttk.Button(actions, text='Review gaps…', command=self.open_gaps)
        self.gaps_button.pack(side='left', padx=6)
        self.summary_button = ttk.Button(actions, text='Refresh summary',
                                         command=self.refresh_summary)
        self.summary_button.pack(side='left')
        self.summary_export_button = ttk.Button(actions, text='Export summary…',
                                                command=self.export_summary)
        self.summary_export_button.pack(side='left', padx=6)
        self.export_button = ttk.Button(actions, text='Export full timeline…',
                                        command=self.export)
        self.export_button.pack(side='right')
        self.summary = ttk.Label(self, padding=(10, 0, 10, 10),
                                 text='Coverage summary not loaded')
        self.summary.grid(row=3, columnspan=2, sticky='w')
        self.render(rows)

    def fetch(self, before=None):
        args = ['asset-heartbeats', str(self.asset_id), '--limit', str(self.PAGE_SIZE + 1)]
        if before is not None:
            args.extend(('--before', str(before)))
        data = self.command(*args)
        return json.loads(data) if data is not None else None

    def render(self, rows):
        self.table.delete(*self.table.get_children())
        self.page = rows[:self.PAGE_SIZE]
        for row in self.page:
            self.table.insert('', 'end', iid=str(row['id']),
                              values=(row['id'], row['received_utc']))
        self.table.yview_moveto(0)
        self.newer.configure(state='normal' if self.cursors else 'disabled')
        self.older.configure(state='normal' if len(rows) > self.PAGE_SIZE else 'disabled')
        self.status.configure(text=(f'Asset {self.asset_id} · Page {len(self.cursors) + 1} '
                                    f'· {len(self.page)} events'))

    def next_page(self):
        if not self.page:
            return
        rows = self.fetch(self.page[-1]['id'])
        if rows:
            self.cursors.append(self.page[0]['id'] + 1)
            self.render(rows)

    def previous(self):
        if not self.cursors:
            return
        rows = self.fetch(self.cursors[-1])
        if rows is not None:
            self.cursors.pop()
            self.render(rows)

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json',
                                            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command('asset-heartbeat-export', str(self.asset_id),
                              '--output', path, *extra)
        if result:
            self.status.configure(text=result)

    def open_gaps(self):
        threshold = self._gap_threshold()
        if threshold is None:
            return None
        result = self.command('asset-gaps', str(self.asset_id), '--longer-than',
                              str(threshold), '--limit', str(HeartbeatGapWindow.PAGE_SIZE + 1))
        if result is None:
            return None
        return HeartbeatGapWindow(self, self.command, self.asset_id, threshold,
                                  json.loads(result))

    def _gap_threshold(self):
        try:
            threshold = int(self.gap_threshold.get())
            if not 1 <= threshold <= 86400:
                raise ValueError
        except ValueError:
            messagebox.showerror('ODIS', 'Use a gap threshold of 1–86400 seconds', parent=self)
            return None
        return threshold

    def refresh_summary(self):
        threshold = self._gap_threshold()
        if threshold is None:
            return None
        result = self.command('asset-heartbeat-summary', str(self.asset_id),
                              '--longer-than', str(threshold))
        if result is None:
            return None
        row = json.loads(result)
        longest = '—' if row['longest_gap_seconds'] is None else f"{row['longest_gap_seconds']}s"
        first = row['first_received_utc'] or '—'
        latest = row['last_received_utc'] or '—'
        self.summary.configure(
            text=(f"Coverage · {row['heartbeat_count']} events · {row['gap_count']} gaps over "
                  f"{threshold}s · longest {longest} · first {first} · latest {latest}"))
        self.loaded_summary_threshold = threshold
        return row

    def export_summary(self):
        threshold = self._gap_threshold()
        if threshold is None:
            return
        if threshold != self.loaded_summary_threshold:
            messagebox.showerror(
                'ODIS', 'Refresh summary after changing the threshold before export', parent=self)
            return
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json',
                                            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command('asset-heartbeat-summary-export', str(self.asset_id),
                              '--output', path, '--longer-than', str(threshold), *extra)
        if result:
            self.status.configure(text=result)


class AssetsWindow(tk.Toplevel):
    """Local review and explicit export of heartbeat-derived asset state."""

    def __init__(self, parent, command):
        super().__init__(parent)
        self.title('ODIS · Local assets')
        self.minsize(920, 320)
        self.command = command
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        controls = ttk.Frame(self, padding=10)
        controls.grid(row=0, sticky='ew')
        ttk.Label(controls, text='Stale after (seconds)').pack(side='left')
        self.threshold = tk.StringVar(self, '300')
        self.seconds = ttk.Spinbox(controls, from_=1, to=86400, width=8,
                                   textvariable=self.threshold)
        self.seconds.pack(side='left', padx=6)
        ttk.Label(controls, text='State').pack(side='left', padx=(8, 4))
        self.state = tk.StringVar(self, 'all')
        self.filter = ttk.Combobox(controls, state='readonly', width=7,
                                   textvariable=self.state,
                                   values=('all', 'online', 'stale', 'never'))
        self.filter.pack(side='left')
        self.filter.bind('<<ComboboxSelected>>', self.render)
        ttk.Button(controls, text='Refresh', command=self.refresh).pack(side='left')
        self.status = ttk.Label(controls)
        self.status.pack(side='right')
        self.table = ttk.Treeview(self, columns=('id', 'name', 'seen', 'state'),
                                  show='headings', selectmode='browse', height=12)
        for key, label, width in [('id', 'Asset', 70), ('name', 'Name', 220),
                                  ('seen', 'Last heartbeat UTC', 190),
                                  ('state', 'State', 90)]:
            self.table.heading(key, text=label)
            self.table.column(key, width=width, minwidth=60)
        self.table.grid(row=1, column=0, sticky='nsew', padx=(10, 0), pady=(0, 10))
        scroll = ttk.Scrollbar(self, orient='vertical', command=self.table.yview)
        scroll.grid(row=1, column=1, sticky='ns', padx=(0, 10), pady=(0, 10))
        self.table.configure(yscrollcommand=scroll.set)
        actions = ttk.Frame(self, padding=(10, 0, 10, 10))
        actions.grid(row=2, columnspan=2, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.export_button = ttk.Button(actions, text='Export full snapshot…',
                                        command=self.export)
        self.export_button.pack(side='right')
        self.summary_export_button = ttk.Button(actions, text='Export summary…',
                                                command=self.export_summary)
        self.summary_export_button.pack(side='right', padx=8)
        self.attention_export_button = ttk.Button(actions, text='Export attention…',
                                                  command=self.export_attention)
        self.attention_export_button.pack(side='right')
        self.history_button = ttk.Button(actions, text='Heartbeat history…',
                                         command=self.open_history)
        self.history_button.pack(side='right', padx=8)
        self.table.bind('<<TreeviewSelect>>', self.selection_changed)
        self.rows = []
        self.loaded_threshold = None
        self.refresh()

    def selection_changed(self, event=None):
        state = 'normal' if self.table.selection() else 'disabled'
        self.history_button.configure(state=state)

    def _seconds(self):
        try:
            seconds = int(self.threshold.get())
            if not 1 <= seconds <= 86400:
                raise ValueError
        except ValueError:
            messagebox.showerror('ODIS', 'Use a stale threshold of 1–86400 seconds', parent=self)
            return None
        return seconds

    def refresh(self):
        seconds = self._seconds()
        if seconds is None:
            return
        result = self.command('assets', '--stale-after', str(seconds))
        if result is None:
            return
        self.rows = json.loads(result)
        self.loaded_threshold = seconds
        self.render()

    def export(self):
        seconds = self._seconds()
        if seconds is None:
            return
        if seconds != self.loaded_threshold:
            messagebox.showerror('ODIS',
                                 'Refresh after changing the threshold before export',
                                 parent=self)
            return
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json',
                                            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command('asset-export', '--output', path, '--stale-after', str(seconds),
                              *extra)
        if result:
            self.status.configure(text=result)

    def export_summary(self):
        seconds = self._seconds()
        if seconds is None:
            return
        if seconds != self.loaded_threshold:
            messagebox.showerror('ODIS',
                                 'Refresh after changing the threshold before export',
                                 parent=self)
            return
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json',
                                            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command('asset-summary-export', '--output', path,
                              '--stale-after', str(seconds), *extra)
        if result:
            self.status.configure(text=result)

    def export_attention(self):
        seconds = self._seconds()
        if seconds is None:
            return
        if seconds != self.loaded_threshold:
            messagebox.showerror('ODIS',
                                 'Refresh after changing the threshold before export',
                                 parent=self)
            return
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json',
                                            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command('asset-attention-export', '--output', path,
                              '--stale-after', str(seconds), *extra)
        if result:
            self.status.configure(text=result)

    def open_history(self):
        selected = self.table.selection()
        if not selected:
            return None
        asset_id = int(selected[0])
        result = self.command('asset-heartbeats', str(asset_id), '--limit',
                              str(HeartbeatHistoryWindow.PAGE_SIZE + 1))
        if result is None:
            return None
        return HeartbeatHistoryWindow(self, self.command, asset_id, json.loads(result))

    def render(self, event=None):
        selected = self.rows
        if self.state.get() != 'all':
            selected = [row for row in self.rows if row['state'] == self.state.get()]
        self.table.delete(*self.table.get_children())
        for row in selected:
            self.table.insert('', 'end', iid=str(row['id']),
                              values=(row['id'], row['name'], row['last_seen_utc'] or '—',
                                      row['state']))
        counts = {state: sum(row['state'] == state for row in self.rows)
                  for state in ('online', 'stale', 'never')}
        self.status.configure(text=(f'{len(selected)}/{len(self.rows)} shown · '
                                    f"{counts['online']} online · {counts['stale']} stale · "
                                    f"{counts['never']} never"))
        self.selection_changed()


class LogComparisonWindow(tk.Toplevel):
    """Review and digest-bound export of content-free log deltas."""

    def __init__(self, parent, command, baseline, current, report):
        super().__init__(parent)
        self.title('ODIS · Offline log comparison')
        self.minsize(600, 380)
        self.command = command
        self.baseline = baseline
        self.current = current
        self.report = report
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.details = ScrolledText(self, wrap='word', padx=12, pady=12,
                                    relief='flat', bg='#152237', fg='#e3efff')
        self.details.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        self.details.insert('1.0', json.dumps(report, indent=2))
        self.details.configure(state='disabled')
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=1, column=0, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.status = ttk.Label(actions)
        self.status.pack(side='left', padx=12)
        self.export_button = ttk.Button(actions, text='Export reviewed comparison…',
                                        command=self.export)
        self.export_button.pack(side='right')

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json',
                                            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command(
            'log-compare-export', self.baseline, self.current, '--output', path,
            '--expect-baseline-sha256', self.report['baseline_sha256'],
            '--expect-current-sha256', self.report['current_sha256'], *extra)
        if result:
            self.status.configure(text=result)


class AccessLogSummaryWindow(tk.Toplevel):
    """Review and digest-bound export of HTTP status-class counts."""

    def __init__(self, parent, command, source, summary):
        super().__init__(parent)
        self.title('ODIS · HTTP access log summary')
        self.minsize(760, 350)
        self.command = command
        self.source = source
        self.summary_data = summary
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.details = ScrolledText(self, wrap='word', padx=12, pady=12,
                                    relief='flat', bg='#152237', fg='#e3efff')
        self.details.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        self.details.insert('1.0', json.dumps(summary, indent=2))
        self.details.configure(state='disabled')
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=1, column=0, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.status = ttk.Label(actions)
        self.status.pack(side='left', padx=12)
        self.export_button = ttk.Button(actions, text='Export reviewed access summary…',
                                        command=self.export)
        self.export_button.pack(side='right')
        self.compare_button = ttk.Button(actions, text='Compare to access baseline…',
                                         command=self.compare)
        self.compare_button.pack(side='right', padx=8)

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json',
                                            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command(
            'access-log-summary-export', self.source, '--output', path,
            '--expect-sha256', self.summary_data['sha256'], *extra)
        if result:
            self.status.configure(text=result)

    def compare(self):
        baseline = filedialog.askopenfilename(
            parent=self, title='Choose baseline HTTP access log',
            filetypes=[('Log files', '*.log *.txt *.gz *.gzip'),
                       ('All files', '*')])
        if not baseline:
            return None
        result = self.command('access-log-compare', baseline, self.source)
        if result is None:
            return None
        return AccessLogComparisonWindow(
            self, self.command, baseline, self.source, json.loads(result))


class AccessLogComparisonWindow(tk.Toplevel):
    """Review and digest-bound export of HTTP response-class deltas."""

    def __init__(self, parent, command, baseline, current, report):
        super().__init__(parent)
        self.title('ODIS · HTTP access log comparison')
        self.minsize(620, 380)
        self.command = command
        self.baseline = baseline
        self.current = current
        self.report = report
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.details = ScrolledText(self, wrap='word', padx=12, pady=12,
                                    relief='flat', bg='#152237', fg='#e3efff')
        self.details.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        self.details.insert('1.0', json.dumps(report, indent=2))
        self.details.configure(state='disabled')
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=1, column=0, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.status = ttk.Label(actions)
        self.status.pack(side='left', padx=12)
        self.export_button = ttk.Button(
            actions, text='Export reviewed access comparison…',
            command=self.export)
        self.export_button.pack(side='right')

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self, title='Choose a new file', defaultextension='.json',
            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command(
            'access-log-compare-export', self.baseline, self.current,
            '--output', path,
            '--expect-baseline-sha256', self.report['baseline_sha256'],
            '--expect-current-sha256', self.report['current_sha256'], *extra)
        if result:
            self.status.configure(text=result)


class AuthLogSummaryWindow(tk.Toplevel):
    """Review and digest-bound export of authentication outcome counts."""

    def __init__(self, parent, command, source, summary):
        super().__init__(parent)
        self.title('ODIS · Authentication log summary')
        self.minsize(820, 350)
        self.command = command
        self.source = source
        self.summary_data = summary
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.details = ScrolledText(self, wrap='word', padx=12, pady=12,
                                    relief='flat', bg='#152237', fg='#e3efff')
        self.details.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        self.details.insert('1.0', json.dumps(summary, indent=2))
        self.details.configure(state='disabled')
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=1, column=0, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.status = ttk.Label(actions)
        self.status.pack(side='left', padx=12)
        self.export_button = ttk.Button(
            actions, text='Export reviewed authentication summary…',
            command=self.export)
        self.export_button.pack(side='right')
        self.compare_button = ttk.Button(
            actions, text='Compare to authentication baseline…',
            command=self.compare)
        self.compare_button.pack(side='right', padx=8)

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self, title='Choose a new file', defaultextension='.json',
            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command(
            'auth-log-summary-export', self.source, '--output', path,
            '--expect-sha256', self.summary_data['sha256'], *extra)
        if result:
            self.status.configure(text=result)

    def compare(self):
        baseline = filedialog.askopenfilename(
            parent=self, title='Choose baseline authentication log',
            filetypes=[('Log files', '*.log *.txt *.gz *.gzip'),
                       ('All files', '*')])
        if not baseline:
            return None
        result = self.command('auth-log-compare', baseline, self.source)
        if result is None:
            return None
        return AuthLogComparisonWindow(
            self, self.command, baseline, self.source, json.loads(result))


class AuthLogComparisonWindow(tk.Toplevel):
    """Review and digest-bound export of authentication outcome deltas."""

    def __init__(self, parent, command, baseline, current, report):
        super().__init__(parent)
        self.title('ODIS · Authentication log comparison')
        self.minsize(650, 380)
        self.command = command
        self.baseline = baseline
        self.current = current
        self.report = report
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.details = ScrolledText(self, wrap='word', padx=12, pady=12,
                                    relief='flat', bg='#152237', fg='#e3efff')
        self.details.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        self.details.insert('1.0', json.dumps(report, indent=2))
        self.details.configure(state='disabled')
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=1, column=0, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.status = ttk.Label(actions)
        self.status.pack(side='left', padx=12)
        self.export_button = ttk.Button(
            actions, text='Export reviewed authentication comparison…',
            command=self.export)
        self.export_button.pack(side='right')

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self, title='Choose a new file', defaultextension='.json',
            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command(
            'auth-log-compare-export', self.baseline, self.current,
            '--output', path,
            '--expect-baseline-sha256', self.report['baseline_sha256'],
            '--expect-current-sha256', self.report['current_sha256'], *extra)
        if result:
            self.status.configure(text=result)


class FirewallLogSummaryWindow(tk.Toplevel):
    """Review and digest-bound export of content-free UFW action counts."""

    def __init__(self, parent, command, source, summary):
        super().__init__(parent)
        self.title('ODIS · UFW firewall log summary')
        self.minsize(820, 350)
        self.command = command
        self.source = source
        self.summary_data = summary
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.details = ScrolledText(self, wrap='word', padx=12, pady=12,
                                    relief='flat', bg='#152237', fg='#e3efff')
        self.details.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        self.details.insert('1.0', json.dumps(summary, indent=2))
        self.details.configure(state='disabled')
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=1, column=0, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.status = ttk.Label(actions)
        self.status.pack(side='left', padx=12)
        self.export_button = ttk.Button(
            actions, text='Export reviewed firewall summary…',
            command=self.export)
        self.export_button.pack(side='right')
        self.compare_button = ttk.Button(
            actions, text='Compare to UFW baseline…', command=self.compare)
        self.compare_button.pack(side='right', padx=8)

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self, title='Choose a new file', defaultextension='.json',
            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command(
            'firewall-log-summary-export', self.source, '--output', path,
            '--expect-sha256', self.summary_data['sha256'], *extra)
        if result:
            self.status.configure(text=result)

    def compare(self):
        baseline = filedialog.askopenfilename(
            parent=self, title='Choose baseline UFW log',
            filetypes=[('Log files', '*.log *.txt *.gz *.gzip'),
                       ('All files', '*')])
        if not baseline:
            return None
        result = self.command('firewall-log-compare', baseline, self.source)
        if result is None:
            return None
        return FirewallLogComparisonWindow(
            self, self.command, baseline, self.source, json.loads(result))


class FirewallLogComparisonWindow(tk.Toplevel):
    """Review and digest-bound export of content-free UFW action deltas."""

    def __init__(self, parent, command, baseline, current, report):
        super().__init__(parent)
        self.title('ODIS · UFW firewall log comparison')
        self.minsize(650, 380)
        self.command = command
        self.baseline = baseline
        self.current = current
        self.report = report
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.details = ScrolledText(self, wrap='word', padx=12, pady=12,
                                    relief='flat', bg='#152237', fg='#e3efff')
        self.details.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        self.details.insert('1.0', json.dumps(report, indent=2))
        self.details.configure(state='disabled')
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=1, column=0, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.status = ttk.Label(actions)
        self.status.pack(side='left', padx=12)
        self.export_button = ttk.Button(
            actions, text='Export reviewed firewall comparison…',
            command=self.export)
        self.export_button.pack(side='right')

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self, title='Choose a new file', defaultextension='.json',
            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command(
            'firewall-log-compare-export', self.baseline, self.current,
            '--output', path,
            '--expect-baseline-sha256', self.report['baseline_sha256'],
            '--expect-current-sha256', self.report['current_sha256'], *extra)
        if result:
            self.status.configure(text=result)


class LogSummaryWindow(tk.Toplevel):
    """Explicit review and digest-bound export of a content-free log summary."""

    def __init__(self, parent, command, source, summary):
        super().__init__(parent)
        self.title('ODIS · Offline log summary')
        self.minsize(1240, 350)
        self.command = command
        self.source = source
        self.summary_data = summary
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.details = ScrolledText(self, wrap='word', padx=12, pady=12,
                                    relief='flat', bg='#152237', fg='#e3efff')
        self.details.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        self.details.insert('1.0', json.dumps(summary, indent=2))
        self.details.configure(state='disabled')
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=1, column=0, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.status = ttk.Label(actions)
        self.status.pack(side='left', padx=12)
        self.export_button = ttk.Button(actions, text='Export reviewed summary…',
                                        command=self.export)
        self.export_button.pack(side='right')
        self.compare_button = ttk.Button(actions, text='Compare to baseline…',
                                         command=self.compare)
        self.compare_button.pack(side='right', padx=8)
        self.access_button = ttk.Button(actions, text='HTTP status summary…',
                                        command=self.access_summary)
        self.access_button.pack(side='right')
        self.auth_button = ttk.Button(actions, text='Authentication summary…',
                                      command=self.auth_summary)
        self.auth_button.pack(side='right', padx=8)
        self.firewall_button = ttk.Button(actions, text='UFW summary…',
                                          command=self.firewall_summary)
        self.firewall_button.pack(side='right')

    def export(self):
        path = filedialog.asksaveasfilename(parent=self, title='Choose a new file',
                                            defaultextension='.json',
                                            filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        result = self.command(
            'log-summary-export', self.source, '--output', path,
            '--expect-sha256', self.summary_data['sha256'], *extra)
        if result:
            self.status.configure(text=result)

    def compare(self):
        baseline = filedialog.askopenfilename(parent=self,
                                              title='Choose baseline log',
                                              filetypes=[('Log files', '*.log *.txt *.gz *.gzip'),
                                                         ('All files', '*')])
        if not baseline:
            return None
        result = self.command('log-compare', baseline, self.source)
        if result is None:
            return None
        return LogComparisonWindow(
            self, self.command, baseline, self.source, json.loads(result))

    def access_summary(self):
        result = self.command('access-log-summary', self.source)
        if result is None:
            return None
        return AccessLogSummaryWindow(
            self, self.command, self.source, json.loads(result))

    def auth_summary(self):
        result = self.command('auth-log-summary', self.source)
        if result is None:
            return None
        return AuthLogSummaryWindow(
            self, self.command, self.source, json.loads(result))

    def firewall_summary(self):
        result = self.command('firewall-log-summary', self.source)
        if result is None:
            return None
        return FirewallLogSummaryWindow(
            self, self.command, self.source, json.loads(result))


def _read_watch(source, limits, results):
    """One bounded read. Never touch Tk or forward raw exception details."""
    try:
        report = source.poll(limits)
    except Exception:
        report = None
    results.put(report)


class WatchWindow(tk.Toplevel):
    """Poll only while this window has an explicitly started watch."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title('ODIS · Watch local log')
        self.minsize(760, 340)
        self.source = self.timer = self.results = None
        self.session = None
        self.ended = None
        self.alerts = 0
        controls = ttk.Frame(self, padding=10)
        controls.pack(fill='x')
        self.kind = ttk.Combobox(controls, values=tuple(logs.KINDS), state='readonly', width=12)
        self.kind.current(0)
        self.kind.pack(side='left')
        self.kind.bind('<<ComboboxSelected>>', self.hint)
        ttk.Label(controls, text='Limits per poll (optional)').pack(side='left', padx=8)
        self.limits = ttk.Entry(controls, width=22)
        self.limits.pack(side='left', fill='x', expand=True)
        self.start_button = ttk.Button(controls, text='Choose file & start…', command=self.start)
        self.start_button.pack(side='left', padx=8)
        self.stop_button = ttk.Button(controls, text='Stop', command=self.stop, state='disabled')
        self.stop_button.pack(side='left')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(controls, text='Checksum', variable=self.checksum).pack(
            side='left', padx=(8, 0))
        self.from_start = tk.BooleanVar(self, False)
        self.from_start_button = ttk.Checkbutton(
            controls, text='Include existing', variable=self.from_start)
        self.from_start_button.pack(side='left', padx=(8, 0))
        self.export_button = ttk.Button(
            controls, text='Export session…', command=self.export, state='disabled')
        self.export_button.pack(side='left', padx=(8, 0))
        self.instructions = ttk.Label(self)
        self.instructions.pack(anchor='w', padx=10)
        self.hint()
        self.status = ttk.Label(self, text='New lines only · Every 2 seconds · Last 100 polls')
        self.status.pack(side='bottom', anchor='w', padx=10, pady=8)
        body = ttk.Frame(self, padding=10)
        body.pack(fill='both', expand=True)
        columns = [('time', 'UTC', 75), ('event', 'Event', 85), ('lines', 'Lines', 60),
                   ('counts', 'Nonzero counts', 260), ('alerts', 'Exceeded', 145),
                   ('backlog', 'Bytes left', 85)]
        self.table = ttk.Treeview(body, columns=[c[0] for c in columns], show='headings')
        for key, label, width in columns:
            self.table.heading(key, text=label)
            self.table.column(key, width=width)
        self.table.tag_configure('alert', foreground='#992300', background='#fff0dc')
        scroll = ttk.Scrollbar(body, command=self.table.yview)
        scroll.pack(side='right', fill='y')
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(fill='both', expand=True)

    def hint(self, event=None):
        labels = logs.KINDS[self.kind.get()][1]
        self.instructions.configure(text=f'Example: {labels[0]}=0 {labels[1]}=3   ·   '
                                    + ', '.join(labels))
        if event is not None:
            self.limits.delete(0, 'end')

    def start(self):
        if self.source is not None:
            return
        kind = self.kind.get()
        try:
            limits = watch.parse_limits(kind, self.limits.get().split())
        except ValueError:
            self.status.configure(text='Check the counter names and limits above.')
            return
        path = filedialog.askopenfilename(parent=self, title='Choose an uncompressed local log')
        if not path:
            return
        include_existing = self.from_start.get()
        self.source = watch.Watch(path, kind, include_existing)
        self.active_limits = limits
        self.session = watch.Session(kind, include_existing, limits)
        self.ended = None
        self.alerts = 0
        self.table.delete(*self.table.get_children())
        position = 'beginning' if include_existing else 'end'
        self.status.configure(text=f'Starting at the {position} of the file…')
        for widget in (self.start_button, self.kind, self.limits, self.from_start_button):
            widget.configure(state='disabled')
        self.stop_button.configure(state='normal')
        self.export_button.configure(state='disabled')
        self._poll()

    def _poll(self):
        self.results = Queue(maxsize=1)
        Thread(target=_read_watch, args=(self.source, self.active_limits, self.results),
               daemon=True).start()
        self.timer = self.after(50, self._receive)

    def _receive(self):
        try:
            report = self.results.get_nowait()
        except Empty:
            self.timer = self.after(50, self._receive)
            return
        self.timer = None
        if report is None:
            self.stop(exportable=False)
            self.status.configure(text='Stopped · Check file access, format and line length.')
            return
        self.session.add(report)
        exceeded = report.get('exceeded', [])
        counts = ', '.join(f'{k}={v}' for k, v in report[self.source.field].items() if v)
        self.alerts += bool(exceeded)
        missing = report['event'] == 'missing'
        self.table.insert('', 0, tags=('alert',) if exceeded or missing else (),
                          values=(time.strftime('%H:%M:%S', time.gmtime()), report['event'],
                                  report['lines'], counts or '—', ', '.join(exceeded) or '—',
                                  '—' if missing else report['backlog_bytes']))
        rows = self.table.get_children()
        if len(rows) > 100:
            self.table.delete(rows[-1])
        state = 'Waiting for file' if missing else 'Watching'
        self.status.configure(text=f'{state} · Every 2 seconds · Polls over limit: {self.alerts}')
        self.timer = self.after(2000, self._poll)

    def stop(self, exportable=True):
        active = self.source is not None
        if self.timer is not None:
            self.after_cancel(self.timer)
        self.source = self.timer = self.results = None
        self.start_button.configure(state='normal')
        self.stop_button.configure(state='disabled')
        self.kind.configure(state='readonly')
        self.limits.configure(state='normal')
        self.from_start_button.configure(state='normal')
        if active and exportable and self.session is not None and self.session.polls:
            self.ended = 'stopped'
            self.session.finish(self.ended)
            self.export_button.configure(state='normal')
        elif active:
            self.ended = None
            self.export_button.configure(state='disabled')
        self.status.configure(text=f'Stopped · Polls over limit: {self.alerts}')

    def export(self):
        if self.ended is None or self.session is None:
            return
        path = filedialog.asksaveasfilename(
            parent=self, title='Choose a new watch-session report',
            defaultextension='.json', filetypes=[('JSON', '*.json')])
        if not path:
            return
        try:
            result = watch.export_session(
                self.session, self.ended, Path(path), self.checksum.get())
        except ValueError as exc:
            self.status.configure(text=str(exc))
            return
        self.status.configure(text=result)

    def destroy(self):
        self.stop()
        super().destroy()


class WatchSessionComparisonWindow(tk.Toplevel):
    """Read-only review of a strict content-free watch-session comparison."""

    def __init__(self, parent, command, baseline, current, comparison,
                 verified_inputs=False):
        super().__init__(parent)
        self.title('ODIS · Watch-session comparison')
        self.minsize(720, 420)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.command = command
        self.baseline = baseline
        self.current = current
        self.comparison = comparison
        self.verified_inputs = verified_inputs
        self.details = ScrolledText(
            self, wrap='word', padx=12, pady=12,
            relief='flat', bg='#152237', fg='#e3efff')
        self.details.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        self.details.insert('1.0', json.dumps(comparison, indent=2))
        self.details.configure(state='disabled')
        actions = ttk.Frame(self, padding=10)
        actions.grid(row=1, column=0, sticky='ew')
        self.checksum = tk.BooleanVar(self, False)
        ttk.Checkbutton(actions, text='Write .sha256 sidecar',
                        variable=self.checksum).pack(side='left')
        self.status = ttk.Label(actions)
        self.status.pack(side='left', padx=12)
        self.export_button = ttk.Button(
            actions, text='Export reviewed comparison…', command=self.export)
        self.export_button.pack(side='right')
        verification = ('Input checksums verified' if verified_inputs
                        else 'Input checksums not required')
        self.verification = ttk.Label(
            self, text=verification +
            ' · Original logs and notebook remain unopened',
            padding=(10, 0, 10, 10))
        self.verification.grid(row=2, column=0, sticky='w')

    def export(self):
        path = filedialog.asksaveasfilename(
            parent=self, title='Choose a new watch-session comparison',
            defaultextension='.json', filetypes=[('JSON', '*.json')])
        if not path:
            return
        extra = ['--checksum'] if self.checksum.get() else []
        if self.verified_inputs:
            extra.append('--require-checksums')
        result = self.command(
            'watch-session-compare-export', self.baseline, self.current,
            '--output', path,
            '--expect-baseline-sha256', self.comparison['baseline_sha256'],
            '--expect-current-sha256', self.comparison['current_sha256'], *extra)
        if result:
            self.status.configure(text=result)


class Review:
    def __init__(self, root, home):
        self.home = home
        root.title('OpenData Systems · ODIS')
        root.geometry('960x620')
        root.minsize(740, 440)
        root.configure(bg='#101b2b')
        header = tk.Frame(root, bg='#101b2b')
        header.pack(fill='x')
        tk.Label(header, text='ODIS    /    Research notebook', font=('TkDefaultFont', 16, 'bold'),
                 bg='#101b2b', fg='white', padx=20, pady=16).pack(side='left')
        tk.Label(header, text='Local review only · No model requests', bg='#101b2b',
                 fg='#e3efff', padx=20).pack(side='right')
        panel = ttk.Frame(root, padding=16)
        panel.pack(fill='both', expand=True)
        panel.columnconfigure(0, weight=2)
        panel.columnconfigure(1, weight=3)
        panel.rowconfigure(1, weight=1)
        bar = ttk.Frame(panel)
        bar.grid(row=0, columnspan=2, sticky='ew', pady=(0, 12))
        for label, callback in [('Import file', self.pick), ('Preview PNG', self.image),
                                ('Log summary…', self.log_summary), ('Watch log…', self.watch_log),
                                ('Compare sessions…', self.watch_session_compare),
                                ('Verify export…', self.verify_export), ('Refresh', self.refresh),
                                ('History', self.history), ('Assets', self.assets)]:
            ttk.Button(bar, text=label, command=callback).pack(side='left', padx=3)
        self.notes = tk.Listbox(panel, selectmode='multiple', exportselection=False,
                                width=32, relief='flat', selectbackground='#1163bb')
        self.notes.grid(row=1, column=0, sticky='nsew', padx=(0, 12))
        self.output = ScrolledText(panel, wrap='word', width=42, padx=12, pady=12,
                                   relief='flat', bg='#152237', fg='#e3efff')
        self.output.grid(row=1, column=1, sticky='nsew')
        controls = ttk.Frame(panel)
        controls.grid(row=2, columnspan=2, sticky='ew', pady=(14, 0))
        self.task = ttk.Combobox(controls, state='readonly', values=list(odis.plans.TASKS), width=12)
        self.task.current(0)
        self.task.pack(side='left')
        ttk.Label(controls, text='Adapter').pack(side='left', padx=(10, 4))
        self.adapter = ttk.Combobox(controls, state='readonly', values=adapters.NAMES, width=12)
        self.adapter.current(0)
        self.adapter.pack(side='left')
        self.adapter.bind('<<ComboboxSelected>>', self.adapter_changed)
        ttk.Label(controls, text='Model').pack(side='left', padx=10)
        self.model = ttk.Entry(controls)
        self.model.pack(side='left', fill='x', expand=True)
        ttk.Button(controls, text='Save plan & preview', command=self.preview).pack(side='right', padx=6)
        self.vision = ttk.Button(controls, text='Review PNG question…',
                                 command=self.review_image, state='disabled')
        self.vision.pack(side='right', padx=4)
        self.snapshot = None
        self.refresh()

    def show(self, text):
        self.snapshot = None
        self.thumbnail = None
        self.vision.configure(state='disabled')
        self.output.configure(state='normal')
        self.output.delete('1.0', 'end')
        self.output.insert('1.0', text)
        self.output.configure(state='disabled')

    def command(self, *args):
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                status = odis.main(['--home', str(self.home), *args])
            if status:
                raise ValueError(buf.getvalue().strip())
            return buf.getvalue().strip()
        except (ValueError, OSError, sqlite3.Error) as exc:
            messagebox.showerror('ODIS', str(exc))
            return None

    def refresh(self):
        if self.command('history') is None:
            return
        with contextlib.closing(sqlite3.connect(self.home / 'memory.sqlite3')) as db:
            rows = db.execute('SELECT id,substr(body,1,64) FROM notes ORDER BY id DESC')
            self.notes.delete(0, 'end')
            self.ids = []
            for key, text in rows:
                self.ids.append(key)
                self.notes.insert('end', f'  {key}   {" ".join(text.split())}')
        self.show('Select notes, choose summary or compare, then enter a model name.'
                  if self.ids else 'Import a UTF-8 .txt or .md document to begin.')

    def pick(self):
        path = filedialog.askopenfilename(filetypes=[('Text and Markdown', '*.txt *.md')])
        if path and self.command('import', path) is not None:
            self.refresh()

    def verify_export(self):
        path = filedialog.askopenfilename(parent=self.output.winfo_toplevel(),
                                          title='Choose exported JSON',
                                          filetypes=[('JSON', '*.json')])
        if path:
            result = self.command('verify-export', path)
            if result:
                self.show(result)

    def watch_log(self):
        return WatchWindow(self.output.winfo_toplevel())

    def watch_session_compare(self):
        verified = messagebox.askyesnocancel(
            'Verify input checksums?',
            'Require a valid .sha256 sidecar for both watch-session exports?',
            parent=self.output.winfo_toplevel(), default='yes')
        if verified is None:
            return None
        baseline = filedialog.askopenfilename(
            parent=self.output.winfo_toplevel(),
            title='Choose baseline watch-session export',
            filetypes=[('JSON', '*.json')])
        if not baseline:
            return None
        current = filedialog.askopenfilename(
            parent=self.output.winfo_toplevel(),
            title='Choose current watch-session export',
            filetypes=[('JSON', '*.json')])
        if not current:
            return None
        extra = ['--require-checksums'] if verified else []
        result = self.command('watch-session-compare', baseline, current, *extra)
        if result is None:
            return None
        self.show('Opened content-free watch-session comparison in a separate window.')
        return WatchSessionComparisonWindow(
            self.output.winfo_toplevel(), self.command, baseline, current,
            json.loads(result), verified)

    def log_summary(self):
        path = filedialog.askopenfilename(parent=self.output.winfo_toplevel(),
                                          title='Choose a local log',
                                          filetypes=[('Log files', '*.log *.txt *.gz *.gzip'),
                                                     ('All files', '*')])
        if not path:
            return None
        result = self.command('log-summary', path)
        if result is None:
            return None
        summary = json.loads(result)
        self.show('Opened content-free log summary in a separate window.')
        return LogSummaryWindow(
            self.output.winfo_toplevel(), self.command, path, summary)

    def image(self):
        path = filedialog.askopenfilename(filetypes=[('PNG', '*.png')])
        if not path:
            return
        try:
            snapshot = odis.images.load(Path(path))
            self.display_image(snapshot, snapshot.describe())
        except (OSError, ValueError, tk.TclError):
            self.show('Cannot preview this PNG. Check size and format.')

    def display_image(self, snapshot, details):
        photo = tk.PhotoImage(master=self.output, data=snapshot.data, format='png')
        scale = (max(snapshot.width, snapshot.height) + 319) // 320
        thumbnail = photo.subsample(scale)
        self.show(json.dumps(details, ensure_ascii=False, indent=2) + '\n')
        self.snapshot = snapshot
        self.thumbnail = thumbnail
        self.output.configure(state='normal')
        self.output.image_create('end', image=self.thumbnail)
        self.output.configure(state='disabled')
        self.output.see('1.0')
        self.update_vision_state()

    def update_vision_state(self):
        enabled = (self.snapshot is not None and
                   adapters.supports(self.adapter.get(), 'vision'))
        self.vision.configure(state='normal' if enabled else 'disabled')

    def adapter_changed(self, event=None):
        self.update_vision_state()

    def review_image(self):
        snapshot = self.snapshot
        if snapshot is None:
            return
        model = self.model.get().strip()
        try:
            if not adapters.supports(self.adapter.get(), 'vision'):
                raise ValueError('The selected adapter supports text only')
            check_model(model)
            question = simpledialog.askstring('Offline PNG review', 'Question for ' + model,
                                              parent=self.output.winfo_toplevel())
            if question is None:
                return
            details = snapshot.review(model, question, self.adapter.get())
        except ValueError as exc:
            messagebox.showerror('ODIS', str(exc))
            return
        self.display_image(snapshot, details)

    def history(self):
        data = self.command('history', '--limit', str(HistoryWindow.PAGE_SIZE + 1))
        if data is None:
            return
        rows = json.loads(data)
        if not rows:
            self.show('No recorded runs.')
            return
        self.show('Review recorded runs in the history window.')
        return HistoryWindow(self.output.winfo_toplevel(), self.command, rows)

    def assets(self):
        return AssetsWindow(self.output.winfo_toplevel(), self.command)

    def preview(self):
        ids = [str(self.ids[i]) for i in self.notes.curselection()]
        model = self.model.get().strip()
        if not ids or not model:
            self.show('Select notes and enter a model name.')
            return
        self.show('Preparing plan…')
        data = self.command('plan', self.task.get(), *ids, '--model=' + model,
                            '--adapter=' + self.adapter.get())
        if data:
            plan = json.loads(data)
            self.show(f"Plan {plan['plan']} · {plan['adapter']} · {plan['model']}\n\n"
                      f"{plan['prompt']}\n\nSHA-256\n{plan['sha256']}")
        else:
            self.show('No new plan was saved.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--home', type=Path, default=Path(os.getenv('ODIS_HOME', '~/.odis')).expanduser())
    args = parser.parse_args()
    window = tk.Tk()
    Review(window, args.home)
    window.mainloop()
