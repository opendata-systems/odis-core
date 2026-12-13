"""ODIS Core · private notebook and local inference."""
import argparse
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import sqlite3
import sys

from modules import (REGISTRY, documents, plans, history, coordinator, images, adapters, api,
                     collector, monitor, logs, watch)
from modules.adapters import generate

VERSION = '0.58.3'


def connect(home):
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(home / 'memory.sqlite3')
    db.executescript("""
    CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, body TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS audit(ts TEXT DEFAULT CURRENT_TIMESTAMP, action TEXT, result TEXT);
    """)
    documents.initialize(db)
    plans.initialize(db)
    history.initialize(db)
    monitor.initialize(db)
    return db


def run(db, args):
    if args.action == 'asset-add':
        return monitor.add(db, args.name)
    if args.action == 'heartbeat':
        return monitor.heartbeat(db, args.id)
    if args.action == 'asset-heartbeats':
        return monitor.heartbeat_history(db, args.id, args.before, args.limit)
    if args.action == 'asset-gaps':
        return monitor.heartbeat_gaps(db, args.id, args.longer_than, args.before, args.limit)
    if args.action == 'asset-heartbeat-summary':
        return monitor.heartbeat_summary(db, args.id, args.longer_than)
    if args.action == 'agent-enroll':
        return monitor.enroll(db, args.id, args.output)
    if args.action == 'assets':
        return monitor.assets(db, args.stale_after)
    if args.action == 'asset-summary':
        return monitor.asset_summary(db, args.stale_after)
    if args.action == 'asset-check':
        return monitor.asset_summary(db, args.stale_after)
    if args.action == 'asset-attention':
        return monitor.asset_attention(db, args.stale_after)
    if args.action == 'asset-export':
        return monitor.export_file(db, args.output, args.stale_after, args.checksum)
    if args.action == 'asset-summary-export':
        return monitor.export_asset_summary_file(
            db, args.output, args.stale_after, args.checksum)
    if args.action == 'asset-attention-export':
        return monitor.export_asset_attention_file(
            db, args.output, args.stale_after, args.checksum)
    if args.action == 'asset-heartbeat-export':
        return monitor.export_heartbeat_file(db, args.id, args.output, args.checksum)
    if args.action == 'asset-gap-export':
        return monitor.export_heartbeat_gap_file(db, args.id, args.output, args.longer_than,
                                                 args.checksum)
    if args.action == 'asset-heartbeat-summary-export':
        return monitor.export_heartbeat_summary_file(
            db, args.id, args.output, args.longer_than, args.checksum)
    if args.action == 'history':
        return history.records(db, before=args.before, limit=args.limit, kind=args.kind)
    if args.action == 'clear-responses':
        return history.clear_responses(db, args.ids, args.confirm)
    if args.action == 'export':
        if args.checksum and args.output is None:
            raise ValueError('--checksum requires --output')
        if args.output is not None:
            return history.export_file(db, args.ids, args.include_response, args.output,
                                       args.checksum)
        return history.records(db, args.ids, args.include_response)
    if args.action == 'plan':
        return plans.create(db, args.task, args.model, args.ids, args.adapter)
    if args.action == 'plans':
        rows = db.execute('''SELECT id,created,adapter,task,note_ids
                             FROM plans ORDER BY id DESC LIMIT 50''')
        return '\n'.join(f'{i}  {ts}  {adapter}  {task}  {ids}'
                         for i, ts, adapter, task, ids in rows)
    if args.action == 'preview':
        return plans.preview(args.id, *plans.load(db, args.id))
    if args.action in ('run', 'sequence'):
        if not args.allow_local:
            raise PermissionError('Local inference requires --allow-local')
        if args.save_response and not args.record:
            raise ValueError('--save-response requires --record')
        if args.action == 'sequence':
            return coordinator.sequence(db, args.ids, generate, args.record, args.save_response)
        return coordinator.execute(db, args.id, args.approve, generate, args.record, args.save_response)
    if args.action == 'import':
        return documents.ingest(db, args.path)
    if args.action == 'search':
        return documents.search(db, args.query, args.limit)
    if args.action == 'add':
        if not args.text.strip():
            raise ValueError('Empty note')
        key = db.execute('INSERT INTO notes(body) VALUES (?)', (args.text,)).lastrowid
        return f'Note {key} saved'
    if args.action == 'list':
        return '\n'.join(f'{i}  {v}' for i, v in db.execute('SELECT id,body FROM notes ORDER BY id'))
    if args.action == 'audit':
        rows = db.execute('SELECT ts,action,result FROM audit ORDER BY rowid DESC LIMIT 50')
        return '\n'.join('  '.join(row) for row in rows)
    if args.action == 'ask' and not args.allow_local:
        raise PermissionError('Local inference requires --allow-local')
    row = db.execute('SELECT body FROM notes WHERE id=?', (args.id,)).fetchone()
    if not row:
        raise ValueError('Note not found')
    if args.action == 'analyze':
        return REGISTRY[args.module](row[0])
    return generate(args.adapter, args.model,
                    f'Question: {args.question}\nNote for reference:\n{row[0]}')


def main(argv=None):
    p = argparse.ArgumentParser(prog='odis')
    p.add_argument('--version', action='version', version=VERSION)
    p.add_argument('--home', type=Path, default=Path(os.getenv('ODIS_HOME', '~/.odis')).expanduser())
    sub = p.add_subparsers(dest='action', required=True)
    sub.add_parser('adapter-list', allow_abbrev=False,
                   help='List fixed local adapter capabilities without probing services')
    adapter_check = sub.add_parser(
        'adapter-check', allow_abbrev=False,
        help='Send one synthetic text smoke check to a selected local adapter')
    adapter_check.add_argument('--adapter', choices=adapters.NAMES, required=True)
    adapter_check.add_argument('--model', required=True)
    adapter_check.add_argument(
        '--modality', choices=('text', 'vision'), default='text')
    adapter_check.add_argument('--allow-local', action='store_true')
    server = sub.add_parser('serve', help='Run the authenticated loopback API')
    server.add_argument('--port', type=int, default=8765)
    agent = sub.add_parser('agent-heartbeat', allow_abbrev=False,
                           help='Send one heartbeat to the same-host API')
    agent.add_argument('credential', type=Path)
    agent.add_argument('--port', type=int, default=8765)
    log_watch = sub.add_parser(
        'log-watch', allow_abbrev=False,
        help='Follow new lines in one local plain log and print counts as JSON Lines')
    log_watch.add_argument('path', type=Path)
    log_watch.add_argument('--kind', choices=tuple(logs.KINDS), default='severity')
    log_watch.add_argument('--from-start', action='store_true', help='Include existing lines')
    log_watch.add_argument('--interval', type=int, default=2, metavar='SECONDS')
    log_watch.add_argument('--polls', type=int, help='Stop after this many polls')
    log_watch.add_argument('--max', action='append', default=[], metavar='COUNTER=COUNT',
                           help='Report counts above a per-poll limit (repeat for other counters)')
    log_watch.add_argument('--stop-on-alert', action='store_true',
                           help='Exit 2 on the first poll over a limit (requires --max)')
    log_watch.add_argument('--summary-output', type=Path,
                           help='Write a content-free session summary after a finite run')
    log_watch.add_argument('--checksum', action='store_true',
                           help='Also write SUMMARY-OUTPUT.sha256')
    watch_compare = sub.add_parser(
        'watch-session-compare', allow_abbrev=False,
        help='Compare two strict content-free watch-session exports')
    watch_compare.add_argument('baseline', type=Path)
    watch_compare.add_argument('current', type=Path)
    watch_compare.add_argument('--require-checksums', action='store_true')
    watch_export = sub.add_parser(
        'watch-session-compare-export', allow_abbrev=False,
        help='Export a protected comparison bound to both session files')
    watch_export.add_argument('baseline', type=Path)
    watch_export.add_argument('current', type=Path)
    watch_export.add_argument('--output', type=Path, required=True)
    watch_export.add_argument('--checksum', action='store_true')
    watch_export.add_argument('--expect-baseline-sha256')
    watch_export.add_argument('--expect-current-sha256')
    watch_export.add_argument('--require-checksums', action='store_true')
    watch_check = sub.add_parser(
        'watch-session-compare-check', allow_abbrev=False,
        help='Exit 2 when selected watch-session deltas exceed explicit limits')
    watch_check.add_argument('baseline', type=Path)
    watch_check.add_argument('current', type=Path)
    watch_check.add_argument('--max-lines-increase', type=int)
    watch_check.add_argument('--max-alert-polls-increase', type=int)
    watch_check.add_argument('--max-counter-increase', action='append', default=[],
                             metavar='COUNTER=COUNT')
    watch_check.add_argument('--require-checksums', action='store_true')
    log_summary = sub.add_parser(
        'log-summary', allow_abbrev=False,
        help='Summarize a bounded local log without printing its content')
    log_summary.add_argument('path', type=Path)
    log_summary.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                             metavar='BYTES')
    auth_log_summary = sub.add_parser(
        'auth-log-summary', allow_abbrev=False,
        help='Count coarse authentication outcomes without printing log content')
    auth_log_summary.add_argument('path', type=Path)
    auth_log_summary.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                  metavar='BYTES')
    firewall_log_summary = sub.add_parser(
        'firewall-log-summary', allow_abbrev=False,
        help='Count UFW actions without printing firewall-log content')
    firewall_log_summary.add_argument('path', type=Path)
    firewall_log_summary.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    firewall_log_check = sub.add_parser(
        'firewall-log-check', allow_abbrev=False,
        help='Exit 2 when UFW action counts exceed explicit limits')
    firewall_log_check.add_argument('path', type=Path)
    firewall_log_check.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    for action in ('allow', 'block', 'reject', 'audit', 'unknown'):
        firewall_log_check.add_argument(
            f'--max-{action}', type=int, metavar='COUNT')
    firewall_log_export = sub.add_parser(
        'firewall-log-summary-export', allow_abbrev=False,
        help='Write a protected content-free UFW summary JSON')
    firewall_log_export.add_argument('path', type=Path)
    firewall_log_export.add_argument('--output', type=Path, required=True)
    firewall_log_export.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    firewall_log_export.add_argument('--checksum', action='store_true')
    firewall_log_export.add_argument('--expect-sha256')
    firewall_log_compare = sub.add_parser(
        'firewall-log-compare', allow_abbrev=False,
        help='Compare UFW actions without printing packet content')
    firewall_log_compare.add_argument('baseline', type=Path)
    firewall_log_compare.add_argument('current', type=Path)
    firewall_log_compare.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    firewall_log_compare_check = sub.add_parser(
        'firewall-log-compare-check', allow_abbrev=False,
        help='Exit 2 when UFW action increases exceed explicit limits')
    firewall_log_compare_check.add_argument('baseline', type=Path)
    firewall_log_compare_check.add_argument('current', type=Path)
    firewall_log_compare_check.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    for action in ('allow', 'block', 'reject', 'audit', 'unknown'):
        firewall_log_compare_check.add_argument(
            f'--max-{action}-increase', type=int, metavar='COUNT')
    firewall_log_compare_export = sub.add_parser(
        'firewall-log-compare-export', allow_abbrev=False,
        help='Write a protected content-free UFW comparison JSON')
    firewall_log_compare_export.add_argument('baseline', type=Path)
    firewall_log_compare_export.add_argument('current', type=Path)
    firewall_log_compare_export.add_argument('--output', type=Path, required=True)
    firewall_log_compare_export.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    firewall_log_compare_export.add_argument('--checksum', action='store_true')
    firewall_log_compare_export.add_argument('--expect-baseline-sha256')
    firewall_log_compare_export.add_argument('--expect-current-sha256')
    auth_log_check = sub.add_parser(
        'auth-log-check', allow_abbrev=False,
        help='Exit 2 when authentication outcome counts exceed explicit limits')
    auth_log_check.add_argument('path', type=Path)
    auth_log_check.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                metavar='BYTES')
    auth_log_check.add_argument('--max-failed', type=int, default=0,
                                metavar='COUNT')
    auth_log_check.add_argument('--max-invalid-user', type=int, default=0,
                                metavar='COUNT')
    auth_log_check.add_argument('--max-accepted', type=int, metavar='COUNT')
    auth_log_export = sub.add_parser(
        'auth-log-summary-export', allow_abbrev=False,
        help='Write a protected content-free authentication summary JSON')
    auth_log_export.add_argument('path', type=Path)
    auth_log_export.add_argument('--output', type=Path, required=True)
    auth_log_export.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                 metavar='BYTES')
    auth_log_export.add_argument('--checksum', action='store_true')
    auth_log_export.add_argument('--expect-sha256')
    auth_log_compare = sub.add_parser(
        'auth-log-compare', allow_abbrev=False,
        help='Compare authentication outcomes without printing log content')
    auth_log_compare.add_argument('baseline', type=Path)
    auth_log_compare.add_argument('current', type=Path)
    auth_log_compare.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                  metavar='BYTES')
    auth_log_compare_check = sub.add_parser(
        'auth-log-compare-check', allow_abbrev=False,
        help='Exit 2 when authentication outcome increases exceed limits')
    auth_log_compare_check.add_argument('baseline', type=Path)
    auth_log_compare_check.add_argument('current', type=Path)
    auth_log_compare_check.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    auth_log_compare_check.add_argument(
        '--max-failed-increase', type=int, default=0, metavar='COUNT')
    auth_log_compare_check.add_argument(
        '--max-invalid-user-increase', type=int, default=0, metavar='COUNT')
    auth_log_compare_check.add_argument(
        '--max-accepted-increase', type=int, metavar='COUNT')
    auth_log_compare_export = sub.add_parser(
        'auth-log-compare-export', allow_abbrev=False,
        help='Write a protected content-free authentication comparison JSON')
    auth_log_compare_export.add_argument('baseline', type=Path)
    auth_log_compare_export.add_argument('current', type=Path)
    auth_log_compare_export.add_argument('--output', type=Path, required=True)
    auth_log_compare_export.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    auth_log_compare_export.add_argument('--checksum', action='store_true')
    auth_log_compare_export.add_argument('--expect-baseline-sha256')
    auth_log_compare_export.add_argument('--expect-current-sha256')
    access_log_summary = sub.add_parser(
        'access-log-summary', allow_abbrev=False,
        help='Count HTTP response classes without printing access-log content')
    access_log_summary.add_argument('path', type=Path)
    access_log_summary.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                    metavar='BYTES')
    access_log_check = sub.add_parser(
        'access-log-check', allow_abbrev=False,
        help='Exit 2 when HTTP error-class counts exceed explicit limits')
    access_log_check.add_argument('path', type=Path)
    access_log_check.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                  metavar='BYTES')
    access_log_check.add_argument('--max-5xx', type=int, default=0, metavar='COUNT')
    access_log_check.add_argument('--max-4xx', type=int, metavar='COUNT')
    access_log_export = sub.add_parser(
        'access-log-summary-export', allow_abbrev=False,
        help='Write a protected content-free HTTP access summary JSON')
    access_log_export.add_argument('path', type=Path)
    access_log_export.add_argument('--output', type=Path, required=True)
    access_log_export.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                   metavar='BYTES')
    access_log_export.add_argument('--checksum', action='store_true')
    access_log_export.add_argument('--expect-sha256')
    access_log_compare = sub.add_parser(
        'access-log-compare', allow_abbrev=False,
        help='Compare HTTP response classes without printing request content')
    access_log_compare.add_argument('baseline', type=Path)
    access_log_compare.add_argument('current', type=Path)
    access_log_compare.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                    metavar='BYTES')
    access_log_compare_check = sub.add_parser(
        'access-log-compare-check', allow_abbrev=False,
        help='Exit 2 when HTTP error-class counts exceed baseline limits')
    access_log_compare_check.add_argument('baseline', type=Path)
    access_log_compare_check.add_argument('current', type=Path)
    access_log_compare_check.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    access_log_compare_check.add_argument(
        '--max-5xx-increase', type=int, default=0, metavar='COUNT')
    access_log_compare_check.add_argument(
        '--max-4xx-increase', type=int, metavar='COUNT')
    access_log_compare_export = sub.add_parser(
        'access-log-compare-export', allow_abbrev=False,
        help='Write a protected content-free HTTP access comparison JSON')
    access_log_compare_export.add_argument('baseline', type=Path)
    access_log_compare_export.add_argument('current', type=Path)
    access_log_compare_export.add_argument('--output', type=Path, required=True)
    access_log_compare_export.add_argument(
        '--max-bytes', type=int, default=logs.MAX_BYTES, metavar='BYTES')
    access_log_compare_export.add_argument('--checksum', action='store_true')
    access_log_compare_export.add_argument('--expect-baseline-sha256')
    access_log_compare_export.add_argument('--expect-current-sha256')
    log_check = sub.add_parser(
        'log-check', allow_abbrev=False,
        help='Exit 2 when a bounded local log contains critical or error lines')
    log_check.add_argument('path', type=Path)
    log_check.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                           metavar='BYTES')
    log_compare = sub.add_parser(
        'log-compare', allow_abbrev=False,
        help='Compare two bounded local logs without printing content')
    log_compare.add_argument('baseline', type=Path)
    log_compare.add_argument('current', type=Path)
    log_compare.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                             metavar='BYTES')
    log_compare_check = sub.add_parser(
        'log-compare-check', allow_abbrev=False,
        help='Exit 2 when critical or error lines increase from baseline')
    log_compare_check.add_argument('baseline', type=Path)
    log_compare_check.add_argument('current', type=Path)
    log_compare_check.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                   metavar='BYTES')
    log_compare_export = sub.add_parser(
        'log-compare-export', allow_abbrev=False,
        help='Write a protected content-free log comparison JSON')
    log_compare_export.add_argument('baseline', type=Path)
    log_compare_export.add_argument('current', type=Path)
    log_compare_export.add_argument('--output', type=Path, required=True)
    log_compare_export.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                    metavar='BYTES')
    log_compare_export.add_argument('--checksum', action='store_true')
    log_compare_export.add_argument('--expect-baseline-sha256')
    log_compare_export.add_argument('--expect-current-sha256')
    log_summary_export = sub.add_parser(
        'log-summary-export', allow_abbrev=False,
        help='Write a protected content-free log summary JSON')
    log_summary_export.add_argument('path', type=Path)
    log_summary_export.add_argument('--output', type=Path, required=True)
    log_summary_export.add_argument('--max-bytes', type=int, default=logs.MAX_BYTES,
                                    metavar='BYTES')
    log_summary_export.add_argument('--checksum', action='store_true')
    log_summary_export.add_argument('--expect-sha256')
    sub.add_parser('asset-add', help='Register a local monitoring target').add_argument('name')
    sub.add_parser('heartbeat', help='Record a heartbeat for one asset').add_argument('id', type=int)
    heartbeat_history = sub.add_parser('asset-heartbeats', allow_abbrev=False,
                                       help='Page through one asset heartbeat history')
    heartbeat_history.add_argument('id', type=int)
    heartbeat_history.add_argument('--before', type=int,
                                   help='Only heartbeat IDs below this value')
    heartbeat_history.add_argument('--limit', type=int, default=50,
                                   help='Page size (1–50)')
    heartbeat_gaps = sub.add_parser('asset-gaps', allow_abbrev=False,
                                    help='Page through long heartbeat intervals')
    heartbeat_gaps.add_argument('id', type=int)
    heartbeat_gaps.add_argument('--longer-than', type=int, default=300, metavar='SECONDS')
    heartbeat_gaps.add_argument('--before', type=int,
                                help='Only gaps ending at event IDs below this value')
    heartbeat_gaps.add_argument('--limit', type=int, default=50, help='Page size (1–50)')
    heartbeat_summary = sub.add_parser('asset-heartbeat-summary', allow_abbrev=False,
                                       help='Summarize one asset heartbeat coverage')
    heartbeat_summary.add_argument('id', type=int)
    heartbeat_summary.add_argument('--longer-than', type=int, default=300,
                                   metavar='SECONDS')
    enroll = sub.add_parser('agent-enroll', allow_abbrev=False,
                            help='Rotate and write a local collector credential')
    enroll.add_argument('id', type=int)
    enroll.add_argument('--output', type=Path, required=True,
                        help='Write a new protected .json credential file')
    assets = sub.add_parser('assets', help='List assets and heartbeat state')
    assets.add_argument('--stale-after', type=int, default=300, metavar='SECONDS')
    asset_summary = sub.add_parser('asset-summary', allow_abbrev=False,
                                   help='Count fleet heartbeat states without names')
    asset_summary.add_argument('--stale-after', type=int, default=300, metavar='SECONDS')
    asset_check = sub.add_parser(
        'asset-check', allow_abbrev=False,
        help='Exit 2 when any asset is stale or has never reported')
    asset_check.add_argument('--stale-after', type=int, default=300, metavar='SECONDS')
    asset_attention = sub.add_parser(
        'asset-attention', allow_abbrev=False,
        help='List only IDs and states requiring operator attention')
    asset_attention.add_argument('--stale-after', type=int, default=300,
                                 metavar='SECONDS')
    asset_export = sub.add_parser('asset-export', allow_abbrev=False,
                                  help='Write a new secret-free asset-state JSON file')
    asset_export.add_argument('--output', type=Path, required=True)
    asset_export.add_argument('--stale-after', type=int, default=300, metavar='SECONDS')
    asset_export.add_argument('--checksum', action='store_true',
                              help='Also create OUTPUT.sha256 without overwriting files')
    asset_summary_export = sub.add_parser(
        'asset-summary-export', allow_abbrev=False,
        help='Write fleet heartbeat-state counts to new JSON')
    asset_summary_export.add_argument('--output', type=Path, required=True)
    asset_summary_export.add_argument('--stale-after', type=int, default=300,
                                      metavar='SECONDS')
    asset_summary_export.add_argument(
        '--checksum', action='store_true',
        help='Also create OUTPUT.sha256 without overwriting files')
    asset_attention_export = sub.add_parser(
        'asset-attention-export', allow_abbrev=False,
        help='Write the minimal fleet attention queue to new JSON')
    asset_attention_export.add_argument('--output', type=Path, required=True)
    asset_attention_export.add_argument('--stale-after', type=int, default=300,
                                        metavar='SECONDS')
    asset_attention_export.add_argument(
        '--checksum', action='store_true',
        help='Also create OUTPUT.sha256 without overwriting files')
    heartbeat_export = sub.add_parser('asset-heartbeat-export', allow_abbrev=False,
                                      help='Write one asset heartbeat history to new JSON')
    heartbeat_export.add_argument('id', type=int)
    heartbeat_export.add_argument('--output', type=Path, required=True)
    heartbeat_export.add_argument('--checksum', action='store_true',
                                  help='Also create OUTPUT.sha256 without overwriting files')
    gap_export = sub.add_parser('asset-gap-export', allow_abbrev=False,
                                help='Write one asset heartbeat gap report to new JSON')
    gap_export.add_argument('id', type=int)
    gap_export.add_argument('--output', type=Path, required=True)
    gap_export.add_argument('--longer-than', type=int, default=300, metavar='SECONDS')
    gap_export.add_argument('--checksum', action='store_true',
                            help='Also create OUTPUT.sha256 without overwriting files')
    summary_export = sub.add_parser('asset-heartbeat-summary-export', allow_abbrev=False,
                                    help='Write one asset heartbeat summary to new JSON')
    summary_export.add_argument('id', type=int)
    summary_export.add_argument('--output', type=Path, required=True)
    summary_export.add_argument('--longer-than', type=int, default=300, metavar='SECONDS')
    summary_export.add_argument('--checksum', action='store_true',
                                help='Also create OUTPUT.sha256 without overwriting files')
    sub.add_parser('image-preview', help='Inspect a PNG offline').add_argument('path', type=Path)
    vision = sub.add_parser('vision', help='Review one PNG and question before local inference',
                            allow_abbrev=False)
    vision.add_argument('path', type=Path)
    vision.add_argument('question')
    vision.add_argument('--model', required=True)
    vision.add_argument('--adapter', choices=adapters.NAMES, default='ollama')
    vision.add_argument('--allow-local', action='store_true')
    vision.add_argument('--approve')
    vision.add_argument('--record', action='store_true',
                        help='Save model and time after a successful approved request')
    vision.add_argument('--save-response', action='store_true',
                        help='Also save the plaintext answer; requires --record')
    sub.add_parser('add').add_argument('text')
    sub.add_parser('import').add_argument('path', type=Path)
    search = sub.add_parser('search')
    search.add_argument('query')
    search.add_argument('--limit', type=int, default=10)
    plan = sub.add_parser('plan', help='Save a local prompt for review')
    plan.add_argument('task', choices=sorted(plans.TASKS))
    plan.add_argument('ids', type=int, nargs='+')
    plan.add_argument('--model', required=True)
    plan.add_argument('--adapter', choices=adapters.NAMES, default='ollama')
    sub.add_parser('plans')
    sub.add_parser('preview').add_argument('id', type=int)
    execute = sub.add_parser('run', help='Send a reviewed plan to its local adapter')
    execute.add_argument('id', type=int)
    execute.add_argument('--approve', help='Full SHA-256 from preview')
    sequence = sub.add_parser('sequence', help='Review and approve plans one at a time')
    sequence.add_argument('ids', type=int, nargs='+')
    for command in (execute, sequence):
        command.add_argument('--allow-local', action='store_true')
        command.add_argument('--record', action='store_true')
        command.add_argument('--save-response', action='store_true')
    listing = sub.add_parser('history')
    listing.add_argument('--before', type=int, help='Only runs with IDs below this value')
    listing.add_argument('--limit', type=int, default=50, help='Page size (1–50)')
    listing.add_argument('--kind', choices=('plan', 'vision'), help='Only this run type')
    clear = sub.add_parser('clear-responses', allow_abbrev=False,
                           help='Preview removing saved answers while keeping run metadata')
    clear.add_argument('ids', type=int, nargs='+')
    clear.add_argument('--confirm', action='store_true', help='Clear selected answers now')
    export = sub.add_parser('export', allow_abbrev=False)
    export.add_argument('--output', type=Path, help='Write to a new .json file instead of stdout')
    export.add_argument('ids', type=int, nargs='+')
    export.add_argument('--include-response', action='store_true')
    export.add_argument('--checksum', action='store_true',
                        help='Also create OUTPUT.sha256 without overwriting files')
    verify = sub.add_parser('verify-export', help='Check a JSON export against its .sha256 file')
    verify.add_argument('path', type=Path)
    sub.add_parser('list')
    sub.add_parser('audit')
    analyze = sub.add_parser('analyze')
    analyze.add_argument('id', type=int)
    analyze.add_argument('--module', choices=sorted(REGISTRY), default='stats')
    ask = sub.add_parser('ask')
    ask.add_argument('id', type=int)
    ask.add_argument('question')
    ask.add_argument('--model', required=True)
    ask.add_argument('--adapter', choices=adapters.NAMES, default='ollama')
    ask.add_argument('--allow-local', action='store_true')
    args = p.parse_args(argv)
    if args.action == 'adapter-list':
        print(json.dumps(adapters.describe(), indent=2))
        return 0
    if args.action == 'adapter-check':
        try:
            adapters.check(args.adapter, args.model)
            if not args.allow_local:
                raise PermissionError(
                    'Use --allow-local for a synthetic adapter check')
            if not adapters.supports(args.adapter, args.modality):
                raise ValueError('Selected adapter does not support this modality')
            if args.modality == 'vision':
                generate(
                    args.adapter, args.model, 'Name the dominant color.',
                    image=images.synthetic_red_square().data)
            else:
                generate(args.adapter, args.model, 'Reply with the word ODIS.')
            print(json.dumps({
                'adapter': args.adapter, args.modality: 'passed'}))
            return 0
        except PermissionError as exc:
            print(exc, file=sys.stderr)
            return 1
        except (ValueError, OSError, http.client.HTTPException, TimeoutError):
            print('Local adapter check failed', file=sys.stderr)
            return 1
    if args.action == 'agent-heartbeat':
        try:
            print(collector.heartbeat(args.credential, args.port))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'log-watch':
        try:
            limits = watch.parse_limits(args.kind, args.max)
            if args.stop_on_alert and not limits:
                raise ValueError('--stop-on-alert requires at least one --max')
            if args.summary_output is not None and args.polls is None:
                raise ValueError('--summary-output requires --polls')
            if args.checksum and args.summary_output is None:
                raise ValueError('--checksum requires --summary-output')
            watch.validate_session_output(args.summary_output, args.checksum)
            alerted = False
            session = watch.Session(args.kind, args.from_start, limits)
            for report in watch.reports(args.path, args.kind, args.from_start,
                                        args.interval, args.polls, limits):
                session.add(report)
                print(json.dumps(report), flush=True)
                if report.get('exceeded'):
                    alerted = True
                    if args.stop_on_alert:
                        if args.summary_output is not None:
                            print(watch.export_session(
                                session, 'alert', args.summary_output, args.checksum),
                                file=sys.stderr)
                        return 2
            if args.summary_output is not None:
                print(watch.export_session(
                    session, 'polls', args.summary_output, args.checksum),
                    file=sys.stderr)
            return 2 if alerted else 0
        except KeyboardInterrupt:
            return 130
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'log-summary':
        try:
            print(logs.summarize(args.path, args.max_bytes))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'watch-session-compare':
        try:
            print(watch.compare_sessions(
                args.baseline, args.current, args.require_checksums))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'watch-session-compare-export':
        try:
            print(watch.export_session_comparison(
                args.baseline, args.current, args.output, args.checksum,
                args.expect_baseline_sha256, args.expect_current_sha256,
                args.require_checksums))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'watch-session-compare-check':
        try:
            counter_limits = watch.parse_increase_limits(args.max_counter_increase)
            scalar_limits = {
                'lines_delta': args.max_lines_increase,
                'alert_polls_delta': args.max_alert_polls_increase,
            }
            if not counter_limits and all(value is None for value in scalar_limits.values()):
                raise ValueError('Choose at least one watch-session increase limit')
            if any(value is not None and value < 0 for value in scalar_limits.values()):
                raise ValueError('Watch-session increase limits must be non-negative')
            output = watch.compare_sessions(
                args.baseline, args.current, args.require_checksums)
            report = json.loads(output)
            field = logs.KINDS[report['kind']][0] + '_deltas'
            if not set(counter_limits) <= set(report[field]):
                raise ValueError('Counter limits do not match the watch-session kind')
            print(output)
            exceeded = any(
                report[name] > limit for name, limit in scalar_limits.items()
                if limit is not None)
            exceeded = exceeded or any(
                report[field][name] > limit
                for name, limit in counter_limits.items())
            return 2 if exceeded else 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'auth-log-summary':
        try:
            print(logs.auth_summary(args.path, args.max_bytes))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'firewall-log-summary':
        try:
            print(logs.firewall_summary(args.path, args.max_bytes))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'firewall-log-check':
        try:
            limits = {
                name: getattr(args, f'max_{name}')
                for name in ('allow', 'block', 'reject', 'audit', 'unknown')
            }
            if all(value is None for value in limits.values()):
                raise ValueError('Choose at least one UFW action limit')
            if any(value is not None and value < 0
                   for value in limits.values()):
                raise ValueError('UFW action limits must be non-negative')
            output = logs.firewall_summary(args.path, args.max_bytes)
            print(output)
            counts = json.loads(output)['firewall']
            attention = any(
                limit is not None and counts[name] > limit
                for name, limit in limits.items())
            return 2 if attention else 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'firewall-log-summary-export':
        try:
            print(logs.export_firewall_summary(
                args.path, args.output, args.max_bytes, args.checksum,
                args.expect_sha256))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'firewall-log-compare':
        try:
            print(logs.compare_firewall(
                args.baseline, args.current, args.max_bytes))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'firewall-log-compare-check':
        try:
            limits = {
                name: getattr(args, f'max_{name}_increase')
                for name in ('allow', 'block', 'reject', 'audit', 'unknown')
            }
            if all(value is None for value in limits.values()):
                raise ValueError('Choose at least one UFW action increase limit')
            if any(value is not None and value < 0
                   for value in limits.values()):
                raise ValueError(
                    'UFW action increase limits must be non-negative')
            output = logs.compare_firewall(
                args.baseline, args.current, args.max_bytes)
            print(output)
            deltas = json.loads(output)['firewall_deltas']
            attention = any(
                limit is not None and deltas[name] > limit
                for name, limit in limits.items())
            return 2 if attention else 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'firewall-log-compare-export':
        try:
            print(logs.export_firewall_comparison(
                args.baseline, args.current, args.output,
                args.max_bytes, args.checksum,
                args.expect_baseline_sha256, args.expect_current_sha256))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'auth-log-check':
        try:
            limits = {
                'failed': args.max_failed,
                'invalid_user': args.max_invalid_user,
                'accepted': args.max_accepted,
            }
            if any(value is not None and value < 0
                   for value in limits.values()):
                raise ValueError(
                    'Authentication outcome limits must be non-negative')
            output = logs.auth_summary(args.path, args.max_bytes)
            print(output)
            counts = json.loads(output)['authentication']
            attention = any(
                limit is not None and counts[name] > limit
                for name, limit in limits.items())
            return 2 if attention else 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'auth-log-summary-export':
        try:
            print(logs.export_auth_summary(
                args.path, args.output, args.max_bytes, args.checksum,
                args.expect_sha256))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'auth-log-compare':
        try:
            print(logs.compare_auth(
                args.baseline, args.current, args.max_bytes))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'auth-log-compare-check':
        try:
            limits = {
                'failed': args.max_failed_increase,
                'invalid_user': args.max_invalid_user_increase,
                'accepted': args.max_accepted_increase,
            }
            if any(value is not None and value < 0
                   for value in limits.values()):
                raise ValueError(
                    'Authentication outcome increase limits must be non-negative')
            output = logs.compare_auth(
                args.baseline, args.current, args.max_bytes)
            print(output)
            deltas = json.loads(output)['authentication_deltas']
            attention = any(
                limit is not None and deltas[name] > limit
                for name, limit in limits.items())
            return 2 if attention else 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'auth-log-compare-export':
        try:
            print(logs.export_auth_comparison(
                args.baseline, args.current, args.output,
                args.max_bytes, args.checksum,
                args.expect_baseline_sha256, args.expect_current_sha256))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'access-log-summary':
        try:
            print(logs.access_summary(args.path, args.max_bytes))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'access-log-check':
        try:
            if args.max_5xx < 0 or (args.max_4xx is not None and args.max_4xx < 0):
                raise ValueError('HTTP status thresholds must be non-negative')
            output = logs.access_summary(args.path, args.max_bytes)
            print(output)
            statuses = json.loads(output)['statuses']
            attention = statuses['5xx'] > args.max_5xx
            if args.max_4xx is not None:
                attention = attention or statuses['4xx'] > args.max_4xx
            return 2 if attention else 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'access-log-summary-export':
        try:
            print(logs.export_access_summary(
                args.path, args.output, args.max_bytes, args.checksum,
                args.expect_sha256))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'access-log-compare':
        try:
            print(logs.compare_access(
                args.baseline, args.current, args.max_bytes))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'access-log-compare-check':
        try:
            if (args.max_5xx_increase < 0 or
                    (args.max_4xx_increase is not None and
                     args.max_4xx_increase < 0)):
                raise ValueError(
                    'HTTP status increase limits must be non-negative')
            output = logs.compare_access(
                args.baseline, args.current, args.max_bytes)
            print(output)
            deltas = json.loads(output)['status_deltas']
            attention = deltas['5xx'] > args.max_5xx_increase
            if args.max_4xx_increase is not None:
                attention = (
                    attention or
                    deltas['4xx'] > args.max_4xx_increase)
            return 2 if attention else 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'access-log-compare-export':
        try:
            print(logs.export_access_comparison(
                args.baseline, args.current, args.output,
                args.max_bytes, args.checksum,
                args.expect_baseline_sha256, args.expect_current_sha256))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'log-check':
        try:
            output = logs.summarize(args.path, args.max_bytes)
            print(output)
            levels = json.loads(output)['levels']
            return 2 if levels['critical'] or levels['error'] else 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'log-compare':
        try:
            print(logs.compare(args.baseline, args.current, args.max_bytes))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'log-compare-check':
        try:
            output = logs.compare(args.baseline, args.current, args.max_bytes)
            print(output)
            deltas = json.loads(output)['level_deltas']
            return 2 if deltas['critical'] > 0 or deltas['error'] > 0 else 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'log-compare-export':
        try:
            print(logs.export_comparison(
                args.baseline, args.current, args.output,
                args.max_bytes, args.checksum,
                args.expect_baseline_sha256, args.expect_current_sha256))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'log-summary-export':
        try:
            print(logs.export_summary(
                args.path, args.output, args.max_bytes, args.checksum,
                args.expect_sha256))
            return 0
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'serve':
        token = os.getenv('ODIS_API_TOKEN', '')
        try:
            api.validate_port(args.port)
            api.validate_token(token)
            with closing(connect(args.home)) as db:
                db.commit()
            api.serve(args.home / 'memory.sqlite3', args.port, token, VERSION)
            return 0
        except (ValueError, OSError, sqlite3.Error) as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action == 'verify-export':
        try:
            print(history.verify_export(args.path))
            return 0
        except (ValueError, OSError) as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.action in ('image-preview', 'vision'):
        try:
            if args.action == 'vision' and args.save_response and not args.record:
                raise ValueError('--save-response requires --record')
            snapshot = images.load(args.path)
        except OSError:
            print('Cannot read PNG', file=sys.stderr)
            return 1
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        try:
            if args.action == 'image-preview':
                result = snapshot.describe()
            else:
                if not adapters.supports(args.adapter, 'vision'):
                    raise ValueError('Selected adapter does not support vision')
                result = snapshot.review(args.model, args.question, args.adapter)
                if args.allow_local or args.approve is not None:
                    if not args.allow_local or args.approve != result['request_sha256']:
                        raise PermissionError('Use --allow-local and --approve with request_sha256')
                    answer = generate(
                        args.adapter, args.model, args.question, image=snapshot.data)
                    result = {'response': answer}
                    if args.record:
                        with closing(connect(args.home)) as db, db:
                            result['run'] = history.record_vision(
                                db, args.model, answer if args.save_response else None,
                                args.adapter)
            print(json.dumps(result, indent=2))
            return 0
        except (ValueError, OSError, sqlite3.Error, http.client.HTTPException) as exc:
            print(exc, file=sys.stderr)
            return 1
    db = connect(args.home)
    try:
        try:
            output = run(db, args)
        except coordinator.Cancelled:
            db.rollback()
            db.execute("INSERT INTO audit(action,result) VALUES ('sequence','cancelled')")
            db.commit()
            print('Sequence cancelled', file=sys.stderr)
            return 130
        except (ValueError, OSError, http.client.HTTPException, OverflowError) as exc:
            db.rollback()
            result = 'denied' if isinstance(exc, PermissionError) else 'error'
            db.execute('INSERT INTO audit(action,result) VALUES (?,?)', (args.action, result))
            db.commit()
            print(exc, file=sys.stderr)
            return 1
        exit_code = 0
        audit_result = 'ok'
        if args.action == 'asset-check':
            summary = json.loads(output)
            if summary['stale'] or summary['never']:
                exit_code = 2
                audit_result = 'attention'
        db.execute('INSERT INTO audit(action,result) VALUES (?,?)',
                   (args.action, audit_result))
        db.commit()
        if output is not None:
            print(output)
        return exit_code
    finally:
        db.close()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
