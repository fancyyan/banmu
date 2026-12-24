"""One-shot local phone dictation. No audio, speech logs or provider text queries."""
import asyncio
import re
import secrets
from threading import Event
from time import monotonic
from urllib.parse import unquote

import download
import finder
import movie_refs
import speech_timing

_ALLOWED = re.compile(r"[a-zA-Z0-9 ']{10,720}")
_COMMAND = re.compile(r"speech:([0-9a-f]{16}):([0-9]{1,5}):([a-zA-Z0-9%']{10,960})")


def identify(path, sample):
    match = download.CACHED.fullmatch(path.name)
    if not match or not 150 <= sample.duration <= 43200:
        return None
    title, year, season, episode, ident = match.groups()
    if season is not None:
        season, episode = int(season), int(episode)
        if not sample.series or (season, episode) != (sample.season, sample.episode):
            return None
    elif sample.series or sample.season is not None or sample.episode is not None:
        return None
    return finder.Film(title, int(year), ident, season, episode)


def _english(film):
    """Only the public media identity goes to the providers. Never a transcript."""
    try:
        rows = finder.opensubs(film)
    except (finder.LookupFailure, ValueError, TypeError, AttributeError, OSError):
        rows = []
    if film.tag:
        # Require an exact episode match in the metadata or the release label.
        from subtitles import ranked
        indexed = [dict(r, lang="zho") for r in rows if r.get("lang") == "eng"]
        eligible = ranked(indexed, film.season, film.episode)
        return [dict(lang="eng", subtitleFileName="episode.srt", url=r["url"])
                for r in eligible[:5]]
    try:
        db = movie_refs._ts_english(film)
    except (finder.LookupFailure, ValueError, TypeError, AttributeError, OSError):
        db = []
    # Alternate providers to avoid selecting only duplicate English tracks.
    selected = []
    for group in (rows, db):
        target, other = movie_refs._select(group)
        selected.append(target + other)
    return [group[i] for i in range(5) for group in selected if i < len(group)][:5]


def analyze(film, path, duration, sample, stop, age, checks=None):
    until = monotonic() + 35
    try:
        if stop.is_set() or path.is_symlink() or not 0 < path.stat().st_size <= 4194304:
            return None
        with path.open("rb") as stream:
            chinese = stream.read(4194305)
        if len(chinese) > 4194304:
            return None
        refs, seen, size = [], set(), 0
        for row in _english(film):
            if stop.is_set() or monotonic() > until:
                break
            try:
                data = finder.get(row["url"], file=True)
            except (finder.LookupFailure, ValueError, TypeError, OSError):
                continue
            if not data or data in seen or size + len(data) > 6291456:
                continue
            size += len(data)
            seen.add(data)
            refs.append((row, data))
        if not stop.is_set():
            if refs:
                return speech_timing.estimate(chinese, refs, duration, [sample],
                                              elapsed_ms=age, checks=checks)
            if checks is not None:
                checks.english = False
    except Exception:
        # Bad optional references must not stop the playback loop or leak words.
        pass
    return None


class Listen:
    """Tokens do not survive a pause, seek, lost signal, edition or offset change."""
    def __init__(self):
        self.job = None
        self.stop = Event()
        self.phase = "idle"
        self.checks = speech_timing.Checks()
        self.token = ""
        self.film = None
        self.last = self.origin = self.began = None
        self.key = None

    def cancel(self):
        self.token = ""
        self.last = self.origin = self.began = None
        self.stop.set()
        if self.job:
            self.job.cancel()
            self.job = None
            self.phase = "cancelled"

    def observe(self, sample, path, key, now):
        if not key or not path or not sample or sample.state != "Playing":
            self.cancel()
            return
        film = identify(path, sample)
        if not film:
            self.cancel()
            return
        current = sample.position * 1000
        origin = current - now * 1000
        if key != self.key:
            self.cancel()
            self.phase = "idle"
        if self.last is not None and (now - self.last > 3 or abs(self.origin - origin) > 1550):
            self.cancel()
        if self.last is None:
            self.origin = origin
            self.began = now
        self.key, self.film, self.last = key, film, now
        if not self.token and not self.job:
            self.token = secrets.token_hex(8)

    def start(self, cmd, path, duration):
        match = _COMMAND.fullmatch(cmd)
        if not match or self.job or match[1] != self.token or self.last is None:
            return False
        age = int(match[2])
        words = " ".join(unquote(match[3]).split())
        # Allow for the whole-second precision of the player clock.
        elapsed = (self.last - self.began) * 1000
        if not (900 <= age <= 36000 and age <= elapsed + 1000 and
                _ALLOWED.fullmatch(words) and 8 <= len(words.split()) <= 96):
            return False
        start = round(self.origin + self.last * 1000 - age)
        if not 0 <= start < duration * 1000:
            return False
        self.token = ""
        self.stop = Event()
        self.phase = "checking"
        # A cancelled worker may still finish its request. Keep its flags
        # separate from the next sample, just like the cancellation event.
        self.checks = speech_timing.Checks()
        self.job = asyncio.create_task(asyncio.to_thread(
            analyze, self.film, path, duration, (start, words), self.stop, age, self.checks))
        return True

    def poll(self):
        if not self.job or not self.job.done():
            return None
        job, self.job = self.job, None
        result = None if job.cancelled() else job.result()
        self.phase = "matched" if result else "failed"
        return result
