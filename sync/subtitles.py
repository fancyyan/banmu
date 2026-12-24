"""Rank metadata and validate untrusted subtitle bytes without network or disk I/O."""
from functools import lru_cache
from html import unescape
import re
import unicodedata

from opencc import OpenCC
from movie_timing import max_release


_LANG = {"zho": 0, "zhe": 1, "zht": 2, "zhc": 3}
_EP = re.compile(r"(?<![a-z0-9])(?:s(\d{1,3})[ ._-]*e(\d{1,4})|(\d{1,2})x(\d{1,3}))(?!\d)", re.I)
_RANGE = re.compile(r"(?<![a-z0-9])(?:s\d{1,3}[ ._-]*e\d{1,4}|\d{1,2}x\d{1,3})(?:[ ._-]*e|[ ]*[-–+&][ ]*(?:e|x)?)[0-9]{1,3}(?![a-z0-9])", re.I)
_WEB = re.compile(r"(?<![a-z])web(?:[ ._-]*(?:dl|rip))?(?![a-z])", re.I)
_TW = re.compile(r"(?<![a-z])(?:tw|cht|zh[-_.]?tw|hant)(?![a-z])|繁體|繁体", re.I)
_BAD_RELEASE = re.compile(r"(?<![a-z])(?:camrip|hdcam|telesync|cam|trailer|sample|forced|signs[ ._-]*only)(?![a-z])|仅外语|強制字幕|强制字幕", re.I)


def _number(value) -> int | None:
    if value is None or value == "":
        return None
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,6}", value):
        return int(value)
    return -1


def _language(row, desc):
    return max(_LANG[row["lang"]], 2 if _TW.search(desc) else 0)


def preferred_max(row: dict) -> bool:
    """Only short-circuit the search for a validated simplified or bilingual match."""
    desc = " ".join(row.get(k) or "" for k in ("subtitleFileName", "movieReleaseName", "releaseFormat"))
    return _language(row, desc) <= 1 and max_release(row)


def ranked(rows: list[dict], season: int | None = None, episode: int | None = None) -> list[dict]:
    """Return original candidate objects. Do not mix films with episodes."""
    if (season is None) != (episode is None):
        return []
    matches = []
    for index, row in enumerate(rows[:5000]):
        if not isinstance(row, dict):
            continue
        lang = row.get("lang")
        if not isinstance(lang, str) or lang not in _LANG:
            continue
        name = row.get("subtitleFileName") or ""
        if not isinstance(name, str) or len(name) > 1024 or not name.lower().endswith(".srt"):
            continue
        if row.get("format") and str(row["format"]).lower() != "srt":
            continue
        tags = [row.get(k) or "" for k in ("movieReleaseName", "releaseFormat")]
        if any(not isinstance(t, str) or len(t) > 1024 for t in tags):
            continue
        desc = " ".join([name, *tags])
        if _BAD_RELEASE.search(desc):
            continue
        fields = (_number(row.get("season")), _number(row.get("episode")))
        ids = {(int(s or a), int(e or b)) for s, e, a, b in _EP.findall(desc)}
        if season is None:
            if ids or any(v not in (None, 0) for v in fields):
                continue
        else:
            expected = (season, episode)
            if _RANGE.search(desc):
                continue
            # An explicitly indexed single episode can disambiguate absent 0/0 tags.
            if fields == (0, 0) and ids == {expected}:
                fields = (None, None)
            if ids - {expected} or any(v is not None and v != want for v, want in zip(fields, expected)):
                continue
            if fields != expected and expected not in ids:
                continue
        language = _language(row, desc)
        source = 0 if max_release(row) else 1 if _WEB.search(desc) else 2
        fps = _number(row.get("fpsMilli"))
        rate = 0 if fps in (23976, 24000) else 1 if not fps else 2
        # A matching web master with separate bilingual lines beats a different
        # simplified-Chinese master. Preserve provider order among equals.
        score = (max(1, language), source, language, rate, index)
        matches.append((score, row))
    return [row for _, row in sorted(matches)]


_LIMIT = 4 * 1024 * 1024
_TIME = r"([0-9]{1,2}):([0-5][0-9]):([0-5][0-9])[,.]([0-9]{1,3})"
_STAMP = re.compile(_TIME + r"[ \t]*-->[ \t]*" + _TIME + r"(?:[ \t]+[XY12:0-9 \t]+)?")
_BINARY = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ufffd]")
_INVISIBLE = re.compile(r"[\u00ad\u061c\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]")
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_BREAK = re.compile(r"<br\s*/?>|\\[Nn]", re.I)
_TAG = re.compile(r"</?(?:i|u|b|s|font|span|strike|strong)\b[^<>]{0,220}>|\{\\[^{}]{0,220}\}", re.I)
_LINK = re.compile(r"(?i)(?:https?[:：]|www\.|(?:[a-z0-9-]{1,48}\.)"
                   r"(?:com|net|org|cn|xyz|tv|cc|me|io|top|vip|app|club|pw|info|co|ru)(?![a-z])"
                   r"|加群|扫码|掃碼|公众号|公眾號|二维码|二維碼|关注微信|微信号|微信號|"
                   r"qq群|telegram|在线博彩|免费领取|点击下载|下载地址|点击链接|字幕下载|字幕组招募)")
_DANGER = re.compile(r"(?i)<\s*(?:!doctype|/?(?:html|script|iframe|body|img|object|svg|style|embed|a)\b)|javascript:")
_SPLIT = re.compile(r"\s{2,}|[ \t]+[/|｜][ \t]+")


@lru_cache(maxsize=1)
def _converter() -> OpenCC:
    return OpenCC("t2s")


def _decode(data: bytes, row: dict) -> str:
    if not data or len(data) > _LIMIT:
        raise ValueError("字幕为空或超过 4 MiB")
    if data.startswith((b"PK\x03\x04", b"Rar!", b"7z\xbc\xaf", b"\x1f\x8b", b"%PDF")):
        raise ValueError("需要未压缩的 SRT 文本")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    elif b"\0" in data:
        raise ValueError("字幕含二进制数据")
    else:
        hint = str(row.get("SubEncoding", "")).lower().replace("-", "")
        big5 = hint in ("big5", "cp950") or (not hint and row.get("lang") in ("zht", "zhc"))
        encodings = ("utf-8-sig", "big5" if big5 else "gb18030")
    for encoding in encodings:
        try:
            return data.decode(encoding)
        except UnicodeError:
            pass
    raise ValueError("字幕编码不支持")


def _ms(h: str, m: str, s: str, frac: str) -> int:
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(frac.ljust(3, "0"))


def _clock(ms: int) -> str:
    s = ms // 1000
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02},{ms % 1000:03}"


def _clean(text: str) -> str:
    # Decode entities before removing markup so encoded tags cannot pass.
    text = _INVISIBLE.sub("", unescape(text))
    if _DANGER.search(text) or _BINARY.search(text) or "-->" in text:
        raise ValueError("字幕含不安全内容")
    text = _TAG.sub("", _BREAK.sub("\n", text))
    if _LINK.search("".join(unicodedata.normalize("NFKC", text).split())):
        return ""
    lines = []
    for raw in text.splitlines():
        parts = [part.strip() for part in _SPLIT.split(raw.strip()) if _CJK.search(part)]
        line = " ".join(parts)
        if not line:
            continue
        if len(line) > 240 or len(lines) >= 4:
            raise ValueError("字幕单条过长")
        lines.append(line)
    return "\n".join(lines)


def prepare(data: bytes, row: dict, duration: int | None = None) -> bytes:
    """Validate one uncompressed SRT and normalize its Chinese cues to UTF-8."""
    text = _decode(data, row).replace("\r\n", "\n").replace("\r", "\n")
    if _BINARY.search(text) or text.count("\n") > 80000:
        raise ValueError("字幕含非法字符或行数过多")
    cues = []
    total = chars = 0
    for block in re.split(r"\n[ \t]*\n", text.strip()):
        if not block.strip():
            continue
        if len(block) > 2048 or total >= 12000:
            raise ValueError("字幕过长")
        lines = block.strip().split("\n")
        if re.fullmatch(r"[0-9]{1,9}", lines[0].strip()):
            lines.pop(0)
        match = _STAMP.fullmatch(lines[0].strip()) if len(lines) >= 2 else None
        if not match:
            raise ValueError("不是有效的 SRT 时间轴")
        fields = match.groups()
        start, end = _ms(*fields[:4]), _ms(*fields[4:])
        if end <= start or end > 12 * 3600 * 1000 or end - start > 120000:
            raise ValueError("字幕时间轴异常")
        total += 1
        line = _clean("\n".join(lines[1:]))
        if not line:
            continue
        chars += len(line)
        if chars > 250000:
            raise ValueError("字幕总字数过多")
        cues.append((start, end, line))
    if len(cues) < 8 or len(cues) * 4 < total:
        raise ValueError("有效中文字幕不足")
    cues.sort(key=lambda x: x[0])
    last = max(c[1] for c in cues)
    if last - cues[0][0] < 30000:
        raise ValueError("字幕时间跨度过短")
    if duration and duration > 0:
        length = duration * 1000
        if (last < length * .75 or last > length + max(20000, length * .03)
                or cues[0][0] > length * .25 or len(cues) < duration // 90):
            raise ValueError("字幕与影片时长不符")
    out = bytearray()
    convert = _converter().convert
    for i, (start, end, line) in enumerate(cues, 1):
        clean = "\n".join(convert(part) for part in line.split("\n"))
        out.extend(f"{i}\n{_clock(start)} --> {_clock(end)}\n{clean}\n\n".encode("utf-8"))
        if len(out) > _LIMIT:
            raise ValueError("字幕输出过大")
    return bytes(out)
