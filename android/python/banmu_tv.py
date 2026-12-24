"""Chaquopy adapter for Banmu's existing subtitle and playback engines.

Android owns storage and UI. All pyatv objects belong to one asyncio loop.
No media, pairing secrets or exception contents are sent to the event channel.
"""
import asyncio
import base64
from contextlib import suppress
from contextvars import ContextVar
import json
import logging
import os
from pathlib import Path
import re
import threading

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
logging.disable(logging.CRITICAL)

_loop = None
_owner = None
_context = ContextVar("banmu_session", default=None)
_PIN_TIMEOUT = 180


_library_lock = threading.Lock()


def _publish_new(temp, target):
    # Android SELinux denies hard links. This app is the sole writer to the
    # private library. Serialize every publisher, including late downloads.
    if target.parent != settings.LIB or Path(temp).parent != settings.LIB:
        raise PermissionError("Not the private library")
    with _library_lock:
        if os.path.lexists(target):
            raise FileExistsError
        os.rename(temp, target)


def _load(home):
    # Android passes an app-private files directory before the first import.
    global apple, headless, os_provider, pyatv, settings, Protocol, MemoryStorage
    os.environ["BANMU_HOME"] = home
    import settings
    if settings.STATE != Path(home) or not settings.ISOLATED:
        raise RuntimeError("Unexpected state directory")
    settings.prepare()
    import pyatv
    from pyatv.const import Protocol
    from pyatv.storage.memory_storage import MemoryStorage
    import apple
    import headless
    import finder
    import os_provider
    finder._publish_new = _publish_new
    os_provider.get_key = _read_key


def _read_key():
    # asyncio.to_thread propagates context. A cancelled search cannot start
    # using credentials from a replacement controller.
    owner = _context.get()
    if owner and owner.live:
        with suppress(Exception):
            return str(owner.bridge.load("key") or "")
    return ""


def _identifier(config):
    service = config.get_service(Protocol.AirPlay)
    return service.identifier if service else None


def _apple_tv(device):
    # pyatv calls Apple TV HD and the original 4K "Gen4" and "Gen4K".
    # New models may advertise a hardware ID before the enum is updated.
    service = device.get_service(Protocol.AirPlay)
    if not service or not service.identifier:
        return False
    model = device.device_info.model.name
    if model in {"Gen4", "Gen4K"} or model.startswith("AppleTV4K"):
        return True
    raw = (getattr(service, "properties", None) or {}).get("model", "")
    match = re.fullmatch(r"AppleTV([0-9]{1,3}),[0-9]{1,3}", str(raw))
    return bool(match and int(match[1]) >= 5)


async def _scan(host=None):
    hosts = [settings.lan(host)] if host else None
    devices = await asyncio.wait_for(pyatv.scan(
        asyncio.get_running_loop(), protocol=Protocol.AirPlay, hosts=hosts,
        timeout=4, storage=MemoryStorage()), timeout=10)
    found = []
    for device in devices:
        try:
            address = settings.lan(str(device.address))
            if host and address != host:
                continue
            if _apple_tv(device):
                found.append(device)
        except (AttributeError, settings.SetupError, ValueError):
            continue
    return found


async def _resolve(record):
    # The last IP is only a hint. Do not send credentials to its new occupant.
    for host in (record["address"], None):
        try:
            devices = await _scan(host)
        except (OSError, asyncio.TimeoutError):
            continue
        matches = [d for d in devices if _identifier(d) == record["identifier"]]
        if len(matches) == 1:
            return matches[0]
    raise ConnectionError("Apple TV unavailable")


class _Local:
    """Match the small synchronous remote API used by engine and headless."""
    local_timing = True

    def __init__(self, owner):
        self.owner = owner
        self.lost = False

    def connection_lost(self, exc):
        self.connection_closed()

    def connection_closed(self):
        if not self.lost:
            self.lost = True
            self.owner.event("disconnected", "Apple TV 已断开，正在重连")

    def __call__(self, command):
        if self.lost or not self.owner.live:
            raise ConnectionError
        data = None
        if isinstance(command, bytes):
            data, command = command, "srt"
        response = self.owner.bridge.request(command, data)
        result = json.loads(str(response))
        if not result.get("ok"):
            raise ConnectionError
        return result

    def panel(self, data):
        info = dict(data)
        info["files"] = info.get("files", [])[:100]
        while True:
            raw = json.dumps(info, ensure_ascii=False, separators=(",", ":")).encode()
            if len(raw) < 24000 or not info["files"]:
                break
            info["files"].pop()
        return self("panel:" + base64.b64encode(raw).decode("ascii"))


class _Session:
    def __init__(self, bridge):
        self.bridge = bridge
        self.live = True
        self.devices = {}
        self.operation = self.link = self.key_job = self.pending = None
        self.connection = None
        self.stop_event = asyncio.Event()

    def event(self, kind, message):
        if self.live:
            self.bridge.event(kind, message)

    def save(self, slot, value):
        if not self.live or not self.bridge.save(slot, value):
            raise OSError("Cannot update Android storage")

    def initialize(self):
        if not self.live:
            return
        try:
            _load(str(self.bridge.home()))
        except Exception as exc:
            self.event("error", "组件加载失败 · " + type(exc).__name__)
            self.live = False
            return
        if not self.live:
            return
        try:
            raw = str(self.bridge.load("pair") or "")
            if raw:
                record = json.loads(raw)
                settings.lan(record["address"])
                if any(not isinstance(record[k], str) or not record[k]
                       for k in ("identifier", "credentials")):
                    raise ValueError
                self.follow(record)
            else:
                self.event("state", "请查找 Apple TV 或输入它的局域网 IP")
        except Exception:
            self.event("error", "无法读取配对记录，请解除后重新配对")

    def follow(self, record):
        self.link = asyncio.create_task(self.supervise(record))

    async def supervise(self, record):
        _context.set(self)
        delay = 3
        while self.live:
            tv = remote = None
            try:
                self.event("state", "正在连接已配对的 Apple TV")
                device = await _resolve(record)
                if not device.set_credentials(Protocol.AirPlay, record["credentials"]):
                    raise ConnectionError
                tv = await asyncio.wait_for(pyatv.connect(
                    device, asyncio.get_running_loop(), storage=MemoryStorage()), 20)
                if not self.live or self.link is not asyncio.current_task():
                    return
                address = str(device.address)
                if address != record["address"]:
                    record = dict(record, address=address)
                    with suppress(OSError):
                        self.save("pair", json.dumps(record))
                self.connection = remote = _Local(self)
                tv.listener = remote
                self.event("connected", "Apple TV 已连接，等待 HBO Max 正片")
                delay = 3
                await headless.run(tv, remote, remote, self.stop_event)
            except Exception:
                pass
            finally:
                if remote:
                    remote.lost = True
                if self.link is asyncio.current_task():
                    self.connection = None
                    self.event("disconnected", "等待 Apple TV，检查同网与唤醒状态，稍后自动重试")
                if tv:
                    with suppress(Exception):
                        await apple.close(tv)
            if not self.live or self.stop_event.is_set() or self.link is not asyncio.current_task():
                return
            await asyncio.sleep(delay)
            delay = min(35, delay * 2)

    async def discover(self):
        self.event("state", "正在查找同一网络的 Apple TV")
        self.devices.clear()
        try:
            rows = []
            for device in await _scan():
                address = str(device.address)
                self.devices[address] = _identifier(device)
                name = "".join(c for c in (device.name or "") if c.isprintable())[:80]
                rows.append(dict(name=name or "Apple TV", address=address))
            self.event("devices", json.dumps(rows, ensure_ascii=False))
        except Exception:
            self.event("error", "未能查找 Apple TV，请检查网络或手动输入 IP")

    async def pair(self, address):
        handler = None
        try:
            address = settings.lan(address.strip())
            self.event("state", "正在确认 Apple TV，请保持设备唤醒")
            options = await _scan(address)
            if len(options) != 1:
                self.event("error", "这个地址未发现唯一的 Apple TV，请确认 IP 与隔空播放设置")
                return
            device = options[0]
            identity = _identifier(device)
            if address in self.devices and identity != self.devices[address]:
                self.event("error", "该地址的设备已变化，请重新查找")
                return
            handler = await asyncio.wait_for(pyatv.pair(
                device, Protocol.AirPlay, asyncio.get_running_loop(),
                storage=MemoryStorage(), name="Banmu TV"), 15)
            await asyncio.wait_for(handler.begin(), 20)
            self.pending = asyncio.get_running_loop().create_future()
            self.event("pin", "切换到 Apple TV 查看四位验证码，再回到伴幕输入")
            digits = await asyncio.wait_for(self.pending, _PIN_TIMEOUT)
            handler.pin(digits)
            self.event("state", "正在验证 Apple TV")
            await asyncio.wait_for(handler.finish(), 20)
            if not handler.has_paired or not handler.service.credentials:
                raise ValueError
            record = dict(address=address, identifier=identity,
                          credentials=handler.service.credentials)
            if self.operation is not asyncio.current_task() or not self.live:
                return
            try:
                self.save("pair", json.dumps(record))
            except Exception:
                self.event("error", "电视无法保存配对记录，请检查存储空间后重试")
                return
            self.event("paired", "配对成功，连接中")
            self.follow(record)
        except settings.SetupError:
            self.event("error", "请输入 Apple TV 的家庭局域网 IPv4 地址")
        except asyncio.TimeoutError:
            self.event("error", "配对超时，请唤醒 Apple TV 后重新配对")
        except Exception:
            self.event("error", "配对失败，请确认验证码、同网和隔空播放设置后重试")
        finally:
            if self.operation is asyncio.current_task():
                self.pending = None
            if handler is not None:
                with suppress(Exception):
                    await asyncio.wait_for(handler.close(), 5)

    def pin(self, digits):
        if self.pending is None or self.pending.done():
            self.event("error", "验证码已过期，请重新配对")
        elif not re.fullmatch("[0-9]{4}", digits):
            self.event("pin", "请输入 Apple TV 显示的四位数字")
        else:
            self.pending.set_result(digits)

    async def set_key(self, key):
        key = key.strip()
        try:
            if key:
                await asyncio.to_thread(os_provider.verify, key)
            if self.key_job is asyncio.current_task():
                self.save("key", key)
                self.event("key", "API Key 验证成功，已保存" if key else "已移除 API Key")
        except os_provider.ProviderError:
            self.event("key", "未通过验证，请检查网络和 API Key，原设置保留")
        except Exception:
            self.event("key", "保存失败，请检查电视存储与系统权限")

    def cancel(self):
        if self.operation:
            self.operation.cancel()
        self.operation = self.pending = None

    def forget(self):
        self.cancel()
        if self.connection:
            self.connection.lost = True
            self.connection = None
        if self.link:
            self.link.cancel()
            self.link = None
        self.devices.clear()
        self.event("disconnected", "连接已停止")
        try:
            self.save("pair", "")
            self.event("state", "已解除 Apple TV 配对")
        except Exception:
            self.event("error", "未能清除配对，请重试")

    def dispatch(self, action, value):
        if not self.live:
            return
        if action in ("discover", "pair"):
            if self.link:
                self.event("error", "请先解除原来的 Apple TV 配对")
                return
            self.cancel()
            job = self.discover() if action == "discover" else self.pair(value)
            self.operation = asyncio.create_task(job)
        elif action == "pin":
            self.pin(value)
        elif action == "cancel":
            self.cancel()
            self.event("state", "已取消，随时可以重新查找")
        elif action == "forget":
            self.forget()
        elif action == "set_key":
            if self.key_job:
                self.key_job.cancel()
            self.key_job = asyncio.create_task(self.set_key(value))

    def close(self):
        self.live = False
        self.stop_event.set()
        self.cancel()
        for job in (self.link, self.key_job):
            if job:
                job.cancel()


def _serve(loop):
    asyncio.set_event_loop(loop)
    loop.set_exception_handler(lambda *_: None)
    loop.run_forever()


# Java serializes the entry points. Never await network I/O on its caller.
def start(bridge):
    global _loop, _owner
    stop()
    if _loop is None:
        _loop = asyncio.new_event_loop()
        threading.Thread(target=_serve, args=(_loop,), name="BanmuTV", daemon=True).start()
    _owner = _Session(bridge)
    _loop.call_soon_threadsafe(_owner.initialize)


def stop():
    global _owner
    if _owner:
        _owner.live = False
        _loop.call_soon_threadsafe(_owner.close)
        _owner = None


def _send(action, value=""):
    if _owner:
        _loop.call_soon_threadsafe(_owner.dispatch, action, str(value))


def discover():
    _send("discover")


def pair(address):
    _send("pair", address)


def pin(digits):
    _send("pin", digits)


def cancel():
    _send("cancel")


def forget():
    _send("forget")


def set_key(key):
    _send("set_key", key)
