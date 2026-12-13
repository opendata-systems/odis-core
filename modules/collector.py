"""One-shot same-host heartbeat client using a protected credential file."""
import http.client
import json
import os
from pathlib import Path
import secrets
import stat

from modules.api import validate_port


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON name')
        result[key] = value
    return result


def _json(raw, error):
    try:
        return json.loads(raw, object_pairs_hook=_unique_object)
    except (UnicodeError, ValueError):
        raise ValueError(error) from None


def _credential(path):
    path = Path(path)
    flags = os.O_RDONLY
    if hasattr(os, 'O_NOFOLLOW'):
        flags |= os.O_NOFOLLOW
    if hasattr(os, 'O_NONBLOCK'):
        flags |= os.O_NONBLOCK
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
                raise ValueError('Invalid collector credential')
            if os.name == 'posix' and info.st_mode & 0o077:
                raise ValueError('Collector credential must not be accessible by group or others')
            raw = stream.read(4097)
    except ValueError:
        raise
    except OSError:
        raise ValueError('Cannot read collector credential') from None
    if len(raw) > 4096:
        raise ValueError('Invalid collector credential')
    data = _json(raw, 'Invalid collector credential')
    if not isinstance(data, dict) or set(data) != {'asset', 'token'}:
        raise ValueError('Invalid collector credential')
    asset = data['asset']
    token = data['token']
    if type(asset) is not int or not 1 <= asset <= 9223372036854775807:
        raise ValueError('Invalid collector credential')
    if not isinstance(token, str):
        raise ValueError('Invalid collector credential')
    try:
        encoded = token.encode('ascii')
    except UnicodeEncodeError:
        raise ValueError('Invalid collector credential') from None
    if not 32 <= len(encoded) <= 256 or any(byte < 33 or byte > 126 for byte in encoded):
        raise ValueError('Invalid collector credential')
    return asset, token


def _valid_reply(status, data, asset):
    if not isinstance(data, dict) or set(data) != {
            'asset', 'received_utc', 'accepted', 'duplicate'}:
        return False
    if data['asset'] != asset or not isinstance(data['received_utc'], str):
        return False
    if status == 202:
        return data['accepted'] is True and data['duplicate'] is False
    if status == 200:
        return data['accepted'] is False and data['duplicate'] is True
    return False


def heartbeat(path, port=8765):
    validate_port(port)
    asset, token = _credential(path)
    key = secrets.token_urlsafe(32)
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        connection.request('POST', f'/v1/assets/{asset}/heartbeat', b'', {
            'Authorization': 'Bearer ' + token,
            'Idempotency-Key': key,
        })
        response = connection.getresponse()
        raw = response.read(4097)
    except (OSError, http.client.HTTPException):
        raise ValueError('Cannot reach local ODIS API') from None
    finally:
        connection.close()
    if len(raw) > 4096:
        raise ValueError('Invalid local ODIS response')
    data = _json(raw, 'Invalid local ODIS response')
    if response.status == 401:
        raise ValueError('Collector credential rejected')
    if not _valid_reply(response.status, data, asset):
        raise ValueError('Invalid local ODIS response')
    return f'Heartbeat accepted for asset {asset}'
