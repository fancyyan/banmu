"""Conservative alignment of episode SRTs using matching external English SDH cues.

No player text, video, audio, credentials or playback positions leave the Mac.
English cues are compared in memory. Only numerical measurements are cached.
"""
import asyncio
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import hashlib,json
import re
import statistics
import time

import download
import finder
import settings
from catalog import key

@dataclass(frozen=True)
class Profile:
    """Edition-specific offsets in seconds relative to the opening theme."""
    pre_roll: float
    to_theme: float
    through_intro: float


# A distribution format's offsets describe how the two skip actions relate
# to the opening theme. They are independent of episode timestamps.
MAX_108S_OPENING = Profile(pre_roll=21.0, to_theme=2.0, through_intro=108.0)

# Public IMDb series ID and season. Unlisted editions use generic_delay().
PROFILES = {
    ("tt11198330", 2): MAX_108S_OPENING,
}


@dataclass(frozen=True)
class Alignment:
    # Music start measured in the long and short English masters.
    intro: float
    short_intro: float
    # Where the theme would be on the supplied Chinese track.
    track_intro: float
    matched: int
    confidence: float
    intro_length: float|None = None

_STAMP=re.compile(r"^(\d{1,2}):([0-5]\d):([0-5]\d)[,.](\d{3})\s*-->")
_HI=re.compile(r"(?:^|[. _-])(?:hi|sdh)(?:[. _-]|$)",re.I)
_MAX=re.compile(r"(?:^|[. _+-])(?:hmax|hbo[ ._-]?max|max)(?:[. _+-]|$)",re.I)
_MARK=re.compile(r"\b(?:theme(?: song| music)? (?:plays|playing|begins|starts)|opening (?:theme|credits|titles)|main title music)\b",re.I)
_BAD=re.compile(r"\b(?:sample|trailer|forced|commentary|bluray|bdrip)\b",re.I)

def parse(raw):
    if len(raw)>4194304 or b'\x00' in raw:return []
    text=raw.decode('utf-8-sig','replace').replace('\r','')
    result=[]
    for part in re.split(r"\n[ \t]*\n",text.strip()):
        rows=part.strip().splitlines()
        if rows and rows[0].strip().isdigit():rows=rows[1:]
        if len(rows)<2:continue
        stamp=_STAMP.match(rows[0].strip())
        if not stamp:continue
        h,m,s,ms=map(int,stamp.groups())
        line=re.sub(r"<[^>]{1,80}>","", " ".join(rows[1:])[:500]).strip().casefold()
        result.append((h*3600+m*60+s+ms/1000,line))
        if len(result)>12000:return []
    return sorted(result)

def theme(cues):
    return next((at for at,line in cues if at<300 and len(line)<90 and _MARK.search(line)
                 and any(t in line for t in ('[','(','♪'))),None)

_END=re.compile(r"\b(?:theme(?: song| music)?|opening (?:theme|titles|credits)) (?:concludes|ends|fades(?: out)?|stops)\b",re.I)

def theme_duration(rows,begin):
    ends=[end for end,text in rows if 28<=end-begin<=178 and len(text)<90
          and any(c in text for c in ('[','(','♪')) and _END.search(text)]
    if len(ends)==1:return ends[0]-begin

def dialogue(rows):
    # Only unique spoken phrases are suitable for aligning different masters.
    values=[(at,key(line)) for at,line in rows if not any(c in line for c in '[]()♪')]
    counts=Counter(k for _,k in values)
    return {k:at for at,k in values if len(k)>=10 and counts[k]==1}

def event_score(times,ref):
    # Score independent caption starts across the whole episode. An
    # incidental overlap with an isolated spoken line is insufficient.
    points=[at for at,_ in ref]
    hits=[]
    for t in times:
        i=bisect_left(points,t)
        if any(abs(p-t)<=.27 for p in points[max(0,i-1):i+1]):hits.append(t)
    if len(hits)<35 or hits[-1]-hits[0]<(times[-1]-times[0])*.55:return 0.
    return len(hits)/len(times)

def measure(chinese,short,long):
    a=theme(short); b=theme(long)
    if a is None or b is None or not (0<=a<=30 and 25<=b-a<=240):return
    aa=dialogue(short); bb=dialogue(long)
    pairs=[(at,bb[k]-at) for k,at in aa.items() if k in bb and at>a+70 and abs(bb[k]-at-(b-a))<2.0]
    if len(pairs)<45 or len(pairs)<.48*min(len(aa),len(bb)):return
    if max(t for t,_ in pairs)-min(t for t,_ in pairs)<max(500,short[-1][0]*.60):return
    if abs(statistics.median(d for _,d in pairs)-(b-a))>.65:return
    times=[t for t,_ in chinese]
    if len(times)<45:return
    first=event_score(times,short)
    second=event_score(times,long)
    if max(first,second)<.45 or abs(first-second)<.25:return
    start_end=theme_duration(short,a)
    full_end=theme_duration(long,b)
    length=None
    if start_end and full_end and abs(start_end-full_end)<.75:
        length=(start_end+full_end)/2
    return Alignment(b,a,a if first>second else b,len(pairs),round(max(first,second),3),length)

def refs(f,rows):
    result=[[],[]]
    for r in rows:
        if r.get('lang')!='eng':continue
        name=r.get('subtitleFileName') or ''
        if not isinstance(name,str) or not name.lower().endswith('.srt') or len(name)>240:continue
        if not _HI.search(name) or _BAD.search(name):continue
        tags=re.findall(r'(?i)(?<![a-z0-9])s(\d{1,3})[ ._-]*e(\d{1,4})(?!\d)',name)
        if not tags or {(int(s),int(e)) for s,e in tags}!={(f.season,f.episode)}:continue
        if not key(name).startswith(key(f.name)):continue
        if any(str(r.get(n)) not in ('None','0',str(v)) for n,v in [('season',f.season),('episode',f.episode)]):continue
        if _MAX.search(name):result[0].append(r)
        elif not re.search(r'(?i)amzn|amazon|itunes',name):result[1].append(r)
    # A second release of the same short cut is a poor recap reference.
    result[1].sort(key=lambda r:bool(re.search('(?i)nhtfs|internal',r['subtitleFileName'])))
    return result

@lru_cache(maxsize=24)
def inspect_file(f,path,mtime,size,bucket):
    if size>4194304 or path.is_symlink():return
    chinese=parse(path.read_bytes())
    candidates=refs(f,finder.opensubs(f))
    if not all(candidates):return
    first=None
    for i,group in enumerate(candidates):
        for row in group[:2]:
            try:cues=parse(finder.get(row['url'],file=True))
            except finder.LookupFailure:continue
            at=theme(cues)
            if at is None:continue
            if i==0 and at<=30:
                first=cues
                break
            if i==1 and first and at>30:
                aligned=measure(chinese,first,cues)
                if aligned:return aligned
        if not first:return

def inspect_track(f,path):
    try:
        stat=path.stat()
        return inspect_file(f,path,stat.st_mtime_ns,stat.st_size,int(time.time()//3600))
    except Exception:
        # A failed optional alignment must not displace a working track.
        return None

def episode(path):
    if not path:return
    m=download.CACHED.fullmatch(path.name)
    if not m or not m[3]:return
    return finder.Film(m[1],int(m[2]),m[5],int(m[3]),int(m[4]))

def landing_delay(ref,profile,start,landing):
    """Return delay in seconds, or None. Never infer one from duration alone."""
    # A seek is not labelled as a skip by Apple TV. Gate the destination by
    # the episode-specific theme; avoid treating ordinary 10/30s seeks as skips.
    expected=ref.intro+profile.pre_roll
    if landing-start<38:return
    if 0<=start<ref.intro and abs(landing-(expected-profile.to_theme))<=5:
        theme_at=landing+profile.to_theme
    elif (expected-9<=start<=expected+60 and
          abs(landing-(expected+profile.through_intro))<=5):
        theme_at=landing-profile.through_intro
    else:return
    delay=theme_at-ref.track_intro
    if 0<delay<300:return round(delay,3)

def paired_delay(ref,profile,jumps):
    # Skip Recap lands near the theme; Skip Intro lands just after it.
    # Require two independently observed forward discontinuities, with
    # enough ordinary progress between them and no conflict in anchors.
    candidates=[]
    for i,(start,first) in enumerate(jumps):
        if first-start<38 or start<0 or abs(first-ref.intro-profile.pre_roll+profile.to_theme)>27:continue
        for before,second in jumps[i+1:]:
            if not first<=before<=first+60 or second-before<38:continue
            one=first+profile.to_theme
            two=second-profile.through_intro
            if abs(one-two)>3:continue
            delay=(one+two)/2-ref.track_intro
            if 0<delay<300:candidates.append((round(delay,3),first,second))
    if candidates and max(x[0] for x in candidates)-min(x[0] for x in candidates)<=3:
        return candidates[0]

def generic_delay(ref,jumps):
    # For an unfamiliar show do not borrow another title's credits length,
    # pre-roll or skip points. Both cuts must mark the start AND end of
    # the theme and both observed skips must straddle those same boundaries.
    length=ref.intro_length
    if not length or len(jumps)!=2:return
    (start,a),(before,b)=jumps
    if not (0<=start<a-38 and a<=before<b-38 and before-a<length*.6):return
    if not -4<=a-ref.intro<=35 or not 0<=b-a-length<=6:return
    estimate=(a+b-length)/2-ref.track_intro
    if 0<estimate<300:return round(estimate,3),a,b

def snapshot_key(path,duration):
    # One live checkpoint for service recovery, not a history of viewing.
    return hashlib.sha256((path.name+'|'+str(path.stat().st_mtime_ns)+'|'+str(duration)).encode()).hexdigest()

def resume_points(path,duration):
    try:
        checkpoint=settings.STATE/".agent-jumps"
        if not checkpoint.is_file() or abs(time.time()-checkpoint.stat().st_mtime)>600:return []
        info=json.loads(checkpoint.read_text(encoding='utf-8'))
        if info.get("id")!=snapshot_key(path,duration):return []
        pts=info.get("points",[])
        if not isinstance(pts,list) or len(pts)>6:return []
        return [(a,b) for a,b in pts if type(a)==type(b)==int and 0<=a<b<=370]
    except (OSError,ValueError,TypeError,AttributeError):return []

def save_points(path,duration,points):
    try:
        data={"id":snapshot_key(path,duration),"points":points[-6:]}
        settings.STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
        settings.write(settings.STATE/".agent-jumps",json.dumps(data).encode('utf-8'))
    except OSError:pass

class AutoTiming:
    """Observe jumps, independently of subtitle lookup and on a single episode."""
    def __init__(self):
        self.last=None
        self.pending=None
        self.duration=None
        self.jumps=[]
        self.task=None
        self.path=None
        self.ref=None
        self.evidence=None
        self.delay_ms=0
        self.disabled=False
        self.phase="waiting"

    def close(self):
        if self.task:self.task.cancel()
        self.task=None

    def observe(self,sample):
        if self.disabled or not sample.series:return
        t=time.monotonic()
        self.duration=sample.duration
        pos=sample.position
        prev=self.last
        self.last=(t,pos,sample.state)
        if prev is None or t-prev[0]>6 or pos>370 or pos<prev[1]-1:
            self.pending=None
            return
        if self.pending:
            start,land,seen=self.pending
            if -1<=pos-land<=5 and sample.state=="Playing":
                self.jumps.append((start,land))
                self.jumps=self.jumps[-6:]
                self.pending=None
            elif pos-land>5 or t-seen>5:self.pending=None
        if pos-prev[1]>=38 and prev[2] in ('Playing','Paused'):
            self.pending=(prev[1],pos,t)

    def update(self,path,bound,engine):
        if self.disabled:return
        if bound or (self.path is not None and self.path!=path):
            self.close()
            self.disabled=True
            self.phase="manual"
            engine.set_delay(0)
            self.delay_ms=0
            return
        if path is None:return
        f=episode(path)
        if not f:return
        profile=PROFILES.get((f.imdb,f.season))
        if not profile and len(self.jumps)<2 and self.path is None:
            if not hasattr(self,"recovery_checked") and self.last and self.last[1]>170:
                self.recovery_checked=True
                saved=resume_points(path,self.duration)
                if saved and self.last[1]>saved[-1][1]+3:self.jumps=saved
            if len(self.jumps)<2:return
        if self.path is None:
            self.path=path
            if not self.jumps and self.last:
                pts=resume_points(path,self.duration)
                if pts and self.last[1]>pts[-1][1]+3:self.jumps=pts
            self.phase="checking"
            self.task=asyncio.create_task(asyncio.to_thread(inspect_track,f,path))
        if self.task and self.task.done():
            self.ref=self.task.result()
            self.phase="reference" if self.ref else "no-reference"
            self.task=None
        if not self.ref or not self.jumps or self.phase=="paired":return
        paired=paired_delay(self.ref,profile,self.jumps) if profile else generic_delay(self.ref,self.jumps)
        if paired:
            delay,first,second=paired
            self.evidence=(first,second)
            self.phase="paired"
            self.delay_ms=round(delay*1000)
            engine.set_delay(self.delay_ms)
            if self.duration and self.last and self.last[1]<=370:
                save_points(path,self.duration,self.jumps)
            return
        if self.evidence or not profile:return
        for start,land in self.jumps:
            delay=landing_delay(self.ref,profile,start,land)
            if delay is None:continue
            self.evidence=(start,land)
            self.phase="aligned"
            self.delay_ms=round(delay*1000)
            engine.set_delay(self.delay_ms)
            break

    def status(self):
        ref=self.ref
        # Only the current timing decision, no title, source URLs or user IDs.
        return dict(phase=self.phase, matched=ref.matched if ref else 0,
                    theme=ref.intro if ref else None, delay_ms=self.delay_ms,
                    landing=self.evidence[1] if self.evidence else None)
