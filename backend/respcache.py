"""Replies of the heavy read routes (catalogue, currency board, pulse, drivers), kept encoded while the base is unchanged.

Building the 48 h catalogue takes 1 to 3 s and several readers ask for the same one (Hub, orchestrator, agents). A reply
is reused only when the SQLite files (base and WAL) have not moved since it was built, and for TTL_S at most, because the
windows slide with the clock. One computation at a time per reply. An error is never kept.
"""
from __future__ import annotations

import os
import threading
import time
import zlib
from typing import Callable, Optional

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response

from .database import DB_PATH

TTL_S = 60.0
KEEP = 12                                  # compressed replies kept (~6-8x smaller in RAM)

_lock = threading.Lock()
_busy: dict[str, threading.Lock] = {}
_kept: dict[str, tuple[float, tuple, bytes]] = {}


def stamp() -> Optional[tuple]:
    """State of the base on disk; None (no reuse) when it is not a file."""
    out = []
    for suffix in ("", "-wal"):
        try:
            st = os.stat(DB_PATH + suffix)
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            if not suffix:
                return None
            out.append(None)
    return tuple(out)


def _encode(doc) -> bytes:
    try:
        return JSONResponse(doc).body
    except (TypeError, ValueError):         # datetime, NaN...: the usual FastAPI path
        return JSONResponse(jsonable_encoder(doc)).body


def reply(key: str, build: Callable[[], dict]) -> Response:
    def hit(st):
        with _lock:
            h = _kept.get(key)
        if h and st is not None and h[1] == st and time.monotonic() - h[0] < TTL_S:
            return Response(zlib.decompress(h[2]), media_type="application/json")
        return None

    if (r := hit(stamp())) is not None:
        return r
    with _lock:
        turn = _busy.setdefault(key, threading.Lock())
        while len(_busy) > 10 * KEEP:       # free-form parameters: bounded memory
            _busy.pop(next(iter(_busy)))
    with turn:
        st = stamp()                        # read before the base: a write during the build makes the reply obsolete
        if (r := hit(st)) is not None:
            return r
        doc = build()
        body = _encode(doc)
        if not (isinstance(doc, dict) and doc.get("ok") is False):
            packed = zlib.compress(body, level=1)
            with _lock:
                _kept.pop(key, None)
                _kept[key] = (time.monotonic(), st, packed)
                while len(_kept) > KEEP:
                    _kept.pop(next(iter(_kept)))
        return Response(body, media_type="application/json")
