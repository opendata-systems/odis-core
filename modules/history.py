"""Explicit local history for successful, approved model runs."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import tempfile


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS runs(
        id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL, model TEXT NOT NULL,
        created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, response TEXT,
        kind TEXT NOT NULL DEFAULT 'plan', adapter TEXT NOT NULL DEFAULT 'ollama'
    )""")
    columns = {row[1] for row in db.execute('PRAGMA table_info(runs)')}
    if 'kind' not in columns:
        db.execute("ALTER TABLE runs ADD COLUMN kind TEXT NOT NULL DEFAULT 'plan'")
    if 'adapter' not in columns:
        db.execute("ALTER TABLE runs ADD COLUMN adapter TEXT NOT NULL DEFAULT 'ollama'")


def record_vision(db, model, response=None, adapter='ollama'):
    """Record no image or prompt metadata. Plan ID zero is private storage detail."""
    return db.execute('''INSERT INTO runs(plan_id,model,response,kind,adapter)
                         VALUES (0,?,?,\'vision\',?)''',
                      (model, response, adapter)).lastrowid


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
    columns = 'id,kind,adapter,plan_id,model,created_utc'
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


def _digest(path):
    checksum = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
    return checksum.hexdigest()


def checksum_path(path):
    return Path(str(path) + '.sha256')


def _remove_own_link(staged, published):
    """Roll back only while the destination still names the staged inode."""
    try:
        if os.path.samefile(staged, published):
            published.unlink()
    except FileNotFoundError:
        pass


def verify_export(path):
    sidecar = checksum_path(path)
    if not path.is_file() or not sidecar.is_file():
        raise ValueError('Choose an export with its .sha256 file')
    try:
        expected = sidecar.read_text(encoding='ascii').strip()
    except UnicodeError:
        raise ValueError('Invalid export checksum') from None
    if len(expected) != 64 or any(c not in '0123456789abcdef' for c in expected):
        raise ValueError('Invalid export checksum')
    if not hmac.compare_digest(_digest(path), expected):
        raise ValueError('Export checksum does not match')
    return 'Export checksum verified'


def export_file(db, ids, include_response, path, checksum=False):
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
        staged_checksum = Path(folder) / 'runs.json.sha256'
        if checksum:
            with open(staged_checksum, 'x', encoding='ascii',
                      opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
                out.write(_digest(staged) + '\n')
        published = False
        try:
            os.link(staged, path)
            published = True
            if checksum:
                os.link(staged_checksum, checksum_path(path))
        except FileExistsError:
            if published:
                _remove_own_link(staged, path)
            raise ValueError('Destination or checksum exists. Choose a new .json file.') from None
        except OSError:
            if published:
                _remove_own_link(staged, path)
            raise
    suffix = ' with SHA-256' if checksum else ''
    return f'Exported {len(ids)} run(s){suffix}'
