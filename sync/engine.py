"""One synchronous observation at a time. No device discovery or credentials here."""
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Callable


@dataclass(frozen=True)
class Sample:
    app: str
    title: str
    state: str
    position: int | None
    duration: int | None = None
    season: int | None = None
    episode: int | None = None
    series: str = ""


class Engine:
    """The caller serializes tick, adjust and close. Times on the TV are ms."""
    DRIFT_MS = 1500  # Apple TV position is only accurate to a second.
    STALE_SECONDS = 3.0
    MAX_SIZE = 4 * 1024 * 1024

    def __init__(self, remote: Callable[[str | bytes], dict]):
        self.remote = remote
        self._file = None
        self._identity = None
        self._end = 0
        self._label = None
        self._started = False
        self._last_position = None
        self._changed_at = 0.0
        self._resync = True
        self._at_end = False
        self.offset_ms = 0
        self.delay_ms = 0

    def set_delay(self, ms: int) -> None:
        if ms != self.delay_ms:
            self.delay_ms = ms
            self._resync, self._at_end = True, False

    def adjust(self, delta_ms: int) -> int:
        """Positive values advance the subtitle clock, effective on the next tick."""
        self.offset_ms += int(delta_ms)
        self._resync = True
        self._at_end = False
        return self.offset_ms

    def _ours(self, status: dict) -> bool:
        # The APK does not expose a track ID. A changed length or label means
        # someone replaced the track, so we must not pause their new playback.
        return (self._file is not None and status.get("loaded")
                and status.get("end") == self._end
                and status.get("label") == self._label)

    def _pause(self, status: dict) -> dict:
        if self._started and self._ours(status) and status["playing"]:
            status = self.remote("pause")
        self._started = False
        return status

    def close(self) -> None:
        self._last_position = None
        self._resync = True
        self._at_end = False
        if self._started:
            self._pause(self.remote("status"))

    def _upload(self, path: Path) -> dict:
        with path.open("rb") as stream:
            data = stream.read(self.MAX_SIZE + 1)
        if not data or len(data) > self.MAX_SIZE:
            raise ValueError("字幕为空或超过 4 MiB")
        status = self.remote(data)
        if not status.get("loaded") or status.get("end", 0) <= 0:
            raise ValueError("电视没有载入有效字幕")
        self._file, self._end, self._label = path, status["end"], status.get("label")
        self._resync, self._at_end = True, False
        return status

    def tick(self, sample: Sample | None, track: Path | None) -> str:
        if sample is None or sample.state not in ("Playing", "Paused"):
            self.close()
            return "等待稳定的播放状态"
        if track is None:
            self.close()
            return "没有匹配的本地字幕"
        pos = sample.position
        if pos is None or pos < 0:
            self.close()
            return "等待影片进度"

        identity = (sample.app, sample.title, sample.series, sample.season, sample.episode, track)
        changed = identity != self._identity
        if changed:
            if self._identity is not None:
                self.offset_ms = 0
            self._identity = identity
            self._last_position = None
            self._resync, self._at_end = True, False

        now = monotonic()
        if self._last_position is not None and pos < self._last_position:
            self._resync, self._at_end = True, False
        if sample.state == "Paused" or self._last_position != pos:
            self._last_position, self._changed_at = pos, now
        elif now - self._changed_at >= self.STALE_SECONDS:
            # Keep the old timestamp until position actually changes.
            if self._started:
                self._pause(self.remote("status"))
            self._resync = True
            return "进度未更新，等待恢复"

        status = self.remote("status")
        if not self._ours(status):
            self._started = False
            self._file = None
            if status["playing"]:
                return "电视上已有其他字幕在播放"
        if self._file != track:
            self._pause(status)
            status = self._upload(track)
        elif changed:
            status = self._pause(status)

        target = pos * 1000 + self.offset_ms - self.delay_ms
        finished = (target >= self._end or self._at_end or
                    (sample.duration is not None and sample.duration > 0 and pos >= sample.duration))
        if finished:
            self._at_end = True
            status = self._pause(status)
            if status["pos"] != self._end:
                self.remote(f"seek:{self._end}")
            return "字幕已结束"

        if sample.state == "Paused" or target < 0:
            status = self._pause(status)
            target = max(0, target)
            if status["pos"] != target:
                self.remote(f"seek:{target}")
            self._resync = True
            if sample.state == "Paused":
                self._last_position = None
            return "字幕已暂停" if sample.state == "Paused" else "等待字幕起点"

        # A natural end may precede the next rounded media observation.
        # Clock.play() at end wraps to zero, so never call it there.
        if (self._started and not status["playing"] and status["pos"] >= self._end
                and not self._resync and self._end - target <= self.DRIFT_MS):
            self._started = False
            self._at_end = True
            return "字幕已结束"
        if (self._resync or not status["playing"] or
                abs(status["pos"] - target) > self.DRIFT_MS):
            if status["pos"] != target:
                status = self.remote(f"seek:{target}")
        if not status["playing"]:
            self._started = True
            self.remote("play")
        self._resync = False
        return "字幕跟随播放中"
