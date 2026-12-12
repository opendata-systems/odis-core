"""Local text snapshots. Line numbers refer to the stored copy."""
import hashlib
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS documents(
        note_id INTEGER PRIMARY KEY REFERENCES notes(id),
        name TEXT NOT NULL,
        digest TEXT NOT NULL UNIQUE
    )""")


def ingest(db, path: Path):
    if path.suffix.lower() not in {'.md', '.txt'} or not path.is_file():
        raise ValueError('Choose a .txt or .md file')
    with path.open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('Document exceeds 2 MiB')
    text = data.decode('utf-8-sig')
    if not text.strip() or '\x00' in text:
        raise ValueError('Expected nonempty text')
    digest = hashlib.sha256(data).hexdigest()
    db.execute('BEGIN IMMEDIATE')
    previous = db.execute('SELECT note_id FROM documents WHERE digest=?', (digest,)).fetchone()
    if previous:
        return f'Already imported as note {previous[0]}'
    key = db.execute('INSERT INTO notes(body) VALUES (?)', (text,)).lastrowid
    db.execute('INSERT INTO documents VALUES (?,?,?)', (key, path.name, digest))
    return f'Imported {path.name} as note {key}'


def search(db, query, limit):
    term = query.strip().casefold()
    if not term or len(term) > 256 or not 1 <= limit <= 100:
        raise ValueError('Use 1–256 search characters and a limit of 1–100')
    rows = db.execute("""SELECT n.id, d.name, n.body FROM notes n
                         LEFT JOIN documents d ON n.id=d.note_id ORDER BY n.id DESC""")
    hits = []
    for key, name, body in rows:
        for number, line in enumerate(body.splitlines(), 1):
            offset = line.casefold().find(term)
            if offset < 0:
                continue
            start = max(0, offset - 60)
            excerpt = line[start:offset + len(term) + 90]
            hits.append(f'[{key}] {name or "note"}:{number}  {excerpt}')
            if len(hits) == limit:
                return '\n'.join(hits)
    return '\n'.join(hits) or 'No matches'
