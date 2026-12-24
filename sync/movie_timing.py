"""Infer one constant movie clock correction from independent English releases.

All inputs are local, untrusted SRT bytes. Duration is in seconds. The result
adds to playback time when looking up Chinese cues, as in Engine.tick().
"""
from bisect import bisect_left
from dataclasses import dataclass
import re
from statistics import median


@dataclass(frozen=True)
class Evidence:
    offset_ms: int
    matched: int


_MAX_OFFSET = 120_000
_LABEL = re.compile(r"(?<![a-z0-9])(?:hmax|hbo[ ._-]*max)(?![a-z0-9])", re.I)
_MAX_WEB = re.compile(r"(?<![a-z0-9])max[ ._-]+web(?:[ ._-]*(?:dl|rip))?(?![a-z0-9])", re.I)
_PREFIX = re.compile(r"(?<![a-z0-9])(?:(?:19|20)[0-9]{2}|(?:480|720|1080|2160)[pi]|4k|hdr(?:10)?|dv|s[0-9]{1,3}e[0-9]{1,4})[ ._+)\]-]+$", re.I)
_EP_MAX = re.compile(r"(?<![a-z0-9])s[0-9]{1,3}e[0-9]{1,4}[ ._-]+max(?![a-z0-9])", re.I)
_AD = re.compile(r"https?[:/]|www\.|[\\/@]|\.(?:com|org|net|xyz)\b|\b(?:subscribe|promo|advertisement)\b", re.I)
_BAD = re.compile(r"(?<![a-z0-9])(?:sample|trailer|commentary|forced|s[0-9]{1,3}[ ._-]*e[0-9]{1,4}|[0-9]{1,2}x[0-9]{1,3}|camrip|signs[ ._-]*only)(?![a-z0-9])", re.I)
_OTHER = re.compile(r"(?<![a-z0-9])(?:amzn|itunes|nf|netflix|atvp|blu[ ._-]*ray|bdrip|dvd(?:rip)?)(?![a-z0-9])", re.I)


def _labels(row):
    if not isinstance(row, dict):
        return ()
    values = [row.get(k) for k in ("subtitleFileName", "movieReleaseName", "releaseFormat")]
    labels = [v for v in values if v is not None and v != ""]
    if any(not isinstance(v, str) or len(v) > 1024 or not v.isprintable() or _AD.search(v)
           for v in labels):
        return ()
    return labels


def max_release(row: dict) -> bool:
    """Check release fields independently, never a provider, URL or cue body."""
    for label in _labels(row):
        if _LABEL.search(label) or _EP_MAX.search(label):
            return True
        # A film title or a person's name can itself end in "Max".
        if label == row.get("releaseFormat") and _MAX_WEB.match(label.strip()):
            return True
        if any(_PREFIX.search(label[:m.start()]) for m in _MAX_WEB.finditer(label)):
            return True
    return False


def _english(row):
    labels = _labels(row)
    return (bool(labels) and row.get("lang") == "eng"
            and isinstance(row.get("subtitleFileName"), str)
            and row["subtitleFileName"].lower().endswith(".srt")
            and all(row.get(k) in (None, "", "0", 0) for k in ("season", "episode"))
            and not any(_BAD.search(v) for v in labels))


def is_target(row: dict) -> bool:
    return (_english(row) and max_release(row)
            and not any(_OTHER.search(v) for v in _labels(row)))


_TIME = r"([0-9]{1,2}):([0-5][0-9]):([0-5][0-9])[,.]([0-9]{1,3})"
_STAMP = re.compile(_TIME + r"[ \t]*-->[ \t]*" + _TIME)
_TAG = re.compile(r"<[^<>]{1,120}>|\{\\[^{}]{1,120}\}")
_CJK = re.compile(r"[\u3400-\u9fff]")
_WORD = re.compile(r"[a-z0-9]+")


def _ms(h, m, s, frac):
    return ((int(h)*60 + int(m))*60 + int(s))*1000 + int(frac.ljust(3, "0"))


@dataclass(eq=False)
class _Track:
    times: list[int]
    end: int
    dialogue: dict[str, int]


def _parse(data, chinese=False):
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError:
        return
    if "\0" in text or text.count("\n") > 60000:
        return
    times, phrases, last = [], {}, 0
    for block in re.split(r"\n[ \t]*\n", text.strip()):
        if len(block) > 2048 or len(times) >= 6000:
            return
        lines = block.strip().split("\n")
        if lines[0].isdigit():
            lines.pop(0)
        stamp = _STAMP.fullmatch(lines[0].strip()) if len(lines) > 1 else None
        if not stamp:
            return
        fields = stamp.groups()
        t, end = _ms(*fields[:4]), _ms(*fields[4:])
        if not 0 < end-t <= 120000 or (times and t < times[-1]):
            return
        body = _TAG.sub("", " ".join(lines[1:])).strip()
        if not body or "-->" in body:
            return
        if chinese and not _CJK.search(body):
            continue
        last = max(last, end)
        times.append(t)
        if chinese or any(c in body for c in "[]()♪♫") or _AD.search(body):
            continue
        words = _WORD.findall(body.lower())
        phrase = " ".join(words)
        if len(words) >= 2 and len(phrase) >= 10 and re.search("[a-z]{3}", phrase):
            phrases[phrase] = t if phrase not in phrases else None
    # Simultaneous cues cannot provide independent votes.
    starts = sorted(set(times))
    if len(starts) >= 45:
        return _Track(starts, last, {k: t for k, t in phrases.items() if t is not None})


def _covers(track, length, shift=0):
    return (track.times[0]-shift <= length*.15
            and length-min(length*.15, 720000) <= track.end-shift <= length+5000)


def _stable(pairs, length):
    """Check each quarter, including the signed residual trend and local edits."""
    if len(pairs) < 45 or pairs[-1][0]-pairs[0][0] < length*.65:
        return
    center = round(median(d for t, d in pairs))
    groups = [[] for _ in range(4)]
    outliers = run = 0
    for t, d in pairs:
        if abs(d-center) > 400:
            outliers += 1
            run += 1
            if run >= 4:
                return
        else:
            run = 0
            groups[min(3, max(0, 4*t//length))].append(d)
    if outliers > len(pairs)*.05 or min(map(len, groups)) < 6:
        return
    centers = list(map(median, groups))
    if max(centers)-min(centers) <= 200:
        return center, len(pairs)-outliers


def _bridge(target, other, length):
    # Each spoken line must be unique within BOTH releases.
    pairs = sorted({t: other.dialogue[k]-t for k, t in target.dialogue.items()
                    if k in other.dialogue}.items())
    if len(pairs) < .45*min(len(target.dialogue), len(other.dialogue)):
        return
    return _stable(pairs, length)


def _fit(zh, ref, length):
    # Test the clocks actually observed. Searching arbitrary shifts through
    # dense caption starts creates many accidental near-matches.
    pairs = []
    buckets = [[0, 0] for _ in range(8)]
    previous = -1
    missed = 0
    for t in zh.times:
        counts = buckets[min(7, 8*t//length)]
        counts[0] += 1
        i = bisect_left(ref.times, t)
        nearest = min(ref.times[max(0, i-1):i+1], key=lambda a: abs(a-t))
        if nearest > previous and abs(nearest-t) <= 350:
            pairs.append((t, t-nearest))
            counts[1] += 1
            previous = nearest
            missed = 0
        else:
            missed += 1
            # A sustained local mismatch can be an insert or a different cut,
            # even when the rest of the film is aligned nearly perfectly.
            if missed >= 8:
                return
    score = len(pairs)/len(zh.times)
    if score < .65 or any(hits < .55*n for n, hits in buckets):
        return
    fit = _stable(pairs, length)
    if fit:
        return score, fit[0]


def estimate(chinese: bytes, references: list[tuple[dict, bytes]], duration: int) -> Evidence | None:
    """Require a known Max clock and confirmation by another English edition."""
    if (type(duration) is not int or not 150 <= duration <= 43200
            or not isinstance(references, list) or not 2 <= len(references) <= 12):
        return
    if any(not isinstance(r, (tuple, list)) or len(r) != 2 for r in references):
        return
    files = [chinese, *(data for _, data in references)]
    if (any(not isinstance(data, bytes) or len(data) > 4194304 for data in files)
            or sum(map(len, files)) > 12582912):
        return
    length = duration*1000
    zh = _parse(chinese, chinese=True)
    if not zh:
        return
    targets, alternatives = [], []
    for row, data in references:
        if not _english(row):
            continue
        track = _parse(data)
        if not track:
            continue
        if is_target(row):
            if not _covers(track, length):
                return
            targets.append(track)
        elif not max_release(row):
            alternatives.append(track)
    if not targets or not alternatives:
        return
    target = targets[0]
    clocks = [(target, 0)]
    matched = 0
    for track in targets[1:] + alternatives:
        bridge = _bridge(target, track, length)
        if not bridge:
            # An incompatible cut cannot corroborate a constant offset.
            return
        delta, count = bridge
        if (abs(delta) > _MAX_OFFSET or not _covers(track, length, delta)
                or (track in targets and abs(delta) > 250)):
            return
        clocks.append((track, delta))
        matched = max(matched, count)
    fits = []
    for track, delta in clocks:
        fit = _fit(zh, track, length)
        if fit:
            score, residual = fit
            fits.append((score, delta + residual))
    if not fits:
        return
    score, offset = max(fits)
    if (abs(offset) > _MAX_OFFSET or not _covers(zh, length, offset)
            or any(abs(other-offset) > 250 for _, other in fits)):
        return
    return Evidence(offset, matched)
