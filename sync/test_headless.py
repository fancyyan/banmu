"""All tests use simulated playback, files, downloads and transport."""
import asyncio
import io
from contextlib import redirect_stdout
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from urllib.parse import quote

import download
import headless
from test_engine import TV


class Screen(TV):
    def __init__(self):
        super().__init__()
        self.home = False
        self.commands = []
        self.panels = []

    def __call__(self, command):
        if command == "inbox":
            pending, self.commands = self.commands, []
            return dict(home=self.home, commands=pending, auto=True, playing=self.s["playing"])
        return super().__call__(command)

    def panel(self, data):
        self.panels.append(data)


def movie(**kw):
    return dict(app="Max", state="Playing", title="", duration=200, asset="id", position=22) | kw


class Tests(IsolatedAsyncioTestCase):
    def fake(self, name, **options):
        p = patch(name, **options)
        self.addCleanup(p.stop)
        return p.start()

    def setUp(self):
        self.screen = Screen()
        self.files = [Path("English.zh.srt"), Path("Other.srt")]
        self.fake("catalog.local_files", return_value=self.files)
        self.fake("catalog.load", return_value={})
        self.fake("catalog.subtitle", return_value=True)
        self.save = self.fake("catalog.save")
        self.fake("pathlib.Path.is_symlink", return_value=False)
        self.fake("pathlib.Path.is_file", return_value=True)
        self.fake("pathlib.Path.open", side_effect=lambda *_: io.BytesIO(b"sample"))
        self.perform = self.fake("download.perform", return_value=download.Outcome(message="无字幕"))
        self.now = 100.0
        self.fake("headless.monotonic", side_effect=lambda: self.now)
        self.session = headless.Session(self.screen)
        self.addAsyncCleanup(self.session.close)

    async def step(self, data, *cmd):
        self.screen.commands.extend(cmd)
        await self.session.step(data)
        return self.screen.panels[-1]

    async def test_home_and_offset(self):
        self.screen.home = True
        panel = await self.step(movie())
        self.assertIn("搜索", panel["sync"])
        self.assertEqual(panel["files"], [x.name for x in self.files])
        panel = await self.step(movie(), "bind:2", "offset:-500")
        self.assertEqual(panel["film"], "Other.srt")
        self.save.assert_called_once_with({"id":"Other.srt"})
        self.assertEqual(self.screen.actions(), [])
        self.screen.home = False
        await self.step(movie())
        self.assertEqual(self.screen.actions(), [b"sample", "seek:21500", "play"])
        await self.step(movie(), "offset:1000")
        self.assertEqual(self.screen.actions(), ["seek:22500"])
        self.screen.home = True
        await self.step(movie())
        self.assertEqual(self.screen.actions(), ["pause"])
        self.screen.home = False
        await self.step(movie())
        self.assertEqual(self.screen.actions(), ["play"])
        await self.step(movie(), "mute")
        self.assertEqual(self.screen.actions(), ["pause"])
        await self.step(movie(), "resumeAuto")
        self.assertTrue(self.screen.s["playing"])

    async def test_missing_and_switch(self):
        await self.step(None, "bind:2")
        self.save.assert_not_called()
        await self.step(movie(), "bind:1")
        self.save.reset_mock()
        panel = await self.step(None, "bind:2")
        self.assertFalse(self.screen.s["playing"])
        self.assertEqual(panel["film"], self.files[0].name)
        self.save.assert_not_called()
        await self.step(movie(asset="new"))
        self.assertFalse(self.screen.s["playing"])
        self.save.assert_not_called()
        await self.step(movie(asset="new", position=None), "bind:2")
        self.save.assert_not_called()
        await self.step(movie(asset="new"))
        self.save.assert_called_once_with({"id":self.files[0].name, "new":self.files[1].name})
        await self.step(None)
        self.now += 9
        self.assertEqual((await self.step(None))["film"], "")
        await self.step(movie(), "refresh")
        self.assertTrue(self.screen.s["playing"])
        await self.step(movie(state="Stopped"))
        self.assertFalse(self.screen.s["playing"])

    async def test_search_choice_and_no_logs(self):
        candidate = download.Film("示例", 2020, "tt1234567")
        self.perform.side_effect = [
            download.Outcome(choices=[candidate]),
            download.Outcome(result=download.Result(self.files[0], "mock", 25))]
        self.screen.home = True
        with redirect_stdout(io.StringIO()) as output:
            await self.step(movie())
            await self.step(movie(), "search:" + quote("示例 2020"))
            await self.session.jobs.task
            self.assertEqual((await self.step(movie()))["choices"], ["示例 (2020)"])
            await self.step(movie(), "choose:1")
            await self.session.jobs.task
            panel = await self.step(movie())
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(panel["film"], self.files[0].name)
        self.assertEqual(panel["choices"], [])
        self.assertFalse(self.screen.s["playing"])
        self.perform.assert_called_with(candidate, 200)

    async def test_heartbeat(self):
        for _ in range(3):
            await self.step(movie())
        self.assertEqual(len(self.screen.panels), 1)
        self.now += 11
        await self.step(movie())
        self.assertEqual(len(self.screen.panels), 2)

    async def test_direct_media_time_is_independent_of_subtitle_state(self):
        self.screen.local_timing = True
        self.fake("calibration.identity", return_value="a"*64)
        self.fake("calibration.load", return_value=-25500)
        panel = await self.step(movie(position=0))
        self.assertEqual(panel["mediaPosMs"], 0)
        self.assertFalse(panel["trackActive"])
        panel = await self.step(movie(position=60), "bind:1")
        self.assertTrue(panel["trackActive"])
        self.assertEqual((panel["mediaPosMs"], panel["mediaDurationMs"]), (60000, 200000))
        self.assertEqual((self.screen.s["pos"], self.screen.s["end"]), (34500, 105500))
        new = movie(title="Test Film", asset="new", position=229, duration=7914)
        panel = await self.step(new)
        self.assertTrue(self.screen.s["loaded"])  # Previous SRT remains in TV memory.
        self.assertFalse(panel["trackActive"])
        self.assertNotIn("offsetMs", panel)
        self.assertEqual((panel["mediaPosMs"], panel["mediaDurationMs"]), (229000, 7914000))
        self.session.jobs.choices = [download.Film("Test Film", 2025, "tt1234567")]
        panel = await self.step(new | dict(position=420, state="Paused"))
        self.assertTrue(panel["paused"])
        self.assertIn("选择版本", panel["sync"])
        self.assertEqual(panel["mediaPosMs"], 420000)
        self.assertFalse(panel["trackActive"])
        for sample in [None, movie(state="Stopped")]:
            panel = await self.step(sample)
            self.assertNotIn("mediaPosMs", panel)
            self.assertNotIn("mediaDurationMs", panel)
            self.assertNotIn("trackActive", panel)

    async def test_reconnect_prevents_stale_subtitles(self):
        self.screen.s.update(playing=True, loaded=True)
        await self.step(None)
        self.assertEqual(self.screen.actions(), ["pause"])
        await self.step(movie())
        await self.step(movie(asset="other"), "bind:1")
        self.save.assert_not_called()
        self.assertFalse(self.screen.s["playing"])

    async def test_auto_lookup_discard(self):
        s = movie(title="Film")
        await self.step(s)
        self.session.jobs.since -= 3
        self.perform.return_value = download.Outcome(result=download.Result(self.files[0], "mock", 10))
        await self.step(s)
        await self.session.jobs.task
        result = await self.step(movie(asset="other"))
        self.assertEqual(result["film"], "")
        self.assertFalse(self.screen.s["playing"])
        self.save.assert_not_called()

    async def test_restore_after_short_id_gap(self):
        await self.step(movie())
        await self.step(movie(), "bind:2")
        await self.step(movie(asset=""))
        self.assertFalse(self.screen.s["playing"])
        await self.step(movie())
        self.assertTrue(self.screen.s["playing"])
        self.assertEqual(self.screen.calls.count(b"sample"), 1)

    async def test_mute_keeps_temporary_file(self):
        s = movie(asset="")
        await self.step(s)
        await self.step(s, "bind:2", "offset:500")
        await self.step(s, "mute")
        self.assertFalse(self.screen.s["playing"])
        panel = await self.step(s, "resumeAuto")
        self.assertTrue(self.screen.s["playing"])
        self.assertEqual(panel["film"], self.files[1].name)
        self.assertEqual(self.screen.s["pos"], 22500)
        self.save.assert_not_called()

    async def test_auto_download_local_replay(self):
        s = movie(title="Film")
        await self.step(s)
        self.session.jobs.since -= 3
        cached = Path("Film (2018) [tt1234567].zh-CN.srt")
        self.perform.return_value = download.Outcome(result=download.Result(cached, "mock", 10))
        await self.step(s)
        await self.session.jobs.task
        self.files.append(cached)
        self.assertEqual((await self.step(s))["film"], cached.name)
        await self.step(movie(state="Stopped"))
        self.assertFalse(self.screen.s["playing"])
        self.assertEqual((await self.step(movie(asset="another", title="Film 2")))["film"], "")
        self.assertEqual((await self.step(s))["film"], cached.name)
        self.assertTrue(self.screen.s["playing"])
        self.perform.assert_called_once()
        self.save.assert_not_called()
        await self.step(movie(state="Stopped"))
        self.files.remove(cached)
        self.assertEqual((await self.step(s))["film"], "")
        self.assertFalse(self.screen.s["playing"])

    async def test_ignore_commands_from_previous_session(self):
        await self.step(movie(), "bind:1", "search:Other", "choose:2", "offset:1000")
        self.assertEqual(self.session.engine.offset_ms, 0)
        self.assertIsNone(self.session.jobs.task)
        self.save.assert_not_called()
        self.assertFalse(self.screen.s["playing"])
        await self.step(movie(), "bind:2")
        self.save.assert_called_once_with({"id":self.files[1].name})
        self.assertTrue(self.screen.s["playing"])

    async def test_disconnect(self):
        read = self.fake("apple.read", side_effect=[movie(), movie(), ConnectionError()])
        self.screen.commands = ["bind:1"]
        self.screen.panel = lambda _: self.screen.commands.append("bind:2")
        with patch("headless.INTERVAL", 0.001), self.assertRaises(ConnectionError):
            await headless.run("tv", "watch", self.screen, asyncio.Event())
        read.assert_called_with("tv", "watch", with_id=True)
        self.save.assert_called_once_with({"id": self.files[1].name})
        self.assertIn("play", self.screen.calls)
        self.assertFalse(self.screen.s["playing"])

    async def test_episode_auto_alignment_does_not_leak(self):
        import autotime as a
        path=Path("Sample Series (2030) S01E01 [tt9000000004].zh-CN.srt")
        self.files.append(path)
        self.fake('autotime.PROFILES',new={('tt9000000004',1):a.Profile(10,3,82)})
        self.fake('autotime.save_points')
        self.fake('autotime.resume_points',return_value=[])
        self.fake('autotime.inspect_track',return_value=a.Alignment(85.25,5.25,5.25,100,.8))
        self.fake('catalog.resolve',side_effect=lambda s,asset,*rest: path if asset=="id" else None)
        def row(pos):
            return movie(position=pos,duration=3600,series='Sample Series',title='Episode')
        self.screen.home=True
        await self.step(row(0))
        await self.session.timing.task
        for pos in (12,72,73,80,157,158):
            await self.step(row(pos))
        self.assertEqual(self.session.engine.delay_ms,69750)
        self.assertEqual(self.session.timing.phase,"paired")
        await self.step(movie(asset="new",position=0))
        self.assertEqual(self.session.engine.delay_ms,0)
        self.assertFalse(self.session.timing.jumps)

    async def test_remember_only_matching_version_across_restart(self):
        self.screen.local_timing = True
        records = {}
        self.fake("calibration.identity", side_effect=lambda s, p: ("a" if p == self.files[0] else "b") * 64)
        self.fake("calibration.load", side_effect=records.get)
        self.fake("calibration.save", side_effect=lambda k, ms: records.update({k:ms}) or True)
        self.fake("calibration.remove", side_effect=lambda k: records.pop(k, None) is not None)
        await self.step(movie())
        initial = await self.step(movie(), "bind:1", "offset:-5000", "offset:-1000")
        self.assertEqual(initial["offsetMs"], -6000)
        self.assertTrue(initial["timingSaved"])
        self.assertEqual(self.screen.s["pos"], 16000)
        await self.session.close()
        self.session = headless.Session(self.screen)
        self.addAsyncCleanup(self.session.close)
        await self.step(movie())
        resumed = await self.step(movie(), "bind:1")
        self.assertEqual(resumed["offsetMs"], -6000)
        self.assertEqual(self.screen.s["pos"], 16000)
        other = await self.step(movie(), "bind:2")
        self.assertEqual(other["offsetMs"], 0)
        self.assertFalse(other["timingSaved"])
        await self.step(movie(), "bind:1")
        reset = await self.step(movie(), "resetTiming")
        self.assertEqual(reset["offsetMs"], 0)
        self.assertEqual(records, {})

    async def test_align_dialogue_checks_version_and_paused_position(self):
        self.screen.local_timing = True
        self.fake("calibration.identity", return_value="c"*64)
        self.fake("calibration.load", return_value=None)
        save = self.fake("calibration.save", return_value=True)
        await self.step(movie())
        session = await self.step(movie(), "bind:1")
        command = "align:" + session["timingId"] + ":22000:17500"
        await self.step(movie(), command)
        await self.step(movie(state="Paused", position=26), command)
        await self.step(movie(state="Paused"), command.replace("c"*16, "a"*16))
        save.assert_not_called()
        result = await self.step(movie(state="Paused"), command)
        save.assert_called_once_with("c"*64, -4500)
        self.assertEqual(result["offsetMs"],-4500)
        await self.step(movie(position=30))
        self.assertEqual(self.screen.s["pos"], 25500)

    async def test_manual_total_includes_previous_automatic_delay_once(self):
        self.screen.local_timing = True
        self.fake("calibration.identity",return_value="d"*64)
        self.fake("calibration.load", return_value=None)
        save = self.fake("calibration.save", return_value=True)
        await self.step(movie())
        await self.step(movie(), "bind:1")
        self.session.engine.set_delay(19500)
        first = await self.step(movie(), "offset:-500")
        save.assert_called_once_with("d"*64, -20000)
        self.assertEqual(first["offsetMs"],-20000)
        self.assertEqual(self.screen.s["pos"], 2000)
        await self.step(movie(position=36))
        self.assertEqual(self.screen.s["pos"], 16000)
        self.assertEqual(self.session.engine.delay_ms,0)

    async def test_stop(self):
        event = asyncio.Event()
        def publish(_):
            loop.call_soon_threadsafe(event.set)
        loop = asyncio.get_running_loop()
        self.screen.panel = publish
        self.fake("apple.read", return_value=movie(title="Other"))
        await asyncio.wait_for(headless.run("tv", "watch", self.screen, event), 1)
        self.assertIn("play", self.screen.calls)
        self.assertFalse(self.screen.s["playing"])
