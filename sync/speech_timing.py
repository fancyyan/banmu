"""Match short English dictation to a local Chinese movie clock, in memory."""
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
import re
from statistics import median

import movie_timing as timing
from movie_timing import Evidence


@dataclass
class Checks:
    """One job's progress. Never retain dialogue, filenames or provider data."""
    chinese: bool | None = None
    english: bool | None = None
    aligned: bool = False
    located: bool = False

    def failure(self):
        if self.chinese is False:
            return "当前中文字幕无法用于校时"
        if self.chinese is None and self.english is None:
            return "这次未能完成字幕比对"
        if not self.english:
            return "未取得可用的英文参考字幕"
        if not self.aligned:
            return "中英文字幕时间轴无法可靠对齐"
        if not self.located:
            return "没能唯一定位这段英文，请换一段对白"
        return "找到了对白，但字幕时间证据不一致"


_NOISE = re.compile(r"\[[^\]]{0,160}\]|\([^)]{0,160}\)|^[A-Z][ A-Z.'-]{0,30}:")
_COMMON = frozenset("""
a am an and are at be been but can cant come could did do does dont for from get go
going got had has have he hello her here hey him his how i if im in is it its just
know like look me my no not now of oh ok okay on or please right say she so sorry
that the them there they this to up us was we well were what when where who why
will with would yeah yes you your youre
""".split())


def _words(text):
    return timing._WORD.findall(text.lower().replace("’", "").replace("'", ""))


def _dialogue(data):
    # _parse has already checked every block. Keep repetitions here: a repeated
    # line must compete with the best hit even if its wording is identical.
    words, times, starts = [], [], []
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    for block in re.split(r"\n[ \t]*\n", text.strip()):
        lines = block.strip().split("\n")
        if lines[0].isdigit():
            lines.pop(0)
        body = timing._TAG.sub("", " ".join(lines[1:])).strip()
        if timing._AD.search(body) or "♪" in body or "♫" in body:
            continue
        tokens = _words(_NOISE.sub(" ", body))
        if not tokens:
            continue
        fields = timing._STAMP.fullmatch(lines[0].strip()).groups()
        start, end = timing._ms(*fields[:4]), timing._ms(*fields[4:])
        # SRT has no word times. Do not extrapolate through a long held card.
        span = end-start
        if len(tokens) > 64 or span > 12000:
            continue
        first = len(words)
        words.extend(tokens)
        for i in range(len(tokens)):
            starts.append(first)
            times.append(start + round(i*span/len(tokens))
                         if not i or span <= 750*len(tokens) else None)
        if len(words) > 60000:
            return
    return words, times, starts


def _locate(dialogue, sample, max_span=35000):
    """Align an ordered subsequence allowing a few omissions or substitutions."""
    words, times, starts = dialogue
    n = len(sample)
    distinctive = {w for w in sample if w.isalpha() and len(w) > 2 and w not in _COMMON}
    if len(distinctive) < 2:
        return
    hits = []
    leading = set(sample[:3])
    attempts = 0
    for i, word in enumerate(words):
        if word not in leading:
            continue
        window = words[i:i+n+n//3]
        if len(distinctive.intersection(window)) < 2:
            continue
        attempts += 1
        if attempts > 256:
            return
        blocks = SequenceMatcher(None, sample, window, autojunk=False).get_matching_blocks()[:-1]
        if not blocks or blocks[0].b or blocks[0].a > 2:
            continue
        count = sum(b.size for b in blocks)
        end = blocks[-1].b + blocks[-1].size
        if count < max(5, .72*max(n, end)):
            continue
        matched = {sample[k] for b in blocks for k in range(b.a, b.a+b.size)}
        if len(matched & distinctive) < 2:
            continue
        # A misheard initial word may precede the first exact match in this cue.
        # Dropping a leading word across a silence can shift the result by
        # many seconds. Do not substitute the next line in that case.
        missed = blocks[0].a
        if missed and i >= missed and words[i-missed:i] == sample[:missed]:
            if times[i-missed] is None or times[i] is None or times[i]-times[i-missed] > 1500:
                continue
        first = max(starts[i], i-missed)
        t, last = times[first], times[i+end-1]
        if t is None or last is None or not 0 <= last-t <= min(max_span, (n+3)*1000):
            continue
        hits.append((count, t, times[starts[first]]))
    if hits:
        best, t, cue = max(hits)
        if any(best-count <= max(1, .1*n) and abs(t-other) > 1000 for count, other, _ in hits):
            return
        return t, best, cue


def _split_fit(zh, ref, length):
    """Allow split/merged lines only for speech, which has a real playback anchor.

    Require stable evidence throughout dialogue. Allow one silent opening
    or credits region only if neither track has any cue starts there.
    """
    if len(zh.times) < 200 or len(ref.times) < 200:
        return
    groups = [[] for _ in range(8)]
    totals = [0]*8
    deltas = []
    previous = -1
    recent = []
    run = 0
    for t in zh.times:
        bucket = min(7, t*8//length)
        totals[bucket] += 1
        i = bisect_left(ref.times, t)
        u = min(ref.times[max(0,i-1):i+1], key=lambda x: abs(t-x))
        hit = u > previous and abs(t-u) <= 500
        recent.append(hit)
        if len(recent) > 14:
            recent.pop(0)
        # Occasional accidental SDH matches cannot bridge a missing scene.
        if len(recent) == 14 and sum(recent) < 6 and .08*length < t < .92*length:
            return
        if not hit:
            run += 1
            if run >= 10 and .08*length < t < .92*length:
                return
            continue
        run = 0
        previous = u
        groups[bucket].append(t-u)
        deltas.append(t-u)
    # A film can satisfy _covers and still have a completely silent final
    # eighth. Silence on only one track is not evidence of a shared cut.
    start = 1 if totals[0] == 0 and 8*ref.times[0] >= length else 0
    stop = 7 if totals[-1] == 0 and 8*ref.times[-1] < 7*length else 8
    if stop-start < 7 or len(deltas) < len(zh.times)*.65 or any(
            len(groups[i]) < max(8, totals[i]*.47) for i in range(start, stop)):
        return
    centers = list(map(median, groups[start:stop]))
    correction = round(median(deltas))
    if (max(centers)-min(centers) <= 220 and
            median(abs(x-correction) for x in deltas) <= 150):
        return len(deltas)/len(zh.times), correction


def _clock(zh, ref, length):
    """Find candidate constant shifts, then verify the entire timeline."""
    # Even different releases can share a cue schedule after a fixed intro.
    # Sample up to 96 distributed starts; each gets one vote per 250 ms bin.
    votes = Counter()
    anchors = zh.times[::(len(zh.times)+95)//96]
    limit = 2*timing._MAX_OFFSET
    for t in anchors:
        lo, hi = bisect_left(ref.times, t-limit), bisect_right(ref.times, t+limit)
        votes.update({(t-u+125)//250 for u in ref.times[lo:hi]})
    candidates = {0}
    for gap, count in votes.most_common(10):
        if count >= len(anchors)*.2:
            candidates.add(gap*250)
    fits = []
    for shift in candidates:
        shifted = timing._Track([t+shift for t in ref.times], ref.end+shift, {})
        fit = (_split_fit if min(len(zh.times), len(ref.times)) >= 200 else timing._fit)(
            zh, shifted, length)
        if fit:
            fits.append((fit[0], shift+fit[1]))
    if fits:
        score, gap = max(fits)
        if all(abs(other-gap) <= 250 or strength < score-.1 for strength, other in fits):
            return gap


def estimate(chinese: bytes, references: list[tuple[dict, bytes]], duration: int,
             samples: list[tuple[int, str]], *, elapsed_ms=35000, checks=None) -> Evidence | None:
    """Absolute cue minus player milliseconds; matched counts aligned words.

    Duration is in seconds. Samples contain the player position in milliseconds
    at the first spoken word, and a short English transcript starting there.
    """
    if (type(elapsed_ms) is not int or not 0 < elapsed_ms <= 36000
            or type(duration) is not int or not 150 <= duration <= 43200
            or not isinstance(references, list) or not 1 <= len(references) <= 12
            or not isinstance(samples, list) or not 1 <= len(samples) <= 12
            or any(not isinstance(v, (tuple, list)) or len(v) != 2 for v in references+samples)):
        return
    files = [chinese, *(data for _, data in references)]
    if (any(not isinstance(data, bytes) or len(data) > 4194304 for data in files)
            or sum(map(len, files)) > 12582912):
        return
    length = duration*1000
    points = []
    for position, text in samples:
        if (type(position) is not int or not 0 <= position < length
                or not isinstance(text, str) or len(text) > 1024 or "\0" in text):
            return
        words = _words(text)
        if not 5 <= len(words) <= 96:
            return
        points.append((position, words))
    if checks is None:
        checks = Checks()
    zh = timing._parse(chinese, chinese=True)
    checks.chinese = bool(zh)
    if not zh:
        return
    results = []
    for row, data in references:
        if not timing._english(row):
            continue
        ref = timing._parse(data)
        if not ref:
            continue
        checks.english = True
        gap = _clock(zh, ref, length)
        if gap is None:
            continue
        dialogue = _dialogue(data)
        if not dialogue:
            continue
        checks.aligned = True
        offsets, matched = [], 0
        for position, words in points:
            hit = _locate(dialogue, words, elapsed_ms+1800)
            if not hit:
                break
            checks.located = True
            t, count, cue = hit
            # A generally compatible edition may still have a local edit at
            # exactly this line. Check the cue start, not the inferred word.
            i = bisect_left(zh.times, cue+gap-750)
            if i == len(zh.times) or zh.times[i] > cue+gap+750:
                break
            offsets.append(t+gap-position)
            matched += count
        else:
            offset = round(median(offsets))
            if (max(offsets)-min(offsets) > 1500 or max(map(abs, offsets)) > timing._MAX_OFFSET
                    or not timing._covers(zh, length, offset)
                    or not timing._covers(ref, length, offset-gap)):
                return
            results.append(Evidence(offset, matched))
    if results and max(r.offset_ms for r in results)-min(r.offset_ms for r in results) <= 1500:
        return max(results, key=lambda r: r.matched)
