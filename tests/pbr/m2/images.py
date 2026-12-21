"""Top-down, scene-linear float EXR evidence, display bytes and region statistics.

Diagnostic tests use host NumPy (BSD-3-Clause) for vectorized float64 reductions
and planar layout conversion. This adds a Python package and image-sized working
buffers to offline reporting only. The engine has no dependency on NumPy.
"""
import hashlib
from pathlib import Path
import struct
import zlib

import numpy as np


def _image(pixels, channels=(3, 4)):
    a = np.asarray(pixels)
    if a.ndim != 3 or a.shape[2] not in channels or not a.size or a.dtype.kind not in "fiu":
        raise ValueError("expected a nonempty H x W array with real color channels")
    return a


def _finite(a):
    if not np.isfinite(a).all():
        raise ValueError("nonfinite evidence")
    return a


def _attr(name, kind, value):
    return name + b'\0' + kind + b'\0' + struct.pack('<I', len(value)) + value


_MAGIC = struct.pack('<II', 20000630, 2)
_WINDOW = b'dataWindow\0box2i\0'
_CHANNELS = b'channels\0chlist\0'


def _header(w, h, n, digest):
    window = struct.pack('<4i', 0, 0, w-1, h-1)
    # OpenEXR orders planes alphabetically (BGR or ABGR).
    channels = b''.join(bytes([name, 0]) + struct.pack('<4i', 2, 0, 1, 1)
                        for name in b'ABGR'[-n:]) + b'\0'
    return b''.join((
        _MAGIC,
        _attr(b'dataWindow', b'box2i', window),
        _attr(b'channels', b'chlist', channels),
        _attr(b'displayWindow', b'box2i', window),
        _attr(b'compression', b'compression', b'\0'),
        _attr(b'lineOrder', b'lineOrder', b'\0'),
        _attr(b'pixelAspectRatio', b'float', struct.pack('<f', 1)),
        _attr(b'screenWindowCenter', b'v2f', struct.pack('<ff', 0, 0)),
        _attr(b'screenWindowWidth', b'float', struct.pack('<f', 1)),
        _attr(b'scanlineSHA256', b'string', digest),
        b'\0'))


def _row_type(w, n):
    return np.dtype([('y', '<i4'), ('size', '<i4'), ('planes', '<f4', (n, w))])


def _offsets(start, h, stride):
    return start + h*8 + np.arange(h, dtype='<u8') * stride


def write_exr(path, pixels):
    """Write RGB(A) without clipping, transfer functions or alpha processing."""
    a = _image(pixels)
    h, w, n = a.shape
    rows = np.empty(h, dtype=_row_type(w, n))
    rows['y'] = np.arange(h)
    rows['size'] = w*n*4
    with np.errstate(over='ignore'):
        rows['planes'] = a[:, :, ::-1].transpose(0, 2, 1)
    _finite(rows['planes'])
    header = _header(w, h, n, hashlib.sha256(rows).hexdigest().encode())
    with Path(path).open('wb') as stream:
        stream.write(header)
        stream.write(_offsets(len(header), h, rows.itemsize).astype('<u8', copy=False))
        stream.write(rows)


def read_exr(path):
    """Strictly verify and read only the uncompressed FLOAT files emitted above."""
    data = Path(path).read_bytes()
    window = len(_MAGIC) + len(_WINDOW) + 4
    size = window + 16 + len(_CHANNELS)
    if len(data) < size + 4:
        raise ValueError("truncated EXR header")
    x, y = struct.unpack_from('<ii', data, window + 8)
    w, h = x+1, y+1
    channel_bytes, = struct.unpack_from('<I', data, size)
    n = (channel_bytes-1)//18
    if n not in (3, 4) or min(w, h) <= 0:
        raise ValueError("invalid EXR layout")
    start = len(_header(w, h, n, b'0'*64))
    base = start + 8*h
    stride = 8 + w*n*4
    if len(data) != base + h*stride:
        raise ValueError("invalid EXR length")
    digest = hashlib.sha256(memoryview(data)[base:]).hexdigest().encode()
    if data[:start] != _header(w, h, n, digest):
        raise ValueError("invalid EXR header or checksum")
    offsets = np.frombuffer(data, '<u8', h, start)
    rows = np.frombuffer(data, _row_type(w, n), h, base)
    if (not np.array_equal(offsets, _offsets(start, h, stride))
            or not np.array_equal(rows['y'], np.arange(h))
            or not np.all(rows['size'] == stride-8)):
        raise ValueError("invalid EXR scanline index")
    return _finite(rows['planes'][:, ::-1].transpose(0, 2, 1).copy())


def _chunk(kind, payload):
    crc = zlib.crc32(payload, zlib.crc32(kind))
    return struct.pack('>I', len(payload)) + kind + payload + struct.pack('>I', crc)


def write_png(path, pixels):
    """Store already encoded RGB(A) bytes in scanline order with filter None."""
    a = _image(pixels)
    if a.dtype != np.uint8:
        raise ValueError("PNG requires uint8")
    h, w, n = a.shape
    header = struct.pack('>IIBBBBB', w, h, 8, 2 if n == 3 else 6, 0, 0, 0)
    rows = np.zeros((h, 1+w*n), dtype=np.uint8)
    rows[:, 1:] = a.reshape(h, w*n)
    with Path(path).open('wb') as stream:
        stream.write(b'\x89PNG\r\n\x1a\n')
        stream.write(_chunk(b'IHDR', header))
        stream.write(_chunk(b'IDAT', zlib.compress(rows)))
        stream.write(_chunk(b'IEND', b''))


def metrics(observed, reference, mask=None):
    """Report test minus reference. Tied maxima use the first pixel in row order."""
    obs, ref = (_image(a, (3,)) for a in (observed, reference))
    if obs.shape != ref.shape:
        raise ValueError("image size mismatch")
    h, w, _ = ref.shape
    if mask is None:
        indices = None
        obs, ref = obs.reshape(-1, 3), ref.reshape(-1, 3)
    else:
        mask = np.asarray(mask)
        if mask.shape != (h, w) or mask.dtype != np.bool_ or not mask.any():
            raise ValueError("expected a nonempty boolean region")
        indices = np.flatnonzero(mask)
        obs, ref = obs[mask], ref[mask]
    count = len(ref)
    rank = (95*count + 99)//100 - 1
    results = {}
    with np.errstate(over='raise', invalid='raise'):
        for c, name in enumerate('RGB'):
            target = _finite(ref[:, c].astype(np.float64))
            delta = _finite(obs[:, c].astype(np.float64)) - target
            error = np.abs(delta)
            peak = int(error.argmax())
            index = peak if indices is None else int(indices[peak])
            dark = np.abs(target) < .01
            rms = np.sqrt(np.mean(delta*delta))
            scale = max(np.sqrt(np.mean(target*target)), .01)
            results[name] = dict(nrms=float(rms/scale), mean=float(delta.mean()),
                                 p95=float(np.partition(error, rank)[rank]),
                                 max=float(error[peak]), xy=[index % w, index // w],
                                 dark_max=float(error[dark].max(initial=0)),
                                 dark_count=int(dark.sum()), count=count)
    return results
