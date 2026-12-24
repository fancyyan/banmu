"""Offline phone dictation through a simulated TV and local subtitle providers."""
import asyncio
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from threading import Event
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch
from urllib.parse import quote

import calibration
import finder
import headless
import movie_timing
import settings
import speech_timing
from test_headless import Screen, movie
from test_speech_timing import LINE, start, track


class ListenTests(IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(settings, "STATE", root))
        self.path = root / "Example (2030) [tt1234567].zh-CN.srt"
        other = root / "Other (2031) [tt7654321].zh-CN.srt"
        for path in (self.path, other):
            path.write_bytes(track(True))
        self.enterContext(patch("catalog.local_files", return_value=[self.path, other]))
        self.enterContext(patch("catalog.load", return_value={"id": self.path.name, "next": other.name}))
        self.now = 100.0
        self.enterContext(patch("headless.monotonic", side_effect=lambda: self.now))
        self.enterContext(patch("engine.monotonic", side_effect=lambda: self.now))
        self.sample = movie(title="Example", duration=3600, position=59)
        self.screen = Screen()
        self.screen.local_timing = True
        self.session = headless.Session(self.screen)
        self.addAsyncCleanup(self.session.close)

        # The simulated TV clock ends at 105.5 s. Move the unique line to 55 s.
        english = track(replace={0: LINE, 21: "Another passenger boarded."})
        row = dict(lang="eng", subtitleFileName="Example.BluRay.srt", url="test-english")
        self.find = self.enterContext(patch("finder.opensubs", return_value=[row]))
        self.get = self.enterContext(patch("finder.get", side_effect=lambda url, **kw:
                                           english if url == "test-english" else {}))
        self.ticket = self.enterContext(patch("os_provider.download", side_effect=AssertionError))

    def tearDown(self):
        self.ticket.assert_not_called()
        for output in (self.screen.panels, self.find.call_args_list, self.get.call_args_list):
            self.assertNotIn("emeralds", str(output))
            self.assertNotIn("watermelon", str(output))

    async def step(self, *commands, **change):
        self.now += 1
        self.sample["position"] += 1
        self.sample.update(change)
        self.screen.commands.extend(commands)
        await self.session.step(self.sample)
        return self.screen.panels[-1]

    async def ready(self):
        await self.step()
        panel = await self.step()
        self.assertTrue(panel["canListen"])
        self.token = panel["listenId"]
        self.assertRegex(self.token, r"^[a-f0-9]{16}$")
        for _ in range(7):
            self.assertEqual((await self.step())["listenId"], self.token)
        self.key = self.session.timing_key

    def request(self, text=LINE, age=6250):
        return f"speech:{self.token}:{age}:{quote(text, safe='')}"

    async def submit(self, text=LINE):
        await self.ready()
        panel = await self.step(self.request(text))
        self.assertEqual(panel["speechState"], "checking")
        self.assertFalse(panel["canListen"])
        # Let the worker finish before the next observation polls its result.
        return await self.session.speech.job

    async def test_signed_total_applied_saved_and_reloaded(self):
        result = await self.submit()
        expected = start(0) - (self.sample["position"]*1000 - 6250)
        self.assertEqual(expected, -7750)
        self.assertEqual(result, speech_timing.Evidence(expected, 12))
        panel = await self.step()
        self.assertEqual(panel["speechState"], "matched")
        self.assertTrue(panel["timingSaved"])
        self.assertEqual(panel["offsetMs"], expected)
        self.assertEqual(self.screen.s["pos"], self.sample["position"]*1000 + expected)
        self.assertEqual(calibration.load(self.key), expected)
        await self.step(state="Stopped")
        panel = await self.step(state="Playing")
        self.assertEqual(panel["offsetMs"], expected)
        self.assertTrue(panel["timingSaved"])
        self.find.assert_called_once_with(finder.Film("Example", 2030, "tt1234567"))

    async def test_too_few_words_or_impossible_age_do_not_start_lookup(self):
        await self.ready()
        for request in (self.request("watermelon mango apple grape"), self.request(age=420),
                        self.request(age=34000), self.request(LINE+"\x00")):
            await self.step(request)
            self.assertIsNone(self.session.speech.job)
        self.find.assert_not_called()
        self.get.assert_not_called()
        self.assertIsNone(calibration.load(self.key))

    async def test_unmatched_words_never_published(self):
        result = await self.submit("the watermelon bounced along a winding country lane")
        self.assertIsNone(result)
        panel = await self.step()
        self.assertEqual(panel["speechState"], "failed")
        self.assertIn("定位这段英文", panel["sync"])
        self.assertNotIn("watermelon", str(panel))
        self.assertNotIn("watermelon", str(self.session.speech.checks))
        self.assertEqual(panel["offsetMs"], 0)
        self.assertIsNone(calibration.load(self.key))

    async def test_missing_references_do_not_blame_microphone(self):
        self.find.return_value = []
        self.assertIsNone(await self.submit())
        panel = await self.step()
        self.assertEqual(panel["speechState"], "failed")
        self.assertIn("未取得可用的英文参考字幕", panel["sync"])
        self.assertNotIn(LINE, str(panel))
        self.assertIsNone(calibration.load(self.key))

    async def test_reference_cut_mismatch_does_not_suggest_rerecording(self):
        different = track(edit=lambda n: 5000 if n>60 else 0)
        self.get.side_effect = lambda url, **kw: different if url=="test-english" else {}
        self.assertIsNone(await self.submit())
        panel = await self.step()
        self.assertIn("时间轴无法可靠对齐", panel["sync"])
        self.assertIn("保留原时间", panel["sync"])
        self.assertIsNone(calibration.load(self.key))

    async def test_stale_request_after_pause(self):
        await self.ready()
        panel = await self.step(state="Paused")
        self.assertFalse(panel["canListen"])
        panel = await self.step(self.request(), state="Playing")
        self.assertNotEqual(panel["listenId"], self.token)
        self.assertIsNone(self.session.speech.job)
        self.find.assert_not_called()

    async def test_seek_discards_result_and_invalidates_request(self):
        self.assertIsNotNone(await self.submit())
        panel = await self.step(position=25)
        self.assertNotEqual(panel["listenId"], self.token)
        self.assertEqual(panel["offsetMs"], 0)
        await self.step(self.request())
        self.assertIsNone(self.session.speech.job)
        self.find.assert_called_once()
        self.assertIsNone(calibration.load(self.key))

    async def test_new_title_discards_result(self):
        self.assertIsNotNone(await self.submit())
        await self.step(asset="next", title="Other")
        panel = await self.step()
        self.assertNotEqual(self.key, self.session.timing_key)
        self.assertEqual(panel["offsetMs"], 0)
        self.assertIsNone(calibration.load(self.key))
        self.assertIsNone(calibration.load(self.session.timing_key))

    async def test_manual_offset_beats_unpolled_match(self):
        self.assertIsNotNone(await self.submit())
        await self.step("offset:1000")
        self.assertIsNone(self.session.speech.job)
        self.assertEqual((await self.step())["offsetMs"], 1000)
        self.assertEqual(calibration.load(self.key), 1000)

    async def test_manual_offset_cancels_running_lookup(self):
        started, release, finished = Event(), Event(), Event()

        def delayed(*args):
            started.set()
            release.wait(3)
            finished.set()
            return speech_timing.Evidence(-7750, 12)

        await self.ready()
        with patch("listen.analyze", side_effect=delayed):
            await self.step(self.request())
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                stop = self.session.speech.stop
                await self.step("offset:-500")
                self.assertTrue(stop.is_set())
            finally:
                release.set()
            self.assertTrue(await asyncio.to_thread(finished.wait, 2))
        self.assertEqual((await self.step())["offsetMs"], -500)
        self.assertEqual(calibration.load(self.key), -500)


class SplitFitTests(TestCase):
    def tracks(self, edit=lambda i: 0):
        rng = Random(47)
        zh, en = [], []
        for i in range(300):
            t = 5000 + 10000*i + rng.randrange(3500)
            zh.append(t + 120 + rng.randrange(-65, 66) + edit(i))
            # A few merged lines, some wider timing variation, and extra SDH.
            if i % 7:
                en.append(t - (280 if i % 3 == 0 else 0))
            if i % 3 == 0:
                en.append(t + 2500)
        return (movie_timing._Track(zh, zh[-1]+1000, {}),
                movie_timing._Track(en, en[-1]+1000, {}), 3000000)

    def test_extra_captions_and_mild_variation(self):
        tracks = self.tracks()
        self.assertIsNone(movie_timing._fit(*tracks))
        score, shift = speech_timing._split_fit(*tracks)
        self.assertGreater(score, .8)
        self.assertAlmostEqual(shift, 120, delta=40)
        self.assertAlmostEqual(speech_timing._clock(*tracks), 120, delta=40)

    def test_local_edit_and_regional_drift(self):
        for edit in (lambda i: 2300 if 144 <= i < 158 else 0,
                     lambda i: 1500 if 144 <= i < 158 else 0,
                     lambda i: 280 if i >= 200 else 0):
            tracks = self.tracks(edit)
            self.assertIsNone(speech_timing._split_fit(*tracks))
            self.assertIsNone(speech_timing._clock(*tracks))

    def test_one_shared_silent_edge_but_not_a_missing_scene(self):
        zh, en, length = self.tracks()
        expected = speech_timing._clock(zh, en, length)
        longer = length + 500000
        self.assertIsNotNone(expected)
        for track in (zh, en):
            self.assertTrue(movie_timing._covers(track, longer))
        self.assertEqual(speech_timing._clock(zh, en, longer), expected)
        def shifted(track):
            return movie_timing._Track([t+500000 for t in track.times], track.end+500000, {})
        self.assertEqual(speech_timing._clock(shifted(zh), shifted(en), longer), expected)
        self.assertIsNone(speech_timing._clock(shifted(zh), shifted(en), 4000000))
        extra = movie_timing._Track(en.times+[3300000], 3301000, {})
        self.assertIsNone(speech_timing._clock(zh, extra, longer))
        def middle(track):
            return movie_timing._Track([t for t in track.times if not 1000000<t<1700000],
                                       track.end, {})
        self.assertIsNone(speech_timing._clock(middle(zh), middle(en), length))
