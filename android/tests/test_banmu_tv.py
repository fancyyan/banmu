"""Use a temporary private store and fake pyatv devices. No LAN or Keychain."""
import asyncio
import base64
import json
from pathlib import Path
import queue
import sys
import tempfile
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "android/python"), str(ROOT / "sync")]
import banmu_tv as player


def setUpModule():
    global temporary
    temporary = tempfile.TemporaryDirectory()
    player._load(temporary.name)


def tearDownModule():
    player.stop()
    temporary.cleanup()


def device(address="10.1.2.7", identity="test-player", model="AppleTV4K"):
    return SimpleNamespace(
        address=address, name="Demo",
        device_info=SimpleNamespace(model=SimpleNamespace(name=model)),
        get_service=lambda protocol: SimpleNamespace(identifier=identity),
        set_credentials=Mock(return_value=True))


def record(**changes):
    return dict(address="10.1.2.7", identifier="test-player", credentials="fixture") | changes


class Bridge:
    def __init__(self):
        self.saved = {}
        self.events = []
        self.inbox = queue.Queue()
        self.calls = []
        self.playing = False
        self.pos = 0
        self.loaded = False

    def home(self):
        return temporary.name

    def save(self, slot, value):
        self.saved[slot] = value
        return True

    def load(self, slot):
        return self.saved.get(slot, "")

    def event(self, event, text):
        self.events.append((event, text))
        self.inbox.put(event)
        if event == "disconnected":
            self.playing = False

    def request(self, command, data):
        self.calls.append((command, data))
        if data is not None:
            self.loaded = True
            self.playing = False
        elif command == "play":
            self.playing = True
        elif command == "pause":
            self.playing = False
        elif command.startswith("seek:"):
            self.pos = int(command[5:])
        return json.dumps(dict(ok=True, auto=True, loaded=self.loaded, playing=self.playing,
                               end=180000, pos=self.pos, label="fixture", commands=[]))


class SessionTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bridge = Bridge()
        self.session = player._Session(self.bridge)
        self.device = device()
        self.scan = self.enterContext(patch.object(player.pyatv, "scan", return_value=[self.device]))
        self.pairing = SimpleNamespace(begin=AsyncMock(), finish=AsyncMock(), pin=Mock(),
                                       service=SimpleNamespace(credentials="fixture"),
                                       has_paired=True, close=AsyncMock())
        self.pair = self.enterContext(patch.object(player.pyatv, "pair", return_value=self.pairing))
        self.tv = SimpleNamespace(close=Mock(return_value=[]))
        self.connect = self.enterContext(patch.object(player.pyatv, "connect", return_value=self.tv))
        self.running = asyncio.Event()

        async def fake_run(tv, listener, remote, stop):
            self.running.set()
            await stop.wait()

        self.enterContext(patch.object(player.headless, "run", side_effect=fake_run))

    async def asyncTearDown(self):
        jobs = [j for j in (self.session.operation, self.session.link, self.session.key_job) if j]
        self.session.close()
        await asyncio.gather(*jobs, return_exceptions=True)

    async def wait_pin(self):
        self.session.dispatch("pair", self.device.address)
        async with asyncio.timeout(1):
            while not self.session.pending:
                await asyncio.sleep(0)
        self.assertEqual(self.bridge.events[-1][0], "pin")
        return self.session.operation

    async def test_concurrent_download_never_replaces_existing_subtitle(self):
        from finder import save_new
        path = player.settings.LIB / "Race.srt"
        self.addCleanup(path.unlink, missing_ok=True)
        inputs = [f"1\n00:00:01,000 --> 00:00:05,000\n字幕{i}\n".encode() for i in range(6)]
        await asyncio.gather(*(asyncio.to_thread(save_new, path, item) for item in inputs))
        result = path.read_bytes()
        self.assertIn(result, inputs)
        save_new(path, b"different")
        self.assertEqual(path.read_bytes(), result)
        self.assertFalse(list(path.parent.glob(".banmu-*")))
        with self.assertRaises(PermissionError):
            player._publish_new(path, path.parent.parent / "outside.srt")

    async def test_scan_recognizes_hd_and_4k_model_aliases(self):
        future = device(model="Unknown")
        future.get_service = lambda _: SimpleNamespace(identifier="new",
                                                       properties={"model": "AppleTV21,1"})
        valid = [device(model="Gen4"), device(model="Gen4K"), device(model="AppleTV4KGen3"), future]
        self.scan.return_value = valid + [device(model="HomePod"), device(model="Unknown"),
                                          device(model="Gen4", identity=None)]
        self.assertEqual(await player._scan(), valid)

    async def test_discovery_filters_and_redacts(self):
        self.scan.return_value = [device("203.0.113.1"), device(model="HomePod"),
                                  device(identity=None), self.device]
        await self.session.discover()
        self.assertEqual(json.loads(self.bridge.events[-1][1]),
                         [{"name": "Demo", "address": self.device.address}])
        self.scan.return_value = [device(identity="replacement")]
        await self.session.pair(self.device.address)
        self.pair.assert_not_called()
        self.assertEqual(self.bridge.events[-1][0], "error")

    async def test_invalid_ip_does_not_call_scan(self):
        for address in ("", "127.0.0.1", "https://example.org", "203.0.113.3"):
            await self.session.pair(address)
        self.scan.assert_not_called()

    async def test_pin_then_follow_without_secret_events(self):
        operation = await self.wait_pin()
        self.session.pin("x")
        self.assertFalse(self.session.pending.done())
        self.session.pin("0123")
        await operation
        await asyncio.wait_for(self.running.wait(), 1)
        self.pairing.pin.assert_called_once_with("0123")
        self.pairing.close.assert_awaited_once()
        self.assertEqual(json.loads(self.bridge.saved["pair"]), record())
        self.device.set_credentials.assert_called_once_with(player.Protocol.AirPlay, "fixture")
        self.assertNotIn("0123", str(self.bridge.events))
        self.assertNotIn("fixture", str(self.bridge.events))
        self.assertIn("connected", [e for e, _ in self.bridge.events])

    async def test_cancel_closes_pair_without_saving(self):
        operation = await self.wait_pin()
        self.session.dispatch("cancel", "")
        await asyncio.gather(operation, return_exceptions=True)
        self.pairing.close.assert_awaited_once()
        self.assertFalse(self.bridge.saved)
        self.connect.assert_not_called()

    async def test_pin_timeout_and_error_erase_prompt(self):
        with patch.object(player, "_PIN_TIMEOUT", 0.01):
            task = await self.wait_pin()
            await task
        self.assertIsNone(self.session.pending)
        self.assertEqual(self.bridge.events[-1][0], "error")
        self.assertFalse(self.bridge.saved)
        task = await self.wait_pin()
        self.pairing.finish.side_effect = ValueError("secret")
        self.session.pin("4567")
        await task
        self.assertNotIn("secret", str(self.bridge.events))
        self.assertFalse(self.bridge.saved)

    async def test_reconnect_exact_identifier_after_dhcp_and_forget(self):
        other = device(identity="wrong-id")
        moved = device("10.1.2.8")
        self.scan.side_effect = [[other], [other, moved]]
        self.bridge.saved["pair"] = json.dumps(record())
        self.session.initialize()
        await asyncio.wait_for(self.running.wait(), 1)
        other.set_credentials.assert_not_called()
        self.assertEqual(json.loads(self.bridge.saved["pair"])["address"], moved.address)
        self.pair.assert_not_called()
        link = self.session.link
        self.session.forget()
        await asyncio.gather(link, return_exceptions=True)
        self.assertEqual(self.bridge.saved["pair"], "")
        self.tv.close.assert_called_once()
        self.assertRaises(ConnectionError, self.tv.listener, "play")

    async def test_wrong_identifier_never_connects(self):
        self.scan.return_value = [device(identity="wrong-id")]
        with self.assertRaises(ConnectionError):
            await player._resolve(record())
        self.connect.assert_not_called()

    async def test_local_srt_pause_seek_panel_and_disconnect(self):
        # Use the production headless session and engine against a synthetic player.
        cue = "1\n00:00:00,500 --> 00:00:10,000\n测试\n".encode()
        path = player.settings.LIB / "Demo.zh-CN.srt"
        path.write_bytes(cue)
        self.addCleanup(path.unlink, missing_ok=True)
        remote = player._Local(self.session)
        runner = player.headless.Session(remote)
        row = dict(app="Max", title="Demo", position=5, duration=180,
                   state="Playing", asset="test")
        await runner.step(row)
        self.assertEqual((self.bridge.playing, self.bridge.pos), (True, 5000))
        self.assertIn(("srt", cue), self.bridge.calls)
        await runner.step(row | dict(state="Paused", position=44))
        self.assertEqual((self.bridge.playing, self.bridge.pos), (False, 44000))
        await runner.step(row | dict(position=29))
        self.assertEqual((self.bridge.playing, self.bridge.pos), (True, 29000))
        first = next(cmd for cmd, _ in self.bridge.calls if cmd.startswith("panel:"))
        self.assertEqual(json.loads(base64.b64decode(first[6:]))["film"], path.name)
        remote.connection_lost(OSError("private"))
        self.assertFalse(self.bridge.playing)
        self.assertRaises(ConnectionError, remote, "play")
        self.assertNotIn("private", str(self.bridge.events))
        await runner.close()

    async def test_key_validation_before_storage_and_remove(self):
        self.bridge.saved["key"] = "old"
        with patch.object(player.os_provider, "verify",
                          side_effect=[player.os_provider.ProviderError("secret"), None]):
            for value, expected in (("bad", "old"), ("new", "new"), ("", "")):
                self.session.dispatch("set_key", value)
                await self.session.key_job
                self.assertEqual(self.bridge.saved["key"], expected)
        self.assertNotIn("secret", str(self.bridge.events))


class Lifecycle(TestCase):
    def test_replacement_ignores_stale_events(self):
        self.addCleanup(player.stop)
        first = Bridge()
        player.start(first)
        self.assertEqual(first.inbox.get(timeout=2), "state")
        old = player._owner
        second = Bridge()
        player.start(second)
        self.assertEqual(second.inbox.get(timeout=2), "state")
        old.event("state", "stale")
        self.assertTrue(first.inbox.empty() and second.inbox.empty())
        player.stop()
        self.assertFalse(old.live)
        self.assertRaises(ConnectionError, player._Local(old), "play")
