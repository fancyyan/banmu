"""Look for a corroborated movie timeline without spending API download tickets."""
import asyncio
from pathlib import Path
import re
from threading import Event
from time import monotonic

import download
import finder
import movie_timing

_MAX = 4 * 1024 * 1024
_SKIP = re.compile(r"(?i)(?:\bs\d{1,3}[ ._-]?e\d{1,4}\b|\b(?:sample|trailer|forced|commentary|camrip|hdcam)\b)")


def _ts_english(film):
    data = finder.get(f"https://{finder.TS}/v1/by-imdb/{film.imdb}?lang=en&format=srt&limit=70&client=Banmu")
    title = data.get("title") or {}
    if title.get("imdb") != film.imdb or title.get("media_type") != "movie":
        return []
    rows = []
    for item in data.get("subtitles", {}).get("items", [])[:70]:
        if (not isinstance(item, dict) or item.get("language") != "en" or item.get("format") != "srt"
                or item.get("ai_transcribed") or item.get("foreign_parts_only")):
            continue
        link = item.get("download_url")
        if link != f"https://{finder.TS}/get/{item.get('id')}" or not str(item.get("id")).isdigit():
            continue
        label = finder.plain(item.get("release_name") or "")
        if label:
            rows.append(dict(lang="eng", subtitleFileName=label + ".srt", movieReleaseName=label,
                             source="The Subtitle DB", url=link))
    return rows


def _select(rows):
    # Bound requests even if a provider returns hundreds of identical releases.
    masters, others = [], []
    names, links = set(), set()
    for row in rows:
        if not isinstance(row, dict) or row.get("lang") != "eng":
            continue
        name, link = row.get("subtitleFileName"), row.get("url")
        if (not isinstance(name, str) or len(name) > 300 or not name.lower().endswith(".srt")
                or not isinstance(link, str) or len(link) > 4096 or link in links
                or _SKIP.search(name) or any(row.get(k) not in (None, "", 0, "0") for k in ("season", "episode"))):
            continue
        target = movie_timing.is_target(row)
        tag = (target, re.sub(r"[^a-z0-9]", "", name.lower()))
        if tag in names:
            continue
        names.add(tag)
        links.add(link)
        (masters if target else others).append(row)
    return masters[:2], others[:3]


def _analyze(film, path, duration, cancel):
    deadline = monotonic() + 30
    if path.is_symlink() or not 0 < path.stat().st_size <= _MAX:
        return None
    with path.open("rb") as stream:
        chinese = stream.read(_MAX + 1)
    if len(chinese) > _MAX:
        return None
    rows = []
    for source in (finder.opensubs, _ts_english):
        if cancel.is_set() or monotonic() >= deadline:
            return None
        try:
            rows.extend(source(film))
        except (finder.LookupFailure, OSError, TypeError, AttributeError, ValueError):
            continue
    masters, others = _select(rows)
    if not masters or not others:
        return None
    references, size = [], 0
    for group in (masters, others):
        before = len(references)
        for row in group:
            if cancel.is_set() or monotonic() >= deadline:
                return None
            try:
                raw = finder.get(row["url"], file=True)
            except finder.LookupFailure:
                continue
            if not raw or size + len(raw) > 6 * 1024 * 1024:
                continue
            size += len(raw)
            references.append((row, raw))
        if len(references) == before:
            return None
    if not cancel.is_set() and monotonic() < deadline:
        return movie_timing.estimate(chinese, references, duration)
    return None


def _safe(film, path, duration, cancel):
    try:
        return _analyze(film, path, duration, cancel)
    except Exception:
        # Optional reference data must never terminate playback.
        return None


class Review:
    """One optional comparison per resolved movie. A cancelled result cannot be applied."""
    def __init__(self):
        self.job = None
        self.cancel = Event()
        self.phase = "idle"

    def close(self):
        self.cancel.set()
        if self.job:
            self.job.cancel()
            self.job = None
        if self.phase == "checking":
            self.phase = "cancelled"

    def poll(self, path: Path, duration: int):
        if self.phase == "idle":
            self.phase = "unavailable"
            match = download.CACHED.fullmatch(path.name)
            if not match or match[3] or not 150 <= duration <= 86400:
                return None
            film = finder.Film(match[1], int(match[2]), match[5])
            self.phase = "checking"
            self.job = asyncio.create_task(asyncio.to_thread(_safe, film, path, duration, self.cancel))
        if not self.job or not self.job.done():
            return None
        job, self.job = self.job, None
        result = None if job.cancelled() else job.result()
        self.phase = "matched" if result else "unavailable"
        return result
