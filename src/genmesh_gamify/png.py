"""Minimal PNG read / write with numpy and zlib, so ``gamify regions`` runs without Blender or
an imaging library. Non-interlaced 8- or 16-bit grey, grey+alpha, RGB and RGBA only."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

__all__ = ["read_png", "write_png"]

_SIG = b"\x89PNG\r\n\x1a\n"
_CT = {1: 0, 2: 4, 3: 2, 4: 6}          # channels -> colour type
_CH = {v: k for k, v in _CT.items()}


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def write_png(path: str | Path, image: np.ndarray, bits: int = 8) -> None:
    """Write a float image in [0, 1] (H, W) or (H, W, C), row 0 at the top. No colour management:
    the values are stored as they are (use for data maps: masks, AO, curvature, normals)."""
    a = np.asarray(image, np.float64)
    if a.ndim == 2:
        a = a[..., None]
    h, w, c = a.shape
    if c not in _CT or bits not in (8, 16):
        raise ValueError("write_png supports 1-4 channels at 8 or 16 bits")
    top = (1 << bits) - 1
    q = np.round(np.clip(np.nan_to_num(a), 0.0, 1.0) * top)
    q = q.astype(">u2" if bits == 16 else np.uint8)
    raw = np.concatenate([np.zeros((h, 1), np.uint8), q.reshape(h, -1).view(np.uint8)], axis=1)
    ihdr = struct.pack(">IIBBBBB", w, h, bits, _CT[c], 0, 0, 0)
    Path(path).write_bytes(_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw.tobytes(), 6))
                           + _chunk(b"IEND", b""))


def read_png(path: str | Path) -> np.ndarray:
    """Read a PNG written by :func:`write_png` or Blender into float32 (H, W, C) in [0, 1]."""
    data = Path(path).read_bytes()
    if data[:8] != _SIG:
        raise ValueError(f"{path}: not a PNG")
    pos, idat = 8, []
    w = h = bits = ct = 0
    while pos < len(data):
        (n,) = struct.unpack_from(">I", data, pos)
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if tag == b"IHDR":
            w, h, bits, ct, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if ct not in _CH or bits not in (8, 16) or interlace:
                raise ValueError(f"{path}: unsupported PNG (colour type {ct}, {bits} bit, interlace {interlace})")
        elif tag == b"IDAT":
            idat.append(body)
        elif tag == b"IEND":
            break
    c = _CH[ct]
    bpp = c * bits // 8
    stride = w * bpp
    raw = np.frombuffer(zlib.decompress(b"".join(idat)), np.uint8).reshape(h, stride + 1)
    out = np.zeros((h, stride), np.uint8)
    prev = np.zeros(stride, np.int32)
    for y in range(h):
        ftype, line = raw[y, 0], raw[y, 1:].astype(np.int32)
        if ftype == 0:
            cur = line
        elif ftype == 1:
            cur = (np.cumsum(line.reshape(w, bpp), axis=0) & 0xFF).reshape(-1)
        elif ftype == 2:
            cur = (line + prev) & 0xFF
        else:  # Average and Paeth depend on the decoded left byte: per byte (slow, rare in data maps)
            cur = np.zeros(stride, np.int32)
            for x in range(stride):
                left = cur[x - bpp] if x >= bpp else 0
                up = prev[x]
                if ftype == 1:
                    p = left
                elif ftype == 3:
                    p = (left + up) >> 1
                else:  # Paeth
                    ul = prev[x - bpp] if x >= bpp else 0
                    pa, pb, pc = abs(up - ul), abs(left - ul), abs(left + up - 2 * ul)
                    p = left if pa <= pb and pa <= pc else (up if pb <= pc else ul)
                cur[x] = (line[x] + p) & 0xFF
        out[y] = cur
        prev = cur
    if bits == 16:
        arr = out.view(">u2").astype(np.float32) / 65535.0
    else:
        arr = out.astype(np.float32) / 255.0
    return arr.reshape(h, w, c)
