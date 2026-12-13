"""Minimal local asset registry and heartbeat state."""
import hashlib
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
