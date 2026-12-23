"""Apple TV metadata only. Never publish a PIN, setting or protocol log."""
import asyncio, hashlib, logging, re, settings
from getpass import getpass
from settings import SetupError
import pyatv
from pyatv.const import Protocol
from pyatv.storage.memory_storage import MemoryStorage

logging.disable(logging.CRITICAL)
KEY_SERVICE=settings.LABEL+".appletv"
HBO={"com.wbd.stream","com.hbo.hbomax","com.hbo.hbonow","com.hbo.max"}
def pin_prompt():
    code = getpass("请输入 Apple TV 上的 4 位验证码（输入时不显示）  ").strip()
    if not re.fullmatch(r'[0-9]{4}',code):
        raise SetupError("需要电视上显示的四位数字")
    return code

def keyring():
    if settings.ISOLATED:raise SetupError("测试模式不访问钥匙串")
    from keyring.backends.macOS import Keyring
    return Keyring()
class Watch:
    lost=False
    def connection_lost(self,exc): self.lost=True
    def connection_closed(self): self.lost=True

async def connect(host, name, fresh=False, no_pair=False):
    host=settings.lan(host)
    loop=asyncio.get_running_loop()
    mem=MemoryStorage()
    ds=await pyatv.scan(loop,hosts=[host],protocol=Protocol.AirPlay,timeout=4,storage=mem)
    known=[d for d in ds if str(d.address)==host and d.name==name and d.device_info.model.name.startswith('AppleTV')]
    if len(known)!=1: raise SetupError("没有在指定地址找到唯一的 Apple TV，请核对网络和设备名称")
    config=known[0]
    service=config.get_service(Protocol.AirPlay)
    if not service or not service.identifier: raise SetupError("电视未提供可确认的设备标识")
    aid=hashlib.sha256(service.identifier.encode()).hexdigest()[:24]
    marker=settings.STATE/('.paired-'+aid)
    cred=None
    if not fresh and marker.exists():
        cred=await asyncio.to_thread(lambda:keyring().get_password(KEY_SERVICE,aid))
    remember=False
    if not cred:
        if no_pair:raise SetupError("尚未记住配对")
        print("Apple TV 已确认，正在请求屏幕验证码。",flush=True)
        p=await pyatv.pair(config, Protocol.AirPlay, loop,storage=mem,name="Banmu Mac")
        try:
            await asyncio.wait_for(p.begin(),20)
            code=await asyncio.to_thread(pin_prompt)
            remember=True
            p.pin(code)
            del code
            await asyncio.wait_for(p.finish(),20)
            if not p.has_paired:raise SetupError("配对未完成")
            cred=p.service.credentials
        finally:
            await p.close()
    if not cred:raise SetupError("没有可用的配对记录")
    config.set_credentials(Protocol.AirPlay,cred)
    atv=await asyncio.wait_for(pyatv.connect(config,loop,storage=mem),20)
    monitor=Watch()
    atv.listener=monitor
    if remember:
        try:
            await asyncio.to_thread(lambda:keyring().set_password(KEY_SERVICE,aid,cred))
            marker.touch(mode=0o600)
            print("Apple TV 配对记录已保存到本机钥匙串。",flush=True)
        except Exception:
            await close(atv)
            raise SetupError("未能保存到钥匙串，请确认授权后重新运行 setup") from None
    print("Apple TV 已连接。",flush=True)
    return atv,monitor

def is_hbo(app):
    if not app:return False
    ident=(app.identifier or '').lower()
    return ident in HBO or (app.name or '').lower().strip() in {'hbo max','max','hbomax'}

def movie_title(player):
    # Max on tvOS can publish the movie name as now-playing artist.
    # Ignore stream addresses, opaque IDs and placeholders, never use another app.
    name=(getattr(player,"title",None) or "").strip()
    if name and name.casefold() not in {"hbo max","hbomax","max","unknown","movie","正片","未知"}:
        return name
    candidate=(getattr(player,"artist",None) or "").strip()
    if (not candidate or len(candidate)>120 or not candidate.isprintable()
            or any(ch in candidate for ch in ("@","/","\\","=","?token"))
            or re.fullmatch(r"[0-9A-Fa-f-]{24,}",candidate)
            or not any(c.isalnum() for c in candidate)
            or candidate.casefold() in {"max","hbo","hbo max","hbomax","unknown","movie","advertisement","正片","广告","未知"}):
        return ""
    return candidate

def asset_key(row,raw):
    # Keep existing movie associations intact. An episode may share both
    # a provider identifier and a rounded duration with its neighbour.
    token=row['app']+'|'+str(raw)+'|'+str(row['duration'])
    if row.get('series') or row.get('season') is not None or row.get('episode') is not None:
        series=(row.get('series') or '').strip().casefold()
        token+='|series|'+series+'|'+str(row.get('season'))+'|'+str(row.get('episode'))
        if row.get('season') is None or row.get('episode') is None:
            token+='|'+str(row.get('title') or '').casefold()
    return hashlib.sha256(token.encode()).hexdigest()

def series_label(player):
    series=(getattr(player,'series_name',None) or '').strip()
    if series:return series
    # HBO Max pairs the single episode title with the show in artist.
    title=(getattr(player,'title',None) or '').strip()
    artist=(getattr(player,'artist',None) or '').strip()
    if (title and artist and title.casefold()!=artist.casefold()
            and artist.casefold() not in {'hbo','hbo max','max','hbomax','unknown','movie'}
            and all(len(x)<=120 and x.isprintable() and not any(c in x for c in ('@','://','?token','=',"\\"))
                    and not re.fullmatch(r"[0-9A-Fa-f-]{24,}",x) for x in (title,artist))):
        return artist
    return ""

async def read(atv,monitor,with_id=False):
    if monitor.lost:raise SetupError("Apple TV 连接已断开")
    player=await asyncio.wait_for(atv.metadata.playing(),5)
    app=atv.metadata.app
    if not is_hbo(app):return None
    row=dict(app=app.identifier or app.name,title=movie_title(player),state=player.device_state.name,
        position=player.position,duration=player.total_time,season=player.season_number,
        episode=player.episode_number,series=series_label(player))
    if with_id:
        # Never log the app-supplied identifier or store it in plain text.
        raw=player.content_identifier
        # Expose only an exact public IMDb movie number to the title resolver.
        # An arbitrary ID, session URL or provider UUID must stay on the Mac.
        if isinstance(raw,str) and re.fullmatch(r"tt[0-9]{7,10}",raw):
            row['imdb']=raw
        if raw and str(raw).strip().casefold() not in ('0','null','unknown','none','undefined','default'):
            row['asset']=asset_key(row,raw)
        else:row['asset']=''
    return row

async def close(atv):
    pending=atv.close()
    if pending:await asyncio.wait(pending,timeout=4)
