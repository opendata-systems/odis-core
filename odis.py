"""ODIS Core · private notebook and local inference."""
import argparse
import http.client
import json
import os
from pathlib import Path
import sqlite3
import sys

from modules import REGISTRY, documents, plans, history

VERSION = '0.4.0'


def generate(model, prompt):
    conn = http.client.HTTPConnection('127.0.0.1', 11434, timeout=90)
    try:
        payload = json.dumps(dict(model=model, prompt=prompt, stream=False))
        conn.request('POST', '/api/generate', payload, {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f'Ollama HTTP {response.status}. Check the installed model name.')
        raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("Ollama response exceeds 4 MB")
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get('response'), str):
            raise ValueError('Unexpected Ollama response')
        return data['response']
    finally:
        conn.close()


def run(db, args):
    if args.action == 'history':
        return history.records(db)
    if args.action == 'export':
        return history.records(db, args.ids, args.include_response)
    if args.action == 'plan':
        return plans.create(db, args.task, args.model, args.ids)
    if args.action == 'plans':
        rows = db.execute('SELECT id,created,task,note_ids FROM plans ORDER BY id DESC LIMIT 50')
        return '\n'.join(f'{i}  {ts}  {task}  {ids}' for i, ts, task, ids in rows)
    if args.action in ('preview', 'run'):
        model, prompt, digest = plans.load(db, args.id)
        if args.action == 'preview':
            return plans.preview(args.id, model, prompt, digest)
        if not args.allow_local or args.approve != digest:
            raise PermissionError('Use --allow-local and --approve with the full preview SHA-256')
        if args.save_response and not args.record:
            raise ValueError('--save-response requires --record')
        answer = generate(model, prompt)
        if args.record:
            db.execute('INSERT INTO runs(plan_id,model,response) VALUES (?,?,?)',
                       (args.id, model, answer if args.save_response else None))
        return answer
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
    return generate(args.model, f'Question: {args.question}\nNote for reference:\n{row[0]}')


def main(argv=None):
    p = argparse.ArgumentParser(prog='odis')
    p.add_argument('--version', action='version', version=VERSION)
    p.add_argument('--home', type=Path, default=Path(os.getenv('ODIS_HOME', '~/.odis')).expanduser())
    sub = p.add_subparsers(dest='action', required=True)
    sub.add_parser('add').add_argument('text')
    sub.add_parser('import').add_argument('path', type=Path)
    search = sub.add_parser('search')
    search.add_argument('query')
    search.add_argument('--limit', type=int, default=10)
    plan = sub.add_parser('plan', help='Save a local prompt for review')
    plan.add_argument('task', choices=sorted(plans.TASKS))
    plan.add_argument('ids', type=int, nargs='+')
    plan.add_argument('--model', required=True)
    sub.add_parser('plans')
    sub.add_parser('preview').add_argument('id', type=int)
    execute = sub.add_parser('run', help='Send a reviewed plan to local Ollama')
    execute.add_argument('id', type=int)
    execute.add_argument('--approve', help='Full SHA-256 from preview')
    execute.add_argument('--allow-local', action='store_true')
    execute.add_argument('--record', action='store_true')
    execute.add_argument('--save-response', action='store_true')
    sub.add_parser('history')
    export = sub.add_parser('export')
    export.add_argument('ids', type=int, nargs='+')
    export.add_argument('--include-response', action='store_true')
    sub.add_parser('list')
    sub.add_parser('audit')
    analyze = sub.add_parser('analyze')
    analyze.add_argument('id', type=int)
    analyze.add_argument('--module', choices=sorted(REGISTRY), default='stats')
    ask = sub.add_parser('ask')
    ask.add_argument('id', type=int)
    ask.add_argument('question')
    ask.add_argument('--model', required=True)
    ask.add_argument('--allow-local', action='store_true')
    args = p.parse_args(argv)
    args.home.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(args.home / 'memory.sqlite3')
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS audit(ts TEXT DEFAULT CURRENT_TIMESTAMP, action TEXT, result TEXT);
        """)
        documents.initialize(db)
        plans.initialize(db)
        history.initialize(db)
        try:
            output = run(db, args)
        except (ValueError, OSError, http.client.HTTPException, OverflowError) as exc:
            db.rollback()
            result = 'denied' if isinstance(exc, PermissionError) else 'error'
            db.execute('INSERT INTO audit(action,result) VALUES (?,?)', (args.action, result))
            db.commit()
            print(exc, file=sys.stderr)
            return 1
        db.execute("INSERT INTO audit(action,result) VALUES (?, 'ok')", (args.action,))
        db.commit()
        print(output)
        return 0
    finally:
        db.close()


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, sqlite3.Error) as exc:
        sys.exit(str(exc))
