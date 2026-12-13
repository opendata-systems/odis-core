"""Explicit local history for successful, approved model runs."""
import json
import os
from pathlib import Path
import tempfile


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS runs(
        id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL, model TEXT NOT NULL,
        created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, response TEXT,
        kind TEXT NOT NULL DEFAULT 'plan'
    )""")
    columns = {row[1] for row in db.execute('PRAGMA table_info(runs)')}
    if 'kind' not in columns:
        db.execute("ALTER TABLE runs ADD COLUMN kind TEXT NOT NULL DEFAULT 'plan'")


def record_vision(db, model, response=None):
    """Record no image or prompt metadata. Plan ID zero is private storage detail."""
    return db.execute('''INSERT INTO runs(plan_id,model,response,kind)
                         VALUES (0,?,?,\'vision\')''', (model, response)).lastrowid


def _slots(ids):
    if not 1 <= len(ids) <= 50 or len(ids) != len(set(ids)):
        raise ValueError('Choose 1–50 distinct run IDs')
    return ','.join('?' for _ in ids)


def clear_responses(db, ids, confirm=False):
    slots = _slots(ids)
    if confirm:
        db.execute('BEGIN IMMEDIATE')
    rows = db.execute(f'''SELECT id, response IS NOT NULL FROM runs
                          WHERE id IN ({slots}) ORDER BY id''', ids).fetchall()
    if len(rows) != len(ids):
        raise ValueError('Unknown run ID')
    affected = [key for key, present in rows if present]
    if confirm and affected:
        db.execute(f'UPDATE runs SET response=NULL WHERE id IN ({slots}) AND response IS NOT NULL', ids)
    return json.dumps({'mode': 'cleared' if confirm else 'preview', 'run_ids': affected})


def _rows(db, ids, include_response, before=None, limit=50, kind=None):
    columns = 'id,kind,plan_id,model,created_utc'
    if ids is None:
        if (not 1 <= limit <= 50 or (before is not None and before < 1)
                or kind not in (None, 'plan', 'vision')):
            raise ValueError('Use a limit of 1–50 and a positive cursor')
        clauses = []
        params = []
        if before is not None:
            clauses.append('id < ?')
            params.append(before)
        if kind is not None:
            clauses.append('kind = ?')
            params.append(kind)
        where = '' if not clauses else 'WHERE ' + ' AND '.join(clauses)
        cursor = db.execute(f'SELECT {columns} FROM runs {where} ORDER BY id DESC LIMIT ?',
                            (*params, limit))
    else:
        if include_response:
            columns += ',response'
        slots = _slots(ids)
        cursor = db.execute(f'SELECT {columns} FROM runs WHERE id IN ({slots}) ORDER BY id', ids)
    names = columns.split(',')
    count = 0
    for row in cursor:
        count += 1
        item = dict(zip(names, row))
        if item['kind'] == 'vision':
            item['plan_id'] = None
        yield item
    if ids is not None and count != len(ids):
        raise ValueError('Unknown run ID')


def records(db, ids=None, include_response=False, *, before=None, limit=50, kind=None):
    rows = list(_rows(db, ids, include_response, before, limit, kind))
    return json.dumps(rows, ensure_ascii=False, indent=2)


def export_file(db, ids, include_response, path):
    """Publish a complete JSON array without replacing an existing destination."""
    if path.suffix.lower() != '.json':
        raise ValueError('Choose a new .json file')
    _slots(ids)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.odis-') as folder:
        staged = Path(folder) / 'runs.json'
        with open(staged, 'x', encoding='utf-8',
                         opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            out.write('[\n')
            for index, row in enumerate(_rows(db, ids, include_response)):
                if index:
                    out.write(',\n')
                json.dump(row, out, ensure_ascii=False)
            out.write('\n]\n')
        try:
            os.link(staged, path)
        except FileExistsError:
            raise ValueError('Destination exists. Choose a new .json file.') from None
    return f'Exported {len(ids)} run(s)'
