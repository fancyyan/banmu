"""LaunchAgent for one user's paired television. No inbound Mac network port."""
import os
import settings
import asyncio,signal,ipaddress,re,subprocess,contextlib,time
import apple,house,headless
import fcntl,json
from remote import Error

STATUS=settings.STATE/".agent-state"
def status(value):
    try:
        if not STATUS.is_file() or STATUS.read_text()!=value:STATUS.write_text(value)
    except OSError:pass

TIMING=settings.STATE/".agent-timing"
def current_timing(value):
    try:
        data=json.dumps(value,separators=(',',':'))
        if not TIMING.is_file() or TIMING.read_text()!=data:TIMING.write_text(data)
    except OSError:pass

def dns(*args):
    with subprocess.Popen(['/usr/bin/dns-sd',*args],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True) as p:
        try: raw=p.communicate(timeout=2.2)[0]
        except subprocess.TimeoutExpired:
            p.terminate()
            raw=p.communicate(timeout=3)[0]
    return raw
def address(name,default):
    try:
        service=dns('-L',name,'_airplay._tcp','local.')
        found=re.search(r'can be reached at (\S+\.local\.):',service)
        if found:
            values=dns('-G','v4',found[1])
            for ip in re.findall(r'\b(?:\d{1,3}\.){3}\d{1,3}\b',values):
                a=ipaddress.IPv4Address(ip)
                if a.is_private and not a.is_loopback and not a.is_link_local:return ip
    except Exception:pass
    return default

async def session(stop,host,apple_host,name):
    status("tv")
    remote=await asyncio.to_thread(house.enrolled,host)
    tv=None
    try:
        state=await asyncio.to_thread(remote,"status")
        if not state.get('auto'):raise Error('自动跟随未开启')
        # Never let the previous clock keep advancing during a reconnect.
        if state.get("playing"):await asyncio.to_thread(remote,"pause")
        status("apple")
        await asyncio.to_thread(remote.panel,{'sync':'正在连接 Apple TV','files':[],'choices':[]})
        tv,watch=await apple.connect(apple_host,name,no_pair=True)
        status("watching")
        await headless.run(tv,watch,remote,stop,current_timing)
    finally:
        if tv:
            with contextlib.suppress(Exception):await apple.close(tv)
        remote.close()
        current_timing({})

async def main():
    stop=asyncio.Event()
    loop=asyncio.get_running_loop()
    for sig in [signal.SIGTERM,signal.SIGINT]:loop.add_signal_handler(sig,stop.set)
    n=0
    config=settings.load()
    host,atv=config["tv"],config["apple"]
    while not stop.is_set():
        if not settings.CONFIG.exists():
            status('pair-tv')
        else:
            t=time.monotonic()
            try:
                with open(settings.LOCK,'a') as lock:
                    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except BlockingIOError:status('manual')
                    else:
                        await session(stop,host,atv,config["name"])
                        break
            except Exception as exc:
                if time.monotonic()-t>30:n=0
                try:reason=STATUS.read_text()
                except OSError:reason='unknown'
                status(reason+'-'+type(exc).__name__)
                n+=1
                if n==2 or n%12==0:
                    atv=await asyncio.to_thread(address,config['name'],config['apple'])
        try:await asyncio.wait_for(stop.wait(),min(35,2**min(n+1,6)))
        except asyncio.TimeoutError:pass
    status('stopped')

if __name__=='__main__':
    os.umask(0o077)
    asyncio.run(main())
