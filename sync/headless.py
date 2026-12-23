"""One authenticated, read-only Apple TV session. No terminal or event log."""
import asyncio
import io
import re
from contextlib import redirect_stdout, suppress
from time import monotonic
from urllib.parse import unquote_plus

import apple
import autotime
import catalog
import download
from engine import Engine, Sample

GRACE = 8.0
HEARTBEAT = 10.0
INTERVAL = 0.6


class Session:
    def __init__(self, remote):
        self.remote = remote
        self.engine = Engine(remote)
        self.timing = autotime.AutoTiming()
        self.jobs = download.Downloads()
        self.files = catalog.local_files()
        self.bindings = catalog.load()
        # Successful automatic matches are kept only in this process.
        # The network retry window must never delay a local replay.
        self.recent = {}
        self.current = self.sample = self.selected = self.pending = None
        self.asset = self.imdb = ""
        self.first = True
        self.muted = False
        self.last_seen = self.last_sent = self.until = 0
        self.notice = ""
        self.panel = None

    def tell(self, message, seconds=5):
        self.notice = message
        self.until = monotonic() + seconds

    async def switch(self, identity):
        if identity == self.current:
            return
        # A change of opaque asset can be invisible to Engine's title-based key.
        await asyncio.to_thread(self.engine.close)
        self.engine = Engine(self.remote)
        self.timing.close()
        self.timing = autotime.AutoTiming()
        self.current = identity
        self.jobs.transition(identity)
        if len(self.jobs.history) > 64:
            self.jobs.history.pop(next(iter(self.jobs.history)))
        self.sample = self.selected = self.pending = None
        self.asset = self.imdb = self.notice = ""
        if identity is not None:
            self.files = await asyncio.to_thread(catalog.local_files)

    async def observe(self, observation):
        row = dict(observation or {})
        asset = row.pop("asset", "") or ""
        imdb = row.pop("imdb", "") or ""
        s = Sample(**row) if row else None
        if s and s.state in ("Stopped", "Idle"):
            await self.switch(None)
            return False
        now = monotonic()
        old = self.sample
        # A provider can omit part of the metadata for a few polls. Never use
        # a previous asset's subtitle or bind a file on such a poll.
        lost_id = old and s and old.duration == s.duration and (
            (self.asset and not asset and (not s.title or s.title == old.title))
            or (old.title and not s.title and asset == self.asset))
        live = (s and s.state in ("Playing", "Paused") and s.position is not None
                and s.position >= 0 and s.duration and s.duration > 0)
        if not live or (lost_id and now - self.last_seen <= GRACE):
            different = old and s and ((asset and asset != self.asset)
                or (s.duration and s.duration != old.duration)
                or (s.title and s.title != old.title))
            if now - self.last_seen > GRACE or different:
                await self.switch(None)
            return False
        await self.switch(catalog.identity(s, asset))
        self.sample, self.asset, self.imdb = s, asset, imdb
        self.last_seen = now
        self.timing.observe(s)
        return True

    def select(self, path, remember):
        if path not in self.files or not catalog.subtitle(path):
            self.tell("字幕已变动，请刷新后重选")
            return
        self.selected = path
        self.muted = False
        if remember and self.asset:
            updated = dict(self.bindings)
            updated[self.asset] = path.name
            try:
                catalog.save(updated)
            except OSError:
                self.tell("已选定，本次未保存关联")
            else:
                self.bindings = updated
                self.tell("已记住本片字幕")
        elif remember:
            self.tell("本片没有标识，已临时选择")
        else:
            self.notice = ""

    def command(self, cmd, live):
        if cmd == "mute":
            self.jobs.cancel()
            self.pending = None
            self.muted = True
            self.notice = ""
            return
        if cmd == "resumeAuto":
            self.jobs.cancel()
            self.jobs.tried = False
            self.jobs.history.pop(self.current, None)
            if not self.muted:
                self.selected = None
            self.muted = False
            self.pending = None
            self.notice = ""
            return
        if cmd == "refresh":
            self.files = catalog.local_files()
            if self.selected not in self.files:
                self.selected = None
            self.tell("字幕库已刷新")
            return
        if not self.sample:
            self.tell("请先在 HBO Max 打开正片，可暂停后再选")
            return
        kind, _, arg = cmd.partition(":")
        if kind == "offset" and re.fullmatch(r"[+-]?[0-9]{1,6}", arg):
            total = self.engine.adjust(int(arg))
            self.tell(f"字幕微调 {total / 1000:+.2f} 秒")
            return
        if kind == "search":
            try:
                target = download.query(unquote_plus(arg, errors="strict"))
            except (download.LookupFailure, UnicodeError):
                self.tell("请输入片名和年份，或剧名 S01E02")
                return
        elif kind in ("choose", "bind") and re.fullmatch("[0-9]{1,5}", arg):
            items = self.files if kind == "bind" else self.jobs.choices
            if not 1 <= int(arg) <= len(items):
                self.tell("请从当前列表中重选")
                return
            target = items[int(arg) - 1]
        else:
            return
        self.pending = None
        self.jobs.cancel()
        self.notice = ""
        if kind == "bind":
            if live:
                self.select(target, True)
            else:
                self.pending = target
                self.tell("等待本片进度恢复后关联")
        else:
            # Downloads has a terminal UI. Suppress only synchronous work,
            # never redirect stdout across a coroutine suspension.
            with redirect_stdout(io.StringIO()):
                self.jobs.start(target, self.sample.duration, True)

    def resolve(self, live):
        if not self.sample:
            return None
        if self.pending is not None and live:
            pending, self.pending = self.pending, None
            self.select(pending, True)
        path = self.selected or catalog.resolve(self.sample, self.asset, self.files, self.bindings)
        if not path and self.asset not in self.bindings:
            cached = self.recent.get(self.current)
            if cached in self.files:
                path = cached
        if path and (path.is_symlink() or not path.is_file()):
            path = self.selected = None
        if not live:
            return path
        task = self.jobs.task
        if task and task.done():
            outcome = task.result()
            with redirect_stdout(io.StringIO()):
                ready = self.jobs.ready(self.sample, self.current)
            if outcome.message:
                self.tell(download.plain(outcome.message), 15)
            if ready and (self.jobs.manual or not path):
                self.files = catalog.local_files()
                self.select(ready, self.jobs.manual)
                path = self.selected
                if path == ready and not self.jobs.manual:
                    self.jobs.history.pop(self.current, None)
                    self.recent[self.current] = path
                    if len(self.recent) > 32:
                        self.recent.pop(next(iter(self.recent)))
        if not self.muted and not path and not self.jobs.tried:
            with redirect_stdout(io.StringIO()):
                self.jobs.auto(self.sample, self.imdb, path, self.asset, self.bindings)
        return path

    async def step(self, observation):
        previous = self.current
        live = await self.observe(observation)
        inbox = await asyncio.to_thread(self.remote, "inbox")
        # A reconnect can beat the TV's watchdog. Only take ownership in
        # exclusive auto mode, never pause the user's separate manual track.
        if self.first and inbox.get("auto") and inbox.get("playing"):
            await asyncio.to_thread(self.remote, "pause")
        home = inbox.get("home", False)
        for cmd in inbox.get("commands", []):
            # Until the first panel is published the queue and its row
            # numbers can belong to an earlier controller or another movie.
            if (self.first or (previous and previous != self.current)) and cmd.startswith(
                    ("bind:", "choose:", "search:", "offset:")):
                self.tell("连接已恢复，请重新选择" if self.first else "影片已切换，请重新选择")
                continue
            self.command(cmd, live)
        self.first = False
        path = self.resolve(live)
        if live and self.sample.series:
            self.timing.update(path, bool(self.asset and self.asset in self.bindings), self.engine)
        visible = live and not home and not self.muted
        state = await asyncio.to_thread(self.engine.tick, self.sample if visible else None, path)
        if not live:
            state = "等待本片进度恢复" if self.sample else "等待 HBO Max 正片"
        elif self.muted:
            state = "已关闭字幕，选择恢复自动"
        elif not path:
            if not catalog.label(self.sample):
                state = "未取得片名，请打开伴幕搜索或选择本地字幕"
            else:
                state = "请打开伴幕搜索或选择本地字幕"
        elif home:
            state = "字幕已就绪，切回 HDMI 后自动跟随"
        if self.jobs.task:
            state = "正在查找中文字幕"
        elif self.jobs.choices:
            state = "请按片名和年份选择版本"
        elif self.notice and monotonic() < self.until:
            state = self.notice
        if path and self.timing.delay_ms and self.notice == "" and not self.muted:
            state += " · 已按本集片头校时"
        film = path.name if path else ""
        panel = dict(sync=state,
                     film=film, files=[p.name for p in self.files],
                     choices=[download.plain(item.description) for item in self.jobs.choices])
        if panel != self.panel or monotonic() - self.last_sent >= HEARTBEAT:
            await asyncio.to_thread(self.remote.panel, panel)
            self.panel, self.last_sent = panel, monotonic()

    async def close(self):
        self.timing.close()
        self.jobs.cancel()
        with suppress(Exception):
            await asyncio.to_thread(self.engine.close)


async def run(tv, watch, remote, stop, timing_status=None):
    session = Session(remote)
    try:
        while not stop.is_set():
            observation = await apple.read(tv, watch, with_id=True)
            if stop.is_set():
                break
            await session.step(observation)
            if timing_status:timing_status(session.timing.status())
            try:
                await asyncio.wait_for(stop.wait(), INTERVAL)
            except asyncio.TimeoutError:
                pass
    finally:
        await session.close()
