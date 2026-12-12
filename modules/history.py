"""Explicit local history for successful, approved plan runs."""
import json


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS runs(
        id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL, model TEXT NOT NULL,
        created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, response TEXT
    )""")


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


def records(db, ids=None, include_response=False):
    columns = 'id,plan_id,model,created_utc'
    if include_response:
        columns += ',response'
    if ids is None:
        cursor = db.execute(f'SELECT {columns} FROM runs ORDER BY id DESC LIMIT 50')
    else:
        slots = _slots(ids)
        cursor = db.execute(f'SELECT {columns} FROM runs WHERE id IN ({slots}) ORDER BY id', ids)
    rows = [dict(zip(columns.split(','), row)) for row in cursor]
    if ids is not None and len(rows) != len(ids):
        raise ValueError('Unknown run ID')
    return json.dumps(rows, ensure_ascii=False, indent=2)
