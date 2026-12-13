"""Offline PNG review. Rebuild a bounded, metadata-free in-memory snapshot."""
from dataclasses import dataclass
import hashlib
import json
import struct
import zlib

from modules.ollama import check_model

LIMIT = 4 * 1024 * 1024
SIGNATURE = b'\x89PNG\r\n\x1a\n'


@dataclass(frozen=True)
class Snapshot:
    width: int
    height: int
    data: bytes

    def review(self, model, question, adapter='ollama'):
        check_model(model)
        if not question.strip() or len(question.encode()) > 32768:
            raise ValueError('Specify a nonempty question up to 32 KiB')
        request = dict(image=self.describe(), model=model, prompt=question)
        # Preserve every existing Ollama approval digest while binding newly
        # supported transports into their own reviewed request.
        if adapter != 'ollama':
            request['adapter'] = adapter
        encoded = json.dumps(request, sort_keys=True, separators=(',', ':')).encode()
        return dict(request, request_sha256=hashlib.sha256(encoded).hexdigest())

    def describe(self):
        return dict(format='PNG', width=self.width, height=self.height,
                    bytes=len(self.data), sha256=hashlib.sha256(self.data).hexdigest())


def _chunk(kind, body):
    return (struct.pack('>I', len(body)) + kind + body +
            struct.pack('>I', zlib.crc32(kind + body)))


def synthetic_red_square():
    """Build the fixed metadata-free PNG used by explicit vision smoke checks."""
    width = height = 64
    header = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    rows = (b'\0' + b'\xff\0\0' * width) * height
    data = (SIGNATURE + _chunk(b'IHDR', header) +
            _chunk(b'IDAT', zlib.compress(rows)) + _chunk(b'IEND', b''))
    return Snapshot(width, height, data)


def load(path):
    if not path.is_file():
        raise ValueError('Select a regular PNG file')
    with path.open('rb') as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT or not raw.startswith(SIGNATURE):
        raise ValueError('Choose a PNG up to 4 MiB')
    offset = len(SIGNATURE)
    header = None
    compressed = bytearray()
    for _ in range(4096):
        if offset + 12 > len(raw):
            raise ValueError('Incomplete PNG')
        size, kind = struct.unpack_from('>I4s', raw, offset)
        end = offset + 8 + size
        if end + 4 > len(raw) or not kind.isalpha():
            raise ValueError('Invalid PNG chunk')
        body = raw[offset + 8:end]
        if zlib.crc32(kind + body) != struct.unpack_from('>I', raw, end)[0]:
            raise ValueError('PNG checksum mismatch')
        offset = end + 4
        if header is None:
            if kind != b'IHDR' or size != 13:
                raise ValueError('Missing PNG header')
            width, height, depth, color, method, filtering, interlace = struct.unpack('>IIBBBBB', body)
            if not (1 <= width <= 2048 and 1 <= height <= 2048):
                raise ValueError('Dimensions must be 1–2048 pixels per side')
            if depth != 8 or color not in (2, 6) or method or filtering or interlace:
                raise ValueError('Use non-interlaced 8-bit RGB or RGBA')
            header = body
        elif kind == b'IDAT':
            compressed.extend(body)
        elif kind == b'IEND':
            if size or offset != len(raw):
                raise ValueError('Unexpected data at PNG end')
            break
        elif kind[:1].isupper() or kind in (b'acTL', b'fcTL', b'fdAT', b'tRNS'):
            raise ValueError('Unsupported PNG feature')
        # Discard ancillary metadata without decompressing it.
    else:
        raise ValueError('Too many PNG chunks')

    stride = 1 + width * (3 if color == 2 else 4)
    expected = height * stride
    decoder = zlib.decompressobj()
    try:
        pixels = decoder.decompress(compressed, expected + 1)
    except zlib.error as exc:
        raise ValueError('Corrupt PNG data') from exc
    if (len(pixels) != expected or not decoder.eof or decoder.unused_data
            or any(value > 4 for value in pixels[::stride])):
        raise ValueError('Invalid PNG rows')
    data = SIGNATURE + _chunk(b'IHDR', header) + _chunk(b'IDAT', zlib.compress(pixels)) + _chunk(b'IEND', b'')
    if len(data) > LIMIT:
        raise ValueError('Rebuilt PNG exceeds 4 MiB')
    return Snapshot(width, height, data)
