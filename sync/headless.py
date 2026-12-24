"""One authenticated, read-only Apple TV session. No terminal or event log."""
import asyncio
import io
import re
from contextlib import redirect_stdout, suppress
from time import monotonic
from urllib.parse import unquote_plus

import apple
import autotime
import calibration
import catalog
import download
import movie_refs
import listen
from engine import Engine, Sample

GRACE = 8.0
HEARTBEAT = 10.0
INTERVAL = 0.6


class Session:
    def __init__(self, remote):
        self.remote = remote
        self.engine = Engine(remote)
        self.timing = autotime.AutoTiming()
        self.movie = movie_refs.Review()
        self.speech = listen.Listen()
        self.sources = {}
        self.jobs = download.Downloads()
        self.files = catalog.local_files()
        self.bindings = catalog.load()
        # Successful automatic matches are kept only in this process.
        # The network retry window must never delay a local replay.
        self.recent = {}
        self.version = self.timing_key = self.correction = None
        self.stored = False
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
        self.movie.close()
        self.speech.cancel()
        self.speech = listen.Listen()
        self.movie = movie_refs.Review()
        self.timing = autotime.AutoTiming()
        self.version = self.timing_key = self.correction = None
        self.stored = False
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
            if ready and outcome.result:
                self.sources[ready] = outcome.result.provider
                if len(self.sources) > 64:
                    self.sources.pop(next(iter(self.sources)))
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

    async def track_timing(self, path, commands):
        if not path:
            self.speech.cancel()
            if commands:
                self.tell("请先选定字幕再校时")
            return
        try:
            st = path.stat()
            version = (path, st.st_ino, st.st_size, st.st_mtime_ns)
        except OSError:
            version = (path, None)
        if self.version != version:
            self.speech.cancel()
            if self.version is not None:
                await asyncio.to_thread(self.engine.close)
                self.engine = Engine(self.remote)
                self.timing.close()
                self.movie.close()
                self.movie = movie_refs.Review()
                self.timing = autotime.AutoTiming()
            self.version = version
            self.timing_key = await asyncio.to_thread(calibration.identity, self.sample, path)
            self.correction = await asyncio.to_thread(calibration.load, self.timing_key)
            self.stored = self.correction is not None
        key = self.timing_key
        if commands:
            self.speech.cancel()
            self.speech.phase = "idle"
        if "resetTiming" in commands:
            if key and not await asyncio.to_thread(calibration.remove, key):
                self.tell("未能清除本片校时，请检查存储空间")
                return
            self.correction = None
            self.stored = False
            self.timing.close()
            self.movie.close()
            self.movie = movie_refs.Review()
            self.timing = autotime.AutoTiming()
            self.engine.adjust(-self.engine.offset_ms)
            self.engine.set_delay(0)
            self.tell("已恢复本片自动校时")
            commands = commands[1 + max(i for i, cmd in enumerate(commands) if cmd == "resetTiming"):]
        if self.correction is None and self.sample.series:
            self.timing.update(path, bool(self.asset and self.asset in self.bindings), self.engine)
            # Only two corroborated skip destinations justify reuse on a later viewing.
            if key and not self.stored and self.timing.phase == "paired" and self.timing.delay_ms:
                auto = -self.timing.delay_ms
                if await asyncio.to_thread(calibration.save, key, auto):
                    self.stored = True
        if self.correction is None and key and not self.sample.series and not commands and not self.muted:
            if self.asset and self.asset in self.bindings:
                self.movie.close()
            elif self.jobs.online and self.sample.season is None and self.sample.episode is None:
                review = self.movie.poll(path, self.sample.duration)
                if review and await asyncio.to_thread(calibration.identity, self.sample, path) == key:
                    self.correction = review.offset_ms
                    self.stored = await asyncio.to_thread(calibration.save, key, self.correction)
                    self.tell(f"已比对 {review.matched} 句英文对白 · 校时 {self.correction/1000:+.2f} 秒")
        total = self.engine.offset_ms - self.engine.delay_ms if self.correction is None else self.correction
        changed = False
        for cmd in commands:
            step = re.fullmatch(r"offset:(-?(?:500|1000|5000))", cmd)
            match = re.fullmatch(r"align:([a-f0-9]{16}):([0-9]{1,9}):([0-9]{1,9})", cmd)
            if step:
                target = total + int(step[1])
            elif match:
                if (not key or match[1] != key[:16] or self.sample.state != "Paused"
                        or self.sample.position * 1000 != int(match[2]) or self.engine._file != path):
                    self.tell("影片或进度已变化，请暂停后重选对白")
                    continue
                target = int(match[3]) - int(match[2])
            else:
                continue
            if abs(target) > calibration.MAX_OFFSET_MS:
                self.tell("偏差超过 5 分钟，请核对字幕版本")
                continue
            total, changed = target, True
        if changed:
            self.correction = total
            self.stored = bool(key and await asyncio.to_thread(calibration.save, key, total))
            self.tell(f"字幕微调 {total / 1000:+.2f} 秒 · " +
                      ("已记住此版本" if self.stored else "仅本次有效"))
        if self.correction is not None:
            # A manual correction includes any prior intro delay. Never add it twice.
            self.timing.close()
            self.movie.close()
            self.timing.disabled = True
            self.engine.set_delay(0)
            if self.engine.offset_ms != self.correction:
                self.engine.adjust(self.correction - self.engine.offset_ms)

    async def phone(self, path, live, requests, manual):
        speech = self.speech
        if (not getattr(self.remote, "local_timing", False) or not live or self.muted
                or not self.jobs.online or self.engine._file != path or manual):
            speech.cancel()
            return
        speech.observe(self.sample, path, self.timing_key, self.last_seen)
        if requests:
            if (len(requests) != 1 or self.movie.phase == "checking" or
                    not speech.start(requests[0], path, self.sample.duration)):
                self.tell("进度已变或听写太短，请在连续对白时重试")
            return
        if not speech.job or not speech.job.done():
            return
        result = speech.poll()
        if not result or not self.timing_key or await asyncio.to_thread(
                calibration.identity, self.sample, path) != self.timing_key:
            speech.phase = "failed"
            reason = "当前字幕版本已变化" if result else speech.checks.failure()
            self.tell(reason + "。已保留原时间", 12)
            return
        self.correction = result.offset_ms
        self.stored = await asyncio.to_thread(calibration.save, self.timing_key, self.correction)
        self.movie.close()
        self.timing.close()
        self.timing.disabled = True
        self.engine.set_delay(0)
        self.engine.adjust(self.correction - self.engine.offset_ms)
        label = "延后" if self.correction < 0 else "提前"
        change = f"{label} {abs(self.correction)/1000:.1f} 秒" if self.correction else "无需偏移"
        self.tell(f"已对上 {result.matched} 个英文词 · {change} · " +
                  ("已记住" if self.stored else "仅本次有效"), 12)

    async def step(self, observation):
        previous = self.current
        live = await self.observe(observation)
        inbox = await asyncio.to_thread(self.remote, "inbox")
        # A reconnect can beat the TV's watchdog. Only take ownership in
        # exclusive auto mode, never pause the user's separate manual track.
        if self.first and inbox.get("auto") and inbox.get("playing"):
            await asyncio.to_thread(self.remote, "pause")
        home = inbox.get("home", False)
        timing_commands = []
        speech_requests = []
        for cmd in inbox.get("commands", []):
            # Until the first panel is published the queue and its row
            # numbers can belong to an earlier controller or another movie.
            if (self.first or (previous and previous != self.current)) and cmd.startswith(
                    ("bind:", "choose:", "search:", "offset:", "align:", "resetTiming")):
                self.tell("连接已恢复，请重新选择" if self.first else "影片已切换，请重新选择")
                continue
            if cmd.startswith("speech:"):
                speech_requests.append(cmd)
            elif cmd == "resetTiming" or cmd.startswith(("offset:", "align:")):
                if live:
                    timing_commands.append(cmd)
                else:
                    self.tell("请等本片进度恢复后再校时")
            else:
                self.command(cmd, live)
        self.first = False
        path = self.resolve(live)
        if live:
            await self.track_timing(path, timing_commands)
        await self.phone(path, live and not home, speech_requests, bool(timing_commands))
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
        elif self.speech.phase == "checking":
            state = "正在用手机听写核对英文对白"
        elif self.notice and monotonic() < self.until:
            state = self.notice
        elif path and live and not self.muted:
            if self.correction is not None:
                state += f" · {'已记住' if self.stored else '本次'} {self.correction / 1000:+.2f} 秒"
            elif self.movie.phase == "checking":
                state += " · 正在核对影片版本"
            elif self.timing.delay_ms:
                state += " · 已按本集片头校时"
        film = path.name if path else ""
        panel = dict(sync=state,
                     film=film, files=[p.name for p in self.files],
                     choices=[download.plain(item.description) for item in self.jobs.choices])
        direct = getattr(self.remote, "local_timing", False)
        if direct and live:
            # The SRT clock includes offsets and can still hold the previous
            # film while a new one is being resolved. Send the actual sample.
            panel.update(mediaPosMs=self.sample.position * 1000,
                         mediaDurationMs=self.sample.duration * 1000,
                         paused=self.sample.state == "Paused",
                         trackActive=bool(path and self.engine._file == path))
        if direct and live and path:
            panel.update(speechState=self.speech.phase, listenId=self.speech.token,
                         provider=self.sources.get(path, "本地字幕库"),
                         canListen=bool(self.speech.token and self.movie.phase != "checking"),
                         timingSaved=self.stored, movieReview=self.movie.phase, offsetMs=self.engine.offset_ms - self.engine.delay_ms,
                         timingId=(self.timing_key or "")[:16] if self.engine._file == path else "")
            if panel["paused"]:
                panel["positionMs"] = panel["mediaPosMs"]
        if panel != self.panel or monotonic() - self.last_sent >= HEARTBEAT:
            await asyncio.to_thread(self.remote.panel, panel)
            self.panel, self.last_sent = panel, monotonic()

    async def close(self):
        self.timing.close()
        self.movie.close()
        self.speech.cancel()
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
