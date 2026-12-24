"""Optional OpenSubtitles.com REST provider, separate from the Stremio add-on."""
from datetime import datetime
import json
import os
import re
import sys
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit

import requests

SERVICE = "io.github.fancyyan.banmu.opensubtitles"
ACCOUNT = "api-key"
API = "https://api.opensubtitles.com/api/v1"
USER_AGENT = "Banmu v0.3.1"
LANGUAGES = {"zh-cn": "zho", "ze": "zhe", "zh-tw": "zht"}
LIMIT = 4 * 1024 * 1024
# Per-process backoff only. Never write API responses, keys or download URLs to disk.
_retry_at = 0.0


class ProviderError(Exception):
    """A safe message for the caller. Never use the upstream error body."""


def vault():
    if sys.platform != "darwin" or "BANMU_HOME" in os.environ:
        raise ProviderError("仅在正常的 macOS 用户环境中管理 API Key。")
    from keyring.backends.macOS import Keyring
    return Keyring()


def get_key():
    # Read on demand so a running agent can pick up changes without a restart.
    try:
        return vault().get_password(SERVICE, ACCOUNT) or ""
    except Exception:
        return ""  # Keychain unavailable. Keep the original providers working.


def _backoff(seconds):
    global _retry_at
    _retry_at = max(_retry_at, time.monotonic() + max(1, min(seconds, 86400)))


def _read(response):
    started = time.monotonic()
    chunks = bytearray()
    for chunk in response.iter_content(32768):
        if len(chunks) + len(chunk) > LIMIT or time.monotonic() - started > 18:
            raise ProviderError("响应过大或超时。")
        chunks.extend(chunk)
    return bytes(chunks)


def _api(key, *, params=None, file_id=None):
    """Only the fixed API origin receives the key. Never replay a download POST."""
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,256}", key):
        raise ProviderError("请检查 API Key 格式。")
    headers = {"Api-Key": key, "User-Agent": USER_AGENT, "Accept": "application/json"}
    if file_id is None:
        url = API + "/subtitles?" + urlencode(sorted(params.items()))
        method, body = "GET", None
    else:
        url = API + "/download"
        method, body = "POST", {"file_id": file_id, "sub_format": "srt"}
    try:
        with requests.Session() as session:
            session.trust_env = False
            for attempt in range(2):
                with session.request(method, url, headers=headers, json=body, stream=True,
                                     timeout=(4, 8), allow_redirects=False) as response:
                    code = response.status_code
                    if code in (301, 302, 307, 308) and not attempt and method == "GET":
                        # Accept only a canonicalization of the exact same search.
                        target = urljoin(url, response.headers.get("Location", ""))
                        old, new = urlsplit(url), urlsplit(target)
                        if (new.scheme == old.scheme and new.netloc == old.netloc
                                and new.path == old.path and not new.fragment
                                and sorted(parse_qsl(new.query, keep_blank_values=True)) ==
                                sorted(parse_qsl(old.query, keep_blank_values=True))):
                            url = target
                            continue
                    if code in (401, 403):
                        raise ProviderError("OpenSubtitles.com 拒绝访问，请核对 API Key 和应用权限。")
                    if code == 429:
                        wait = response.headers.get("Retry-After", "")
                        _backoff(int(wait) if re.fullmatch(r"\d{1,6}", wait) else 60)
                        raise ProviderError("请求过于频繁，请稍后重试。")
                    if code == 406:
                        _backoff(3600)
                        raise ProviderError("下载额度不足，请稍后重试。")
                    if code != 200:
                        raise ProviderError("OpenSubtitles.com 请求失败，请稍后重试。")
                    result = json.loads(_read(response))
                    if isinstance(result, dict):
                        return result
                    raise ProviderError("OpenSubtitles.com 返回格式异常。")
    except (requests.RequestException, OSError, ValueError, RecursionError, OverflowError):
        raise ProviderError("无法读取 OpenSubtitles.com，请检查网络后重试。") from None


def _results(key, params):
    rows = _api(key, params=params).get("data")
    if not isinstance(rows, list):
        raise ProviderError("OpenSubtitles.com 搜索响应格式异常。")
    return rows


def verify(key):
    # A public language list also succeeds without a key. Test an authenticated
    # metadata search against a fixed public movie instead. No download request.
    _results(key, {"imdb_id": 133093, "languages": "zh-cn"})


def _number(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value):
        return int(value)
    return None


def _candidate(item, imdb, season, episode):
    attrs = item.get("attributes") if isinstance(item, dict) else None
    if not isinstance(attrs, dict):
        return
    details, files = attrs.get("feature_details"), attrs.get("files")
    if not isinstance(details, dict) or not isinstance(files, list) or len(files) != 1:
        return
    if any(attrs.get(k) for k in ("foreign_parts_only", "machine_translated", "ai_translated")):
        return
    if _number(attrs.get("nb_cd", 1)) != 1 or not isinstance(files[0], dict):
        return
    kind = str(details.get("feature_type", "")).lower()
    if season is None:
        if (kind not in ("", "movie") or _number(details.get("imdb_id")) != imdb
                or details.get("episode_number") not in (None, "", 0, "0")):
            return
    elif (kind not in ("", "episode") or _number(details.get("parent_imdb_id")) != imdb
          or _number(details.get("season_number")) != season
          or _number(details.get("episode_number")) != episode):
        return
    language = LANGUAGES.get(str(attrs.get("language", "")).lower())
    file_id = _number(files[0].get("file_id"))
    title = files[0].get("file_name") or attrs.get("release")
    release = attrs.get("release") or ""
    if (not language or not file_id or file_id < 1 or not isinstance(title, str)
            or not isinstance(release, str) or not title.strip()):
        return
    # Names in the API often have no extension. POST /download requests SRT.
    name = re.sub(r"(?i)\.(?:srt|ssa|ass|vtt|sub)$", "", title.strip()) + ".srt"
    fps = attrs.get("fps")
    rate = round(fps * 1000) if type(fps) in (float, int) and 0 < fps < 200 else None
    return dict(file_id=file_id, lang=language, subtitleFileName=name,
                movieReleaseName=release, fpsMilli=rate, season=season, episode=episode,
                format="srt", source="OpenSubtitles.com")


def search(film, key):
    if time.monotonic() < _retry_at:
        return []
    if not re.fullmatch(r"tt[0-9]{7,10}", film.imdb) or (film.season is None) != (film.episode is None):
        return []
    imdb = int(film.imdb[2:])
    params = {"languages": ",".join(sorted(LANGUAGES))}
    if film.season is None:
        params.update(imdb_id=imdb, type="movie")
    else:
        params.update(parent_imdb_id=imdb, season_number=film.season,
                      episode_number=film.episode, type="episode")
    rows = []
    for item in _results(key, params)[:100]:
        row = _candidate(item, imdb, film.season, film.episode)
        if row:
            rows.append(row)
    return rows


def _file(url):
    # The signed download link is a separate credential. No Api-Key, cookies
    # from the API, redirects to third parties, or URLs in user-facing errors.
    try:
        with requests.Session() as session:
            session.trust_env = False
            for attempt in range(3):
                if not isinstance(url, str) or len(url) > 4096:
                    raise ProviderError("下载地址无效。")
                parts = urlsplit(url)
                if (parts.scheme != "https" or parts.netloc not in ("www.opensubtitles.com",
                        "opensubtitles.com", "dl.opensubtitles.com", "download.opensubtitles.com")
                        or parts.fragment or not parts.path.startswith("/download/")):
                    raise ProviderError("下载地址未通过检查。")
                with session.get(url, headers={"User-Agent": USER_AGENT}, stream=True,
                                 timeout=(4, 8), allow_redirects=False) as response:
                    if response.is_redirect and attempt < 2:
                        url = urljoin(url, response.headers["Location"])
                        continue
                    if response.status_code == 200:
                        return _read(response)
                    raise ProviderError("临时字幕文件不可用。")
    except (requests.RequestException, OSError, ValueError, KeyError):
        raise ProviderError("字幕文件获取失败。") from None


def download(file_id, key):
    if type(file_id) is not int or file_id <= 0:
        raise ProviderError("字幕文件编号无效。")
    if time.monotonic() < _retry_at:
        raise ProviderError("下载额度暂不可用。")
    ticket = _api(key, file_id=file_id)
    if _number(ticket.get("remaining")) == 0:
        try:
            reset = datetime.fromisoformat(ticket["reset_time_utc"])
            wait = reset.timestamp() - time.time() if reset.tzinfo else 3600
        except (KeyError, ValueError, TypeError, OSError, OverflowError):
            wait = 3600
        _backoff(wait)
    return _file(ticket.get("link"))
