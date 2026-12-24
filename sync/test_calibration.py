"""Synthetic media metadata and an isolated temporary state directory."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import calibration as cal
from engine import Sample
import settings


class Calibration(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        state = patch.object(settings, "STATE", root / "state")
        state.start()
        self.addCleanup(state.stop)
        self.store = settings.STATE / "calibration.json"
        self.track = root / "Fixture S01E02.srt"
        self.track.write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\nHello\n")
        self.sample = Sample("Max", "Chapter", "Playing", 42, 1800, 1, 2, "Fixture")
        self.key = cal.identity(self.sample, self.track)
        self.assertRegex(self.key, "^[0-9a-f]{64}$")

    def test_edition_only(self):
        self.assertTrue(cal.save(self.key, -750))
        resumed = replace(self.sample, title="", state="Paused", position=102, series="FIXTURE")
        self.assertEqual(cal.load(cal.identity(resumed, self.track)), -750)
        for change in (dict(app="Other"), dict(season=2), dict(episode=1),
                       dict(series="Other"), dict(duration=1801)):
            key = cal.identity(replace(self.sample, **change), self.track)
            self.assertIsNotNone(key)
            self.assertIsNone(cal.load(key))
        movie = replace(self.sample, series="", season=None, episode=None, title="")
        key = cal.identity(movie, self.track)
        self.assertTrue(cal.save(key, 60))
        self.assertEqual(cal.identity(replace(movie, title="Chapter"), self.track), key)
        other = self.track.with_name("Other.srt")
        other.write_bytes(self.track.read_bytes())
        self.assertIsNone(cal.load(cal.identity(movie, other)))
        self.track.write_bytes(other.read_bytes().replace(b"Hello", b"World"))
        self.assertIsNone(cal.load(cal.identity(movie, self.track)))

    def test_invalid_metadata(self):
        self.assertIsNone(cal.identity(None, self.track))
        for field, values in (("app", ("", " ", None, "bad\napp")), ("series", (1, "a" * 121)),
                              ("season", (-1, True, 1000)), ("episode", (0, 10000, 1.5)),
                              ("duration", (None, -10, 149, 1800.0, "1800", 86401))):
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertIsNone(cal.identity(replace(self.sample, **{field: value}), self.track))

    def test_invalid_track(self):
        other = self.track.with_name("Other.srt")
        link = self.track.with_name("Link.srt")
        link.symlink_to(self.track)
        for path in (None, link, other, self.track.parent):
            self.assertIsNone(cal.identity(self.sample, path))
        for name in ("copy.txt", ".hidden.srt"):
            copy = self.track.with_name(name)
            copy.write_bytes(self.track.read_bytes())
            self.assertIsNone(cal.identity(self.sample, copy))
        for data in (b"", b"random bytes", self.track.read_bytes() + b"x" * (4 * 1024 * 1024)):
            other.write_bytes(data)
            self.assertIsNone(cal.identity(self.sample, other))

    def test_signed_offsets_private_file_and_removal(self):
        self.assertIsNone(cal.load(self.key))
        self.assertTrue(cal.remove(self.key))
        self.assertFalse(self.store.exists())
        for ms in (cal.MAX_OFFSET_MS, -cal.MAX_OFFSET_MS, 0):
            self.assertTrue(cal.save(self.key, ms))
            self.assertEqual(cal.load(self.key), ms)
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.store.read_bytes()), {self.key: 0})
        other = "f" * 64
        self.assertTrue(cal.save(other, 5))
        self.assertTrue(cal.remove(self.key))
        self.assertIsNone(cal.load(self.key))
        self.assertEqual(cal.load(other), 5)
        self.assertTrue(cal.remove(self.key))

    def test_reject_invalid_updates(self):
        for key in (None, [], "", "title", "a" * 63, "g" * 64):
            self.assertFalse(cal.save(key, 500))
            self.assertFalse(cal.remove(key))
            self.assertIsNone(cal.load(key))
        for ms in (None, True, 0.5, "-50", cal.MAX_OFFSET_MS + 1, -cal.MAX_OFFSET_MS - 1):
            self.assertFalse(cal.save(self.key, ms))
        self.assertFalse(self.store.exists())

    def test_bad_state_is_never_applied(self):
        settings.STATE.mkdir()
        duplicate = '{"%s": 2, "%s": 3}' % (self.key, self.key)
        for data in (b"{", b"\xff", b"[]", b"[" * 2000, b" " * 32768 + b"{}",
                     duplicate.encode(), json.dumps({self.key: True}).encode(),
                     json.dumps({self.key: -300001}).encode(),
                     json.dumps({self.key: 100, "bad": 0}).encode()):
            self.store.write_bytes(data)
            self.assertIsNone(cal.load(self.key))
            self.assertFalse(cal.save(self.key, 50))
            self.assertEqual(self.store.read_bytes(), data)

    def test_no_follow_and_failed_publish(self):
        settings.STATE.mkdir()
        self.store.symlink_to(self.track)
        self.assertFalse(cal.save(self.key, 0))
        self.assertTrue(self.store.is_symlink())
        self.store.unlink()
        self.assertTrue(cal.save(self.key, 55))
        with patch.object(os, "replace", side_effect=OSError):
            self.assertFalse(cal.save(self.key, -10))
            self.assertFalse(cal.remove(self.key))
        self.assertEqual(cal.load(self.key), 55)
        self.assertEqual(list(settings.STATE.iterdir()), [self.store])

    def test_limit_evicts_least_recently_adjusted(self):
        first, second, third = (c * 64 for c in "abc")
        with patch.object(cal, "MAX_RECORDS", 2):
            for key, ms in ((first, 1), (second, 2), (first, 0), (third, -5)):
                self.assertTrue(cal.save(key, ms))
            self.assertEqual(cal.load(first), 0)
            self.assertIsNone(cal.load(second))
            self.assertEqual(cal.load(third), -5)
        with patch.object(cal, "MAX_RECORDS", 1):
            self.assertIsNone(cal.load(first))
