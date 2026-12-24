"""Local manual timing, scoped to one resolved subtitle and media edition."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

import settings

MAX_OFFSET_MS = 300_000
MAX_RECORDS = 256
_FILE = "calibration.json"
_STAMP = rb"[0-9]{1,4}:[0-5][0-9]:[0-5][0-9][,.][0-9]{1,3}"
_CUE = re.compile(_STAMP + rb"\s*-->\s*" + _STAMP)


def _read(path, limit):
    # Neither an unexpected link nor a FIFO should block the playback loop.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError
        data = stream.read(limit + 1)
        if len(data) != info.st_size:
            raise ValueError
        return data


def identity(sample, path: Path) -> str | None:
    """Only for an already selected SRT. Transient title changes are immaterial."""
    try:
        app, series = sample.app, sample.series
        season, episode, duration = sample.season, sample.episode, sample.duration
        if (not isinstance(app, str) or not app.strip() or not app.isprintable() or len(app) > 255
                or not isinstance(series, str) or not series.isprintable() or len(series) > 120
                or type(duration) is not int or not 150 <= duration <= 86_400
                or season is not None and (type(season) is not int or not 0 <= season <= 999)
                or episode is not None and (type(episode) is not int or not 1 <= episode <= 9999)):
            return None
        if path.suffix.lower() != ".srt" or path.name.startswith("."):
            return None
        data = _read(path, 4 * 1024 * 1024)
        if not _CUE.search(data.replace(b"\0", b"")):
            return None
        fields = [app.strip().casefold(), series.strip().casefold(), season, episode,
                  duration, path.name, hashlib.sha256(data).hexdigest()]
        return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def _valid_key(key):
    return isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key) is not None


def _valid_offset(ms):
    return type(ms) is int and abs(ms) <= MAX_OFFSET_MS


def _checked(pairs):
    rows = dict(pairs)
    if (len(rows) != len(pairs) or len(rows) > MAX_RECORDS
            or any(not _valid_key(k) or not _valid_offset(v) for k, v in pairs)):
        raise ValueError
    return rows


def _records():
    try:
        raw = _read(settings.STATE / _FILE, 32 * 1024)
    except FileNotFoundError:
        return {}
    rows = json.loads(raw.decode("utf-8"), object_pairs_hook=_checked)
    if not isinstance(rows, dict):
        raise ValueError
    return rows


def load(key) -> int | None:
    """Zero is an explicit timing decision. None means no usable record."""
    if _valid_key(key):
        try:
            return _records().get(key)
        except (OSError, ValueError, RecursionError):
            pass
    return None


def _update(key, ms):
    if not _valid_key(key):
        return False
    try:
        rows = _records()
        if rows.pop(key, None) is None and ms is None:
            return True
        if ms is not None:
            rows[key] = ms
            if len(rows) > MAX_RECORDS:
                del rows[next(iter(rows))]
        settings.STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
        settings.write(settings.STATE / _FILE, json.dumps(rows).encode())
        return True
    except (OSError, ValueError, RecursionError):
        return False


def save(key, ms) -> bool:
    """Store the signed total subtitle correction in milliseconds."""
    return _valid_offset(ms) and _update(key, ms)


def remove(key) -> bool:
    """Forget this edition, including an explicit zero, to resume auto timing."""
    return _update(key, None)
