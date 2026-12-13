"""Minimal local asset registry and heartbeat state."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS assets(
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
        created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        token_hash TEXT, token_created_utc TEXT
    );
    CREATE TABLE IF NOT EXISTS heartbeats(
        id INTEGER PRIMARY KEY, asset_id INTEGER NOT NULL,
        received_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(asset_id) REFERENCES assets(id)
    );
    CREATE INDEX IF NOT EXISTS heartbeats_asset_time
        ON heartbeats(asset_id, received_utc DESC);
    CREATE TABLE IF NOT EXISTS heartbeat_receipts(
        asset_id INTEGER NOT NULL, key_hash TEXT NOT NULL,
        heartbeat_id INTEGER NOT NULL,
        PRIMARY KEY(asset_id, key_hash),
        FOREIGN KEY(asset_id) REFERENCES assets(id),
        FOREIGN KEY(heartbeat_id) REFERENCES heartbeats(id)
    );
    """)
    columns = {row[1] for row in db.execute('PRAGMA table_info(assets)')}
    if 'token_hash' not in columns:
        db.execute('ALTER TABLE assets ADD COLUMN token_hash TEXT')
    if 'token_created_utc' not in columns:
        db.execute('ALTER TABLE assets ADD COLUMN token_created_utc TEXT')


def _name(value):
    if (not value or value != value.strip() or len(value) > 128
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError('Asset name must be 1–128 characters without controls')
    return value


def add(db, name):
    name = _name(name)
    if db.execute('SELECT 1 FROM assets WHERE name=?', (name,)).fetchone():
        raise ValueError('Asset name already exists')
    try:
        key = db.execute('INSERT INTO assets(name) VALUES (?)', (name,)).lastrowid
    except sqlite3.IntegrityError:
        raise ValueError('Asset name already exists') from None
    return json.dumps({'asset': key, 'name': name}, ensure_ascii=False)


def heartbeat(db, asset_id):
    if not db.execute('SELECT 1 FROM assets WHERE id=?', (asset_id,)).fetchone():
        raise ValueError('Asset not found')
    key = db.execute('INSERT INTO heartbeats(asset_id) VALUES (?)', (asset_id,)).lastrowid
    received = db.execute('SELECT received_utc FROM heartbeats WHERE id=?', (key,)).fetchone()[0]
    return json.dumps({'asset': asset_id, 'received_utc': received})


def heartbeat_history(db, asset_id, before=None, limit=50):
    """Return a stable metadata-only page of one asset's heartbeat events."""
    if not 1 <= asset_id <= 9223372036854775807:
        raise ValueError('Asset not found')
    if not 1 <= limit <= 50:
        raise ValueError('Heartbeat history limit must be 1–50')
    if before is not None and not 1 <= before <= 9223372036854775807:
        raise ValueError('Heartbeat history cursor must be positive')
    if not db.execute('SELECT 1 FROM assets WHERE id=?', (asset_id,)).fetchone():
        raise ValueError('Asset not found')
    rows = db.execute('''SELECT id,asset_id,received_utc FROM heartbeats
                         WHERE asset_id=? AND (? IS NULL OR id < ?)
                         ORDER BY id DESC LIMIT ?''',
                      (asset_id, before, before, limit))
    result = [dict(zip(('id', 'asset', 'received_utc'), row)) for row in rows]
    return json.dumps(result, ensure_ascii=False, indent=2)


def heartbeat_gaps(db, asset_id, longer_than=300, before=None, limit=50):
    """Page through intervals between sequential heartbeat events."""
    if not 1 <= asset_id <= 9223372036854775807:
        raise ValueError('Asset not found')
    if not 1 <= longer_than <= 86400:
        raise ValueError('Gap threshold must be 1–86400 seconds')
    if not 1 <= limit <= 50:
        raise ValueError('Heartbeat gap limit must be 1–50')
    if before is not None and not 1 <= before <= 9223372036854775807:
        raise ValueError('Heartbeat gap cursor must be positive')
    if not db.execute('SELECT 1 FROM assets WHERE id=?', (asset_id,)).fetchone():
        raise ValueError('Asset not found')
    rows = db.execute('''
        WITH ordered AS (
            SELECT id AS to_id, received_utc AS to_utc,
                   LAG(id) OVER (ORDER BY id) AS from_id,
                   LAG(received_utc) OVER (ORDER BY id) AS from_utc
            FROM heartbeats WHERE asset_id=?
        ), measured AS (
            SELECT from_id,from_utc,to_id,to_utc,
                   CAST(strftime('%s',to_utc) AS INTEGER)
                     - CAST(strftime('%s',from_utc) AS INTEGER) AS gap_seconds
            FROM ordered WHERE from_id IS NOT NULL
        )
        SELECT from_id,from_utc,to_id,to_utc,gap_seconds
        FROM measured
        WHERE gap_seconds > ? AND (? IS NULL OR to_id < ?)
        ORDER BY to_id DESC LIMIT ?
    ''', (asset_id, longer_than, before, before, limit))
    keys = ('from_id', 'from_utc', 'to_id', 'to_utc', 'gap_seconds')
    result = [{'asset': asset_id, **dict(zip(keys, row))} for row in rows]
    return json.dumps(result, ensure_ascii=False, indent=2)


def _all_heartbeat_gaps(db, asset_id, longer_than):
    rows = db.execute('''
        WITH ordered AS (
            SELECT id AS to_id, received_utc AS to_utc,
                   LAG(id) OVER (ORDER BY id) AS from_id,
                   LAG(received_utc) OVER (ORDER BY id) AS from_utc
            FROM heartbeats WHERE asset_id=?
        ), measured AS (
            SELECT from_id,from_utc,to_id,to_utc,
                   CAST(strftime('%s',to_utc) AS INTEGER)
                     - CAST(strftime('%s',from_utc) AS INTEGER) AS gap_seconds
            FROM ordered WHERE from_id IS NOT NULL
        )
        SELECT from_id,from_utc,to_id,to_utc,gap_seconds
        FROM measured WHERE gap_seconds > ? ORDER BY to_id DESC
    ''', (asset_id, longer_than))
    keys = ('from_id', 'from_utc', 'to_id', 'to_utc', 'gap_seconds')
    return [{'asset': asset_id, **dict(zip(keys, row))} for row in rows]


def heartbeat_summary(db, asset_id, longer_than=300):
    """Summarize one asset's event coverage and thresholded gap signals."""
    if not 1 <= asset_id <= 9223372036854775807:
        raise ValueError('Asset not found')
    if not 1 <= longer_than <= 86400:
        raise ValueError('Gap threshold must be 1–86400 seconds')
    if not db.execute('SELECT 1 FROM assets WHERE id=?', (asset_id,)).fetchone():
        raise ValueError('Asset not found')
    count = db.execute(
        'SELECT COUNT(*) FROM heartbeats WHERE asset_id=?', (asset_id,)).fetchone()[0]
    first = db.execute('''SELECT received_utc FROM heartbeats
                          WHERE asset_id=? ORDER BY id LIMIT 1''',
                       (asset_id,)).fetchone()
    last = db.execute('''SELECT received_utc FROM heartbeats
                         WHERE asset_id=? ORDER BY id DESC LIMIT 1''',
                      (asset_id,)).fetchone()
    positive_gaps = _all_heartbeat_gaps(db, asset_id, 0)
    result = {
        'asset': asset_id,
        'longer_than': longer_than,
        'heartbeat_count': count,
        'first_received_utc': first[0] if first else None,
        'last_received_utc': last[0] if last else None,
        'gap_count': sum(row['gap_seconds'] > longer_than for row in positive_gaps),
        'longest_gap_seconds': max(
            (row['gap_seconds'] for row in positive_gaps), default=None),
    }
    return json.dumps(result, ensure_ascii=False, indent=2)


def authenticated_heartbeat(db, asset_id, token, idempotency_key):
    """Record one authenticated heartbeat, or return its prior receipt."""
    token_hash = hashlib.sha256(token.encode('ascii')).hexdigest()
    key_hash = hashlib.sha256(idempotency_key.encode('ascii')).hexdigest()
    db.execute('BEGIN IMMEDIATE')
    row = db.execute('SELECT token_hash FROM assets WHERE id=?', (asset_id,)).fetchone()
    stored = '' if row is None or row[0] is None else row[0]
    if not hmac.compare_digest(stored, token_hash):
        raise PermissionError('Unauthorized collector')
    prior = db.execute('''SELECT heartbeats.received_utc
                          FROM heartbeat_receipts
                          JOIN heartbeats ON heartbeats.id=heartbeat_receipts.heartbeat_id
                          WHERE heartbeat_receipts.asset_id=?
                            AND heartbeat_receipts.key_hash=?''',
                       (asset_id, key_hash)).fetchone()
    if prior:
        return {'asset': asset_id, 'received_utc': prior[0],
                'accepted': False, 'duplicate': True}
    heartbeat_id = db.execute(
        'INSERT INTO heartbeats(asset_id) VALUES (?)', (asset_id,)).lastrowid
    received = db.execute(
        'SELECT received_utc FROM heartbeats WHERE id=?', (heartbeat_id,)).fetchone()[0]
    db.execute('''INSERT INTO heartbeat_receipts(asset_id,key_hash,heartbeat_id)
                  VALUES (?,?,?)''', (asset_id, key_hash, heartbeat_id))
    return {'asset': asset_id, 'received_utc': received,
            'accepted': True, 'duplicate': False}


def enroll(db, asset_id, path):
    """Rotate an asset token and publish it once without exposing it in output."""
    path = Path(path)
    if path.suffix.lower() != '.json':
        raise ValueError('Choose a new .json credential file')
    if not db.execute('SELECT 1 FROM assets WHERE id=?', (asset_id,)).fetchone():
        raise ValueError('Asset not found')
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode('ascii')).hexdigest()
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.odis-') as folder:
        staged = Path(folder) / 'agent.json'
        with open(staged, 'x', encoding='utf-8',
                  opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            json.dump({'asset': asset_id, 'token': token}, out)
            out.write('\n')
        db.execute('''UPDATE assets
                      SET token_hash=?, token_created_utc=CURRENT_TIMESTAMP
                      WHERE id=?''', (digest, asset_id))
        try:
            os.link(staged, path)
        except FileExistsError:
            raise ValueError('Credential destination exists. Choose a new .json file.') from None
    return f'Enrolled asset {asset_id}'


def assets(db, stale_after=300):
    if not 1 <= stale_after <= 86400:
        raise ValueError('Use a stale threshold of 1–86400 seconds')
    rows = db.execute('''
        WITH latest AS (
            SELECT asset_id, MAX(received_utc) AS last_seen_utc
            FROM heartbeats GROUP BY asset_id
        )
        SELECT assets.id, assets.name, latest.last_seen_utc,
               CASE
                   WHEN latest.last_seen_utc IS NULL THEN 'never'
                   WHEN strftime('%s','now') - strftime('%s',latest.last_seen_utc) > ?
                       THEN 'stale'
                   ELSE 'online'
               END
        FROM assets LEFT JOIN latest ON latest.asset_id=assets.id
        ORDER BY assets.id
    ''', (stale_after,))
    result = [dict(zip(('id', 'name', 'last_seen_utc', 'state'), row)) for row in rows]
    return json.dumps(result, ensure_ascii=False, indent=2)


def asset_summary(db, stale_after=300):
    """Return fleet heartbeat-state counts without asset names or credentials."""
    if not 1 <= stale_after <= 86400:
        raise ValueError('Use a stale threshold of 1–86400 seconds')
    row = db.execute('''
        WITH latest AS (
            SELECT asset_id, MAX(received_utc) AS last_seen_utc
            FROM heartbeats GROUP BY asset_id
        ), classified AS (
            SELECT CASE
                       WHEN latest.last_seen_utc IS NULL THEN 'never'
                       WHEN strftime('%s','now') - strftime('%s',latest.last_seen_utc) > ?
                           THEN 'stale'
                       ELSE 'online'
                   END AS state
            FROM assets LEFT JOIN latest ON latest.asset_id=assets.id
        )
        SELECT COUNT(*),
               COALESCE(SUM(state='online'),0),
               COALESCE(SUM(state='stale'),0),
               COALESCE(SUM(state='never'),0)
        FROM classified
    ''', (stale_after,)).fetchone()
    result = dict(zip(('asset_count', 'online', 'stale', 'never'), row))
    return json.dumps({'stale_after': stale_after, **result}, ensure_ascii=False, indent=2)


def asset_attention(db, stale_after=300):
    """Return only IDs and states for assets that require operator review."""
    if not 1 <= stale_after <= 86400:
        raise ValueError('Use a stale threshold of 1–86400 seconds')
    rows = db.execute('''
        WITH latest AS (
            SELECT asset_id, MAX(received_utc) AS last_seen_utc
            FROM heartbeats GROUP BY asset_id
        ), classified AS (
            SELECT assets.id,
                   CASE
                       WHEN latest.last_seen_utc IS NULL THEN 'never'
                       WHEN strftime('%s','now') - strftime('%s',latest.last_seen_utc) > ?
                           THEN 'stale'
                       ELSE 'online'
                   END AS state
            FROM assets LEFT JOIN latest ON latest.asset_id=assets.id
        )
        SELECT id,state FROM classified
        WHERE state IN ('stale','never') ORDER BY id
    ''', (stale_after,))
    attention = [dict(zip(('id', 'state'), row)) for row in rows]
    return json.dumps({'stale_after': stale_after, 'attention': attention},
                      ensure_ascii=False, indent=2)


def _file_digest(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _remove_own_link(staged, published):
    try:
        if os.path.samefile(staged, published):
            published.unlink()
    except FileNotFoundError:
        pass


def export_file(db, path, stale_after=300, checksum=False):
    """Export a secret-free asset-state snapshot without replacing files."""
    path = Path(path)
    if path.suffix.lower() != '.json':
        raise ValueError('Choose a new .json file')
    rows = json.loads(assets(db, stale_after))
    sidecar = Path(str(path) + '.sha256')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.odis-') as folder:
        staged = Path(folder) / 'assets.json'
        with open(staged, 'x', encoding='utf-8',
                  opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            json.dump({'stale_after': stale_after, 'assets': rows}, out,
                      ensure_ascii=False, indent=2)
            out.write('\n')
        staged_checksum = Path(folder) / 'assets.json.sha256'
        if checksum:
            with open(staged_checksum, 'x', encoding='ascii',
                      opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
                out.write(_file_digest(staged) + '\n')
        published = False
        try:
            os.link(staged, path)
            published = True
            if checksum:
                os.link(staged_checksum, sidecar)
        except FileExistsError:
            if published:
                _remove_own_link(staged, path)
            raise ValueError('Destination or checksum exists. Choose a new .json file.') from None
        except OSError:
            if published:
                _remove_own_link(staged, path)
            raise
    suffix = ' with SHA-256' if checksum else ''
    return f'Exported {len(rows)} asset(s){suffix}'


def export_asset_summary_file(db, path, stale_after=300, checksum=False):
    """Export fleet state counts without names, timestamps or credentials."""
    path = Path(path)
    if path.suffix.lower() != '.json':
        raise ValueError('Choose a new .json file')
    summary = json.loads(asset_summary(db, stale_after))
    sidecar = Path(str(path) + '.sha256')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.odis-') as folder:
        staged = Path(folder) / 'asset-summary.json'
        with open(staged, 'x', encoding='utf-8',
                  opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            json.dump(summary, out, ensure_ascii=False, indent=2)
            out.write('\n')
        staged_checksum = Path(folder) / 'asset-summary.json.sha256'
        if checksum:
            with open(staged_checksum, 'x', encoding='ascii',
                      opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
                out.write(_file_digest(staged) + '\n')
        published = False
        try:
            os.link(staged, path)
            published = True
            if checksum:
                os.link(staged_checksum, sidecar)
        except FileExistsError:
            if published:
                _remove_own_link(staged, path)
            raise ValueError('Destination or checksum exists. Choose a new .json file.') from None
        except OSError:
            if published:
                _remove_own_link(staged, path)
            raise
    suffix = ' with SHA-256' if checksum else ''
    return f'Exported asset summary{suffix}'


def export_asset_attention_file(db, path, stale_after=300, checksum=False):
    """Export the minimal attention queue without names or timestamps."""
    path = Path(path)
    if path.suffix.lower() != '.json':
        raise ValueError('Choose a new .json file')
    report = json.loads(asset_attention(db, stale_after))
    sidecar = Path(str(path) + '.sha256')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.odis-') as folder:
        staged = Path(folder) / 'asset-attention.json'
        with open(staged, 'x', encoding='utf-8',
                  opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            json.dump(report, out, ensure_ascii=False, indent=2)
            out.write('\n')
        staged_checksum = Path(folder) / 'asset-attention.json.sha256'
        if checksum:
            with open(staged_checksum, 'x', encoding='ascii',
                      opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
                out.write(_file_digest(staged) + '\n')
        published = False
        try:
            os.link(staged, path)
            published = True
            if checksum:
                os.link(staged_checksum, sidecar)
        except FileExistsError:
            if published:
                _remove_own_link(staged, path)
            raise ValueError('Destination or checksum exists. Choose a new .json file.') from None
        except OSError:
            if published:
                _remove_own_link(staged, path)
            raise
    suffix = ' with SHA-256' if checksum else ''
    return f'Exported asset attention queue{suffix}'


def export_heartbeat_file(db, asset_id, path, checksum=False):
    """Export one asset's event metadata without credentials or receipt hashes."""
    path = Path(path)
    if path.suffix.lower() != '.json':
        raise ValueError('Choose a new .json file')
    if not 1 <= asset_id <= 9223372036854775807 or not db.execute(
            'SELECT 1 FROM assets WHERE id=?', (asset_id,)).fetchone():
        raise ValueError('Asset not found')
    rows = [dict(zip(('id', 'asset', 'received_utc'), row)) for row in db.execute(
        '''SELECT id,asset_id,received_utc FROM heartbeats
           WHERE asset_id=? ORDER BY id DESC''', (asset_id,))]
    sidecar = Path(str(path) + '.sha256')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.odis-') as folder:
        staged = Path(folder) / 'heartbeats.json'
        with open(staged, 'x', encoding='utf-8',
                  opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            json.dump({'asset': asset_id, 'heartbeats': rows}, out,
                      ensure_ascii=False, indent=2)
            out.write('\n')
        staged_checksum = Path(folder) / 'heartbeats.json.sha256'
        if checksum:
            with open(staged_checksum, 'x', encoding='ascii',
                      opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
                out.write(_file_digest(staged) + '\n')
        published = False
        try:
            os.link(staged, path)
            published = True
            if checksum:
                os.link(staged_checksum, sidecar)
        except FileExistsError:
            if published:
                _remove_own_link(staged, path)
            raise ValueError('Destination or checksum exists. Choose a new .json file.') from None
        except OSError:
            if published:
                _remove_own_link(staged, path)
            raise
    suffix = ' with SHA-256' if checksum else ''
    return f'Exported {len(rows)} heartbeat(s){suffix}'


def export_heartbeat_gap_file(db, asset_id, path, longer_than=300, checksum=False):
    """Export one asset's complete thresholded gap report without secrets."""
    path = Path(path)
    if path.suffix.lower() != '.json':
        raise ValueError('Choose a new .json file')
    if not 1 <= asset_id <= 9223372036854775807 or not db.execute(
            'SELECT 1 FROM assets WHERE id=?', (asset_id,)).fetchone():
        raise ValueError('Asset not found')
    if not 1 <= longer_than <= 86400:
        raise ValueError('Gap threshold must be 1–86400 seconds')
    rows = _all_heartbeat_gaps(db, asset_id, longer_than)
    sidecar = Path(str(path) + '.sha256')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.odis-') as folder:
        staged = Path(folder) / 'heartbeat-gaps.json'
        with open(staged, 'x', encoding='utf-8',
                  opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            json.dump({'asset': asset_id, 'longer_than': longer_than, 'gaps': rows}, out,
                      ensure_ascii=False, indent=2)
            out.write('\n')
        staged_checksum = Path(folder) / 'heartbeat-gaps.json.sha256'
        if checksum:
            with open(staged_checksum, 'x', encoding='ascii',
                      opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
                out.write(_file_digest(staged) + '\n')
        published = False
        try:
            os.link(staged, path)
            published = True
            if checksum:
                os.link(staged_checksum, sidecar)
        except FileExistsError:
            if published:
                _remove_own_link(staged, path)
            raise ValueError('Destination or checksum exists. Choose a new .json file.') from None
        except OSError:
            if published:
                _remove_own_link(staged, path)
            raise
    suffix = ' with SHA-256' if checksum else ''
    return f'Exported {len(rows)} heartbeat gap(s){suffix}'


def export_heartbeat_summary_file(db, asset_id, path, longer_than=300, checksum=False):
    """Export one asset's thresholded coverage summary without secrets."""
    path = Path(path)
    if path.suffix.lower() != '.json':
        raise ValueError('Choose a new .json file')
    summary = json.loads(heartbeat_summary(db, asset_id, longer_than))
    sidecar = Path(str(path) + '.sha256')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.odis-') as folder:
        staged = Path(folder) / 'heartbeat-summary.json'
        with open(staged, 'x', encoding='utf-8',
                  opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
            json.dump(summary, out, ensure_ascii=False, indent=2)
            out.write('\n')
        staged_checksum = Path(folder) / 'heartbeat-summary.json.sha256'
        if checksum:
            with open(staged_checksum, 'x', encoding='ascii',
                      opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
                out.write(_file_digest(staged) + '\n')
        published = False
        try:
            os.link(staged, path)
            published = True
            if checksum:
                os.link(staged_checksum, sidecar)
        except FileExistsError:
            if published:
                _remove_own_link(staged, path)
            raise ValueError('Destination or checksum exists. Choose a new .json file.') from None
        except OSError:
            if published:
                _remove_own_link(staged, path)
            raise
    suffix = ' with SHA-256' if checksum else ''
    return f'Exported heartbeat summary{suffix}'
