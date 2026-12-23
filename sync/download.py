"""Shared on-demand/automatic subtitle workflow, independent of the TV session."""
import asyncio
import re
import time
from dataclasses import dataclass
import catalog
from catalog import key
from finder import (ABOUT, Film, Query, Result, LookupFailure, query, lookup, detail,
                    fetch, show_choices, plain, compatible, title_key, IMDB)
from remote import LIB

CACHED=re.compile(r'(.+) \((\d{4})\)(?: S(\d+)E(\d+))? \[(tt\d{7,10})\]\.zh-CN\.srt',re.I)

def cached(q,files):
    if q.episode_title:return None
    by_id=re.fullmatch(IMDB,q.name.casefold())
    wanted=q.name.casefold() if by_id else title_key(q.name)
    if not wanted:return None
    candidates=[]
    for f in files:
        m=CACHED.fullmatch(f.name)
        if not m:continue
        title,year,season,episode,imdb=m.groups()
        if q.year and int(year)!=q.year:continue
        numbers=(int(season),int(episode)) if season is not None else (None,None)
        if numbers!=(q.season,q.episode):continue
        if wanted!=(imdb.casefold() if by_id else title_key(title)):continue
        candidates.append(f)
    return candidates[0] if len(candidates)==1 else None

def fits(p,duration):
    if not duration:return True
    raw=p.read_bytes()
    times=re.findall(rb'-->\s*(\d+):(\d\d):(\d\d)',raw)
    if not times:return False
    h,m,s=map(int,times[-1])
    return duration*.75<=h*3600+m*60+s<=duration*1.03

def automatic(s,imdb=''):
    if s is None or s.position is None or s.state not in ('Playing','Paused'):return None
    if not s.duration or s.duration<150:return None
    if s.series or s.season is not None or s.episode is not None:
        if not s.series or len(s.series)>120 or any(x in s.series for x in ('://','@','?token')):return None
        if s.season is None or s.episode is None:
            if not key(s.title) or key(s.title)==key(s.series) or any(x in s.title for x in ('://','@')):return None
            return Query(plain(s.series),None,s.season,s.episode,plain(s.title))
        if not (0<=s.season<=999 and 1<=s.episode<=9999):return None
        return Query(plain(s.series),None,s.season,s.episode)
    if re.fullmatch(IMDB,imdb):return Query(imdb)
    if not key(s.title) or key(s.title) in ('hbomax','max','unknown','movie','正片','未知','广告'):return None
    if '://' in s.title or '@' in s.title or len(s.title)>120:return None
    try:return query(s.title)
    except LookupFailure:return None

@dataclass
class Outcome:
    result:Result|None=None
    choices:list|None=None
    message:str=''

def perform(target,duration=None):
    try:
        if isinstance(target,Query):
            p=cached(target,catalog.local_files())
            if p and fits(p,duration):
                return Outcome(Result(p,'本地字幕库',p.read_bytes().count(b'-->')))
            f,choices=lookup(target,duration)
            if not f:return Outcome(choices=choices)
        else:f=target
        if not f.tag and not f.runtime and duration:
            f=detail(f)
        if not compatible(f,duration):raise LookupFailure("影片时长不匹配，请确认当前正片、片名及年份")
        return Outcome(fetch(f,duration))
    except LookupFailure as exc:return Outcome(message=str(exc))
    except OSError:return Outcome(message='无法写入字幕库，请检查目录权限和剩余空间')
    except Exception:return Outcome(message='本次查找失败，未替换正在播放的字幕。可稍后重试。')

def display(outcome):
    if outcome.message:print(outcome.message)
    if outcome.choices:show_choices(outcome.choices)
    if outcome.result:
        r=outcome.result
        print(f'字幕就绪  {plain(r.path.name)}  ·  {r.cues} 条  ·  {r.provider}')

class Downloads:
    """Keep remote I/O off the playback loop. Discard results on a title change."""
    def __init__(self):
        self.current=None
        self.task=None
        self.tried=False
        self.choices=[]
        self.since=0
        self.online=True
        self.history={}
    def cancel(self):
        if self.task:self.task.cancel()
        self.task=None
        self.choices=[]
        self.tried=True
    def transition(self,ident):
        if ident==self.current:return
        self.cancel()
        self.current=ident
        self.since=time.monotonic()
        self.tried=False
    def start(self,target,duration,manual):
        if self.task:
            print('正在查找字幕。输入 a 可取消本次加载。')
            return
        self.tried=True
        self.choices=[]
        self.history[self.current]=time.monotonic()
        self.manual=manual
        print("正在查找中文字幕",plain(target.name),flush=True)
        self.task=asyncio.create_task(asyncio.to_thread(perform,target,duration))
    def auto(self,s,imdb,matched,asset,bindings):
        if matched or self.task or self.tried or not self.online or not s:return
        if time.monotonic()-self.since<2.4:return
        if asset and asset in bindings:return
        if time.monotonic()-self.history.get(self.current,-3600)<300:return
        q=automatic(s,imdb)
        if q:self.start(q,s.duration,False)
        elif s.state in ('Playing','Paused') and s.duration and s.duration>=150:
            if s.position is None:return
            self.tried=True
            print('未取得可用于搜索的片名，请输入 d 片名 年份，或用 m 加字幕编号关联本片。')
    def command(self,cmd,s):
        if cmd.lower()=='offline':
            self.online=False;self.cancel();print('已停止本次会话的联网查找。');return
        if cmd.lower()=='online':
            self.online=True;self.tried=False;print('已恢复自动联网查找。');return
        if not self.online:print('输入 online 可恢复联网查找。');return
        if not s or s.position is None or s.state not in ('Playing','Paused') or not s.duration:
            print('请进入正片，或运行 ./banmu download 提前准备字幕。');return
        if cmd.lower().startswith('x '):
            idx=cmd[2:].strip()
            if not re.fullmatch('[0-9]{1,2}',idx) or not 1<=int(idx)<=len(self.choices):
                print('请填写上次列出的候选序号，例如 x 1');return
            self.start(self.choices[int(idx)-1],s.duration,True)
        else:
            try:q=query(cmd[2:].strip()) if cmd[2:].strip() else automatic(s)
            except LookupFailure as e:print(e);return
            if not q:print('示例  d 电影名 2024');return
            self.start(q,s.duration,True)
    def ready(self,s,ident):
        if not self.task or not self.task.done() or self.current!=ident:return None
        if s is None or s.state not in ('Playing','Paused') or s.position is None:return None
        out=self.task.result()
        self.task=None
        display(out)
        self.choices=out.choices or []
        if self.choices:print("输入 x 加候选序号，例如 x 1。")
        if out.result and catalog.subtitle(out.result.path):return out.result.path
        return None

def standalone():
    print('伴幕 · 下载中文字幕')
    print(ABOUT)
    print('可输入电影名和年份、IMDb 编号，或剧名 S01E02。支持中英文片名。')
    print('示例  电影名 2024    Film Title 2024    Series Title S01E01')
    print('保存到',LIB)
    while True:
        raw=input('片名（直接回车退出）  ').strip()
        if not raw or raw.casefold()=='q':break
        try:
            q=query(raw)
            print('正在查询，请稍候…',flush=True)
            out=perform(q)
            display(out)
            if out.choices:
                idx=input('请输入对应序号（回车跳过）  ').strip()
                if re.fullmatch(r'\d{1,2}',idx) and 1<=int(idx)<=len(out.choices):
                    display(perform(out.choices[int(idx)-1]))
        except LookupFailure as e:print(e)
if __name__=='__main__':
    try:standalone()
    except (KeyboardInterrupt,EOFError):pass
