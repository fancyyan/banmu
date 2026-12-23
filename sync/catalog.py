"""Resolve exactly one local subtitle. Do not infer movie identity from runtime."""
import json, re, unicodedata
import settings
from remote import LIB

def key(s):
    return "".join(ch for ch in unicodedata.normalize('NFKC',s).casefold() if ch.isalnum())

def label(s):
    if not s:return ''
    if s.episode is not None or s.season is not None or s.series:
        if not s.series or s.season is None or s.episode is None:return ''
        return f"{s.series} S{s.season:02d}E{s.episode:02d}"
    return s.title.strip()

def identity(s,asset):
    if not s:return None
    return (s.app,key(s.title),s.series,s.season,s.episode,s.duration,asset)

def subtitle(path):
    if path.suffix.lower()!='.srt' or path.is_symlink() or not path.is_file():return False
    if not 0<path.stat().st_size<=4194304:return False
    # Only allow plain subtitle files and never upload a similarly named non-SRT.
    data=path.read_bytes()
    return bool(re.search(rb'\d{1,4}:\d\d:\d\d[,.]\d{1,3}\s*-->\s*\d{1,4}:\d\d:\d\d[,.]\d{1,3}',data.replace(b'\x00',b'')))

def local_files():
    items=[]
    # A file may be moved or replaced while the user updates the library.
    try:paths=list(LIB.iterdir())
    except FileNotFoundError:paths=[]
    for p in paths:
        try:
            if not p.name.startswith('.') and subtitle(p):items.append(p)
        except OSError:continue
    return sorted(items,key=lambda x:x.name.casefold())

def resolve(s,asset,files,bindings):
    if not s or not s.duration or s.duration<30:return None
    if asset and asset in bindings:
        matched=[f for f in files if f.name==bindings[asset]]
        return matched[0] if len(matched)==1 else None
    k=key(label(s))
    if not k:return None
    hits=[]
    for p in files:
        base=re.sub(r'(?i)[. _-](zh[._-]?(cn|hans|tw|hant)|chs|cht|简体|繁体|中文)$','',p.stem)
        if key(base)==k:hits.append(p)
    return hits[0] if len(hits)==1 else None

def load():
    path=settings.STATE/'associations.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}

def save(bindings):
    # Publish a complete file with private permissions, even on first use.
    settings.STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    data=json.dumps(bindings,ensure_ascii=False,indent=2).encode('utf-8')
    settings.write(settings.STATE/'associations.json',data)
