"""Lookup and download subtitles from public and optional authenticated sources."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from functools import lru_cache
from urllib.parse import quote, urlencode, urlsplit
import json, os, re, tempfile, time
import requests
import os_provider
from remote import LIB
from catalog import key, subtitle

CM='v3-cinemeta.strem.io'
CM_LIVE='cinemeta-live.strem.io'
TS='api.thesubtitledb.org'
OS='opensubtitles-v3.strem.io'
IMDB=r'tt[0-9]{7,10}'
ABOUT='影片信息由 Cinemeta 提供。可选接入 OpenSubtitles.com。其他字幕来源为 The Subtitle DB (https://thesubtitledb.org) 和 OpenSubtitles v3 (Stremio)。'
class LookupFailure(Exception):pass
class SourceUnavailable(LookupFailure):pass

def plain(value):
    return ''.join(c for c in str(value) if c.isprintable()).strip()[:130]

def get(url, *, file=False, _storage=False, _live=False):
    u=urlsplit(url)
    allowed=(u.netloc==TS and re.fullmatch('/get/[0-9]+',u.path) or
             _storage and u.netloc=='files.thesubtitledb.org' or
             re.fullmatch(r'subs[0-9]*\.strem\.io',u.netloc)) if file else (u.netloc in {TS,OS,CM} or (_live and u.netloc==CM_LIVE))
    if u.scheme!='https' or not allowed or u.fragment or len(url)>4096:
        raise LookupFailure("来源地址不符合要求")
    cap=4*1024*1024
    try:
        with requests.Session() as session:
            session.trust_env=False
            session.headers.update({'User-Agent':'Banmu/0.3.0 (+https://github.com/fancyyan/banmu)'})
            start=time.monotonic()
            with session.get(url,timeout=(4,8),stream=True,allow_redirects=False) as r:
                # Some Cinemeta entries redirect to the live service. Follow only
                # this fixed HTTPS origin, exactly the same movie/series ID, once.
                if (not file and not _live and u.netloc==CM and r.is_redirect
                        and re.fullmatch(r'/meta/(?:movie|series)/tt[0-9]{7,10}\.json',u.path)
                        and not u.query and r.headers.get('location')==f'https://{CM_LIVE}{u.path}'):
                    return get(f'https://{CM_LIVE}{u.path}',_live=True)
                if file and u.netloc==TS and not _storage and r.is_redirect:
                    target=r.headers.get("location","")
                    if urlsplit(target).netloc!='files.thesubtitledb.org':
                        raise LookupFailure('下载地址未通过检查')
                    return get(target,file=True,_storage=True)
                if r.status_code==429:raise SourceUnavailable('字幕来源暂时限流，请稍后再试')
                if r.status_code>=500:raise SourceUnavailable("来源暂不可用")
                if r.status_code!=200:raise LookupFailure('来源暂不可用或没有该条目')
                if int(r.headers.get("Content-Length") or 0)>cap:raise LookupFailure('文件过大')
                data=bytearray()
                for block in r.iter_content(32768):
                    if time.monotonic()-start>18:raise SourceUnavailable("来源响应超时")
                    if len(data)+len(block)>cap:raise LookupFailure("响应过大")
                    data.extend(block)
        if file:return bytes(data)
        obj=json.loads(data)
        if not isinstance(obj,dict):raise ValueError
        return obj
    except requests.RequestException:
        raise SourceUnavailable("网络异常，请稍后重试") from None
    except (ValueError,TypeError,RecursionError,OverflowError):
        raise LookupFailure('网络或来源格式异常，请稍后重试') from None

@dataclass(frozen=True)
class Query:
    name:str
    year:int|None=None
    season:int|None=None
    episode:int|None=None
    episode_title:str=''

    @property
    def kind(self):return 'movie' if self.season is None and not self.episode_title else 'series'

def query(text):
    text=plain(text)
    if not text or '://' in text or len(text)>120:
        raise LookupFailure('请输入片名和年份、IMDb 编号，或剧名 S01E02')
    season=episode=year=None
    m=re.search(r'(?i)\s*[sS](\d{1,3})[eE](\d{1,4})\s*$',text)
    if m:
        season,episode=map(int,m.groups())
        text=text[:m.start()].strip()
    m=re.search(r'(?:\s+|\s*[(（])((?:19|20)[0-9]{2})[)）]?\s*$',text)
    if m:
        year=int(m[1]);text=text[:m.start()].strip()
    if not key(text) or re.search(r'(?i)\bS\d{1,3}E?\b',text):
        raise LookupFailure('集号请用 S01E02，电影请填片名和年份')
    return Query(text,year,season,episode)

@dataclass(frozen=True)
class Film:
    name:str
    year:int
    imdb:str
    season:int|None=None
    episode:int|None=None
    runtime:int|None=None

    @property
    def tag(self):
        return f" S{self.season:02d}E{self.episode:02d}" if self.season is not None else ""
    @property
    def description(self):return f"{self.name} ({self.year}){self.tag}"
    @property
    def filename(self):
        name=re.sub(r'[<>:"/\\|?*]+',' ',self.name).strip('. ') or self.imdb
        name=' '.join(name.encode()[:158].decode('utf8','ignore').split())
        return f'{name} ({self.year}){self.tag} [{self.imdb}].zh-CN.srt'

def filmof(m,q):
    if not isinstance(m,dict):return None
    ident=str(m.get('imdb_id') or m.get('id') or '')
    yr=re.match(r'(19|20)\d{2}',str(m.get('year') or m.get('releaseInfo') or ''))
    name=plain(m['name']) if isinstance(m.get('name'),str) else ''
    if m.get('type',q.kind)!=q.kind or not re.fullmatch(IMDB,ident) or not yr or not key(name):return None
    if q.year and int(yr[0])!=q.year:return None
    minutes=re.fullmatch(r'([1-9][0-9]{0,3})\s*min',str(m.get("runtime") or ''))
    return Film(name,int(yr[0]),ident,q.season,q.episode,int(minutes[1])*60 if minutes and not m.get('type')=='series' else None)

def detail(f,*,verify=False):
    if f.tag or (f.runtime and not verify):return f
    meta=get(f'https://{CM}/meta/movie/{f.imdb}.json').get("meta",{})
    row=filmof(meta,Query(f.name))
    if not row or row.imdb!=f.imdb or meta.get("id",f.imdb)!=f.imdb:
        raise LookupFailure("无法核实电影编号")
    # A premiere and a local release may be in adjacent years. Only reconcile
    # them for the same ID and title. Keep the catalog year for cached files.
    if row.year!=f.year:
        if abs(row.year-f.year)!=1 or title_key(row.name)!=title_key(f.name):
            raise LookupFailure("无法核实电影年份")
        row=replace(row,year=f.year)
    return row

def compatible(f,duration):
    return not duration or not f.runtime or abs(f.runtime-duration)<=max(150,min(360,f.runtime*.04))

def title_key(name):
    return key(name.replace("&"," and "))

def match_movies(exact,duration):
    """Check all namesakes before picking. Limit network work, not matches."""
    deadline=time.monotonic()+15
    def verify(f):
        if time.monotonic()<deadline:
            try:return detail(f,verify=True)
            except LookupFailure:pass
        # Unknown runtime must not eliminate a potential competing version.
        return replace(f,runtime=None)

    # lookup runs off the playback thread. Preserve catalog order even when
    # detailed records arrive out of order. Never auto-pick from a prefix.
    known=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        # Submit small batches so even a large catalog can't fill the queue.
        for start in range(0,len(exact),4):
            batch=list(pool.map(verify,exact[start:start+4]))
            known.extend(batch)
            if start+4<len(exact) and time.monotonic()>=deadline:
                known.extend(replace(f,runtime=None) for f in exact[start+4:])
                break
    name=title_key(exact[0].name)
    possible=[f for f in known if title_key(f.name)==name and compatible(f,duration)]
    if len(possible)==1 and possible[0].runtime:
        return possible[0],known
    # In the picker, put viable versions ahead of ruled-out aliases.
    if len(possible)>=8:return None,possible[:8]
    return None,(possible+[f for f in known if f not in possible])[:8]

@lru_cache(maxsize=12)
def episode_index(show,year,bucket):
    # Keep only names and episode numbers locally, refresh every half hour.
    q=Query(show,year,episode_title="lookup")
    data=get(f'https://{CM}/catalog/series/top/search={quote(show,safe="")}.json')
    found={}
    for item in data.get('metas',[])[:50]:
        film=filmof(item,q)
        if film and title_key(film.name)==title_key(show):found[film.imdb]=film
    if not 1<=len(found)<=4:
        raise LookupFailure('剧名不唯一，请输入剧名和季集号')
    index={}
    for imdb,series in found.items():
        meta=get(f'https://{CM}/meta/series/{imdb}.json').get('meta',{})
        verified=filmof(meta,q)
        if not verified or verified.imdb!=imdb or title_key(verified.name)!=title_key(show):
            raise LookupFailure('剧集资料无法核实，请按季集搜索')
        for video in meta.get('videos',[]):
            if not isinstance(video,dict):continue
            sn=video.get('season')
            ep=video.get('episode',video.get('number'))
            if not str(sn).isdigit() or not str(ep).isdigit():continue
            sn,ep=int(sn),int(ep)
            if not (0<=sn<=999 and 1<=ep<=9999):continue
            if video.get('id') and video['id']!=f'{imdb}:{sn}:{ep}':continue
            label=title_key(str(video.get('name') or video.get('title') or ''))
            if label:index.setdefault(label,set()).add(Film(verified.name,verified.year,imdb,sn,ep))
    return index

def episode_match(q):
    entries=episode_index(q.name,q.year,int(time.time()//1800))
    matches=[f for f in entries.get(title_key(q.episode_title),())
             if (q.season is None or q.season==f.season) and (q.episode is None or q.episode==f.episode)]
    if not matches:raise LookupFailure('无法确认本集，请搜索剧名和季集号')
    matches.sort(key=lambda f:(f.year,f.season,f.episode))
    return (matches[0] if len(matches)==1 else None),matches[:8]

def lookup(q,duration=None):
    """Return a verified pick, or candidates for the user, never a fuzzy auto-pick."""
    if q.episode_title:return episode_match(q)
    if re.fullmatch(IMDB,q.name.lower()):
        f=filmof(get(f'https://{CM}/meta/{q.kind}/{q.name.lower()}.json').get('meta'),q)
        if not f or f.imdb!=q.name.lower():raise LookupFailure('未找到该 IMDb 电影或剧集')
        return (f if compatible(f,duration) else None),[f]
    # Only the title goes to the catalog. No device ID, IP, access code or position.
    res=get(f'https://{CM}/catalog/{q.kind}/top/search={quote(q.name,safe="")}.json')
    results={}
    # Scan the full movie response: truncating it before title comparison
    # could silently drop a remake and turn a tie into a false match.
    rows=res.get('metas',[])
    for row in (rows if q.kind=='movie' else rows[:50]):
        f=filmof(row,q)
        if f:results[f.imdb]=f
    candidates=list(results.values())
    exact=[f for f in candidates if title_key(f.name)==title_key(q.name)]
    if not candidates:raise LookupFailure('找不到对应条目，请尝试英文原名或 IMDb 编号')
    # Numeric titles, reboots and remakes should never be chosen by popularity.
    if len(exact)==1:
        f=exact[0]
        if duration and not f.tag:
            try:f=detail(f)
            except LookupFailure:return None,candidates[:8]
            if title_key(f.name)!=title_key(q.name) or not f.runtime or not compatible(f,duration):
                return None,[f]+[c for c in candidates if c.imdb!=f.imdb][:7]
        return f,candidates[:8]
    if len(exact)>1 and duration and not exact[0].tag:
        return match_movies(exact,duration)
    return None,(exact or candidates)[:8]

def tsdb(f):
    if f.tag:return []
    args=urlencode(dict(lang="zh,ze,zt",format='srt',limit=70,client='Banmu'))
    data=get(f'https://{TS}/v1/by-imdb/{f.imdb}?{args}')
    title=data.get("title") or {}
    if title.get("imdb")!=f.imdb or title.get("media_type")!='movie':return []
    out=[]
    for item in data.get("subtitles",{}).get("items",[])[:70]:
        if not isinstance(item,dict):continue
        lang={'zh':'zho','ze':'zhe','zt':'zht'}.get(item.get('language'))
        if not lang or item.get('format')!='srt' or item.get('ai_transcribed'):continue
        u=item.get('download_url')
        if not u or u!=f'https://{TS}/get/{item.get("id")}':continue
        name=plain(item.get('release_name') or f.name)
        out.append(dict(lang=lang,subtitleFileName=name+'.srt',movieReleaseName=name,
            url=u,SubEncoding=item.get('encoding') or '',source='The Subtitle DB'))
    return out

def opensubs(f):
    path=f'series/{f.imdb}:{f.season}:{f.episode}' if f.tag else 'movie/'+f.imdb
    data=get(f'https://{OS}/subtitles/{path}.json')
    return [dict(row,source='OpenSubtitles v3') for row in data.get('subtitles',[])[:2500]
            if isinstance(row,dict) and row.get('url') and isinstance(row.get('url'),str)
            and re.fullmatch(r'https://subs[0-9]*\.strem\.io/[^#]+',row['url'])]

@dataclass(frozen=True)
class Result:
    path:Path
    provider:str
    cues:int

# The TV adapter supplies a publisher for its single-process private library.
_publish_new = os.link

def save_new(path,data):
    # Publish atomically on the same volume without replacing any existing file.
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.banmu-',delete=False) as tmp:
        try:
            tmp.write(data);tmp.flush()
            _publish_new(tmp.name,path)
        except FileExistsError:
            if not subtitle(path):raise LookupFailure('存在同名文件，已保留原文件')
        finally:
            Path(tmp.name).unlink(missing_ok=True)

def _candidates(f,api_key,errors):
    """Keep download authority tied to the search that produced the candidate."""
    from subtitles import preferred_max,ranked
    direct=None
    if api_key:
        try:
            rows=ranked(os_provider.search(f,api_key),f.season,f.episode)
            if rows:direct=rows[0]
        except (os_provider.ProviderError,LookupFailure,ValueError,KeyError,TypeError,AttributeError):
            errors.append(LookupFailure("OpenSubtitles.com 暂不可用"))
    if direct and preferred_max(direct):
        yield True,direct
        # A failed ticket or invalid file has already used our one attempt.
        direct=None

    # Search public metadata concurrently. Preserve source order on equal
    # scores regardless of which request finishes first. Files stay serial.
    pool=[direct] if direct else []
    with ThreadPoolExecutor(max_workers=2) as executor:
        sources=(opensubs,) if f.tag else (tsdb,opensubs)
        searches=[executor.submit(source,f) for source in sources]
        for search in searches:
            try:pool.extend(search.result())
            except (LookupFailure,TypeError,KeyError,AttributeError,ValueError) as exc:
                errors.append(exc)
    for row in ranked(pool,f.season,f.episode):
        # An untrusted public response might also contain a file_id or source.
        yield row is direct,row

def fetch(f,duration=None,folder=LIB):
    from subtitles import prepare
    if not compatible(f,duration):raise LookupFailure('片长与影片版本不符，请核对年份和片名')
    path=folder/f.filename
    if path.exists() or path.is_symlink():
        if subtitle(path):return Result(path,"本地字幕库",path.read_bytes().count(b'-->'))
        raise LookupFailure('已存在同名文件，未覆盖，请先核对文件')
    errors=[]
    api_key=os_provider.get_key()
    attempts={}
    for direct,row in _candidates(f,api_key,errors):
        provider="OpenSubtitles.com" if direct else row['source']
        if attempts.get(provider,0)>=3:continue
        attempts[provider]=attempts.get(provider,0)+1
        try:
            raw=os_provider.download(row["file_id"],api_key) if direct else get(row['url'],file=True)
            data=prepare(raw,row,duration=duration or f.runtime)
        except os_provider.ProviderError:
            errors.append(LookupFailure("OpenSubtitles.com 暂不可用"))
            continue
        except (LookupFailure,ValueError,KeyError,TypeError,AttributeError) as exc:
            errors.append(exc)
            if isinstance(exc,SourceUnavailable):attempts[provider]=3
            continue
        save_new(path,data)
        return Result(path,provider,data.count(b'-->'))
    if errors and all(isinstance(e,LookupFailure) for e in errors):
        raise LookupFailure("来源暂不可用，未改动本地文件，请稍后再试")
    raise LookupFailure('没找到合适的中文字幕，仍可在字幕库里放入自己的 .srt')

def show_choices(items):
    print("有多个版本或片名未精确匹配，请按片名和年份选择。")
    for n,x in enumerate(items,1):print(f"  {n}. {x.description} · {x.imdb}")
