"""Offline integration from provider-shaped responses to the playback clock."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

import calibration
import finder
import headless
import movie_refs
import settings
from test_headless import Screen, movie
from test_movie_timing import srt


class TestMovieRefs(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(settings, "STATE", self.root))
        self.path = self.root / "Example (2030) [tt1234567].zh-CN.srt"
        self.path.write_bytes(srt(chinese=True))
        self.enterContext(patch("catalog.local_files", return_value=[self.path]))
        self.enterContext(patch("catalog.resolve", side_effect=lambda s, aid, *_: self.path if aid=="id" else None))
        self.sample = movie(title="Example",duration=3600,position=40)
        self.screen = Screen()
        self.screen.local_timing = True
        self.refs = [dict(lang="eng",subtitleFileName="Example.2030.WEB.srt",url="test-web")]
        self.find = self.enterContext(patch("finder.opensubs", return_value=self.refs))
        self.get = self.enterContext(patch("finder.get", side_effect=self.endpoint))
        self.ticket = self.enterContext(patch("os_provider.download", side_effect=AssertionError))
        self.session = headless.Session(self.screen)
        self.addAsyncCleanup(self.session.close)

    def endpoint(self, address, **kw):
        if address == "test-web":
            return srt()
        if address == "https://api.thesubtitledb.org/get/23":
            return srt(20000)
        if address.startswith("https://api.thesubtitledb.org/v1/by-imdb/tt1234567?lang=en"):
            return dict(title=dict(imdb="tt1234567",media_type="movie"),
                        subtitles=dict(items=[dict(id=23, release_name="Example.2030.HMAX.WEB",
                            format="srt",language="en",download_url="https://api.thesubtitledb.org/get/23")]))
        raise finder.LookupFailure("unknown fixture")

    async def test_background_review_applied_and_not_repeated(self):
        await self.session.step(self.sample)
        self.assertEqual(self.screen.s["pos"],40000)
        await self.session.movie.job
        await self.session.step(self.sample)
        self.assertEqual(self.screen.s["pos"],20000)
        self.assertTrue(self.screen.panels[-1]["timingSaved"])
        self.assertEqual(calibration.load(self.session.timing_key),-20000)
        await self.session.step(None)
        await self.session.step(dict(self.sample,state="Stopped"))
        await self.session.step(self.sample)
        self.assertEqual(self.screen.s["pos"],20000)
        self.find.assert_called_once()
        self.ticket.assert_not_called()

    async def test_pending_manual_command_wins(self):
        await self.session.step(self.sample)
        await self.session.movie.job
        self.screen.commands = ["offset:1000"]
        await self.session.step(self.sample)
        self.assertEqual(self.screen.s["pos"],41000)
        self.assertEqual(calibration.load(self.session.timing_key),1000)
        await self.session.step(self.sample)
        self.assertEqual(self.screen.s["pos"],41000)

    async def test_changed_movie_discards_previous_analysis(self):
        await self.session.step(self.sample)
        key = self.session.timing_key
        await self.session.movie.job
        await self.session.step(dict(self.sample,asset="next",title="Other"))
        self.assertIsNone(calibration.load(key))
        self.assertEqual(self.session.engine.offset_ms,0)

    async def test_no_reference_no_clock_change_and_no_tickets(self):
        self.get.side_effect = finder.LookupFailure("offline")
        await self.session.step(self.sample)
        await self.session.movie.job
        await self.session.step(self.sample)
        self.assertEqual(self.screen.s["pos"],40000)
        self.assertIsNone(calibration.load(self.session.timing_key))
        self.assertEqual(self.session.movie.phase,"unavailable")
        self.assertEqual(self.get.call_count,1)
        self.ticket.assert_not_called()

    async def test_cancelled_or_unrelated_reference_ignored(self):
        ev = Event()
        ev.set()
        self.assertIsNone(movie_refs._safe(None,self.path,3600,ev))
        self.find.assert_not_called()
        self.get.return_value = dict(title=dict(imdb="tt7654321",media_type="movie"))
        self.get.side_effect = None
        self.assertFalse(movie_refs._ts_english(finder.Film("Test",2030,"tt1234567")))
        self.assertEqual(movie_refs._select([dict(self.refs[0],episode=1)]),([],[]))
