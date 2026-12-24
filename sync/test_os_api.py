"""Synthetic OpenSubtitles.com responses, with both HTTP layers replaced."""
from unittest import TestCase
from unittest.mock import patch

from finder import Film
import os_provider as provider


MOVIE = Film("Example Film", 2031, "tt0123456")
SERIES = Film("Example Show", 2032, "tt7654321", 2, 5)
FEATURE = dict(feature_type="Movie", imdb_id="123456")
EPISODE = dict(feature_type="Episode", imdb_id=1111111, parent_imdb_id="7654321",
               season_number="2", episode_number=5)
KEY = "fixture-only"


def item(details=FEATURE, name="Example", **changes):
    attrs = dict(feature_details=details, language="zh-cn", release="Example.HMAX",
                 files=[dict(file_id="37", file_name=name)], fps=23.976)
    attrs.update(changes)
    return {"attributes": attrs}


class OfficialResults(TestCase):
    def setUp(self):
        self.enterContext(patch.object(provider, "_retry_at", 0.0))
        self.api = self.enterContext(patch.object(provider, "_api"))
        self.file = self.enterContext(patch.object(provider, "_file"))

    def test_movie_search_maps_languages_formats_and_fps(self):
        self.api.return_value = {"data": [
            item(), item(name="Bilingual.SRT", language="ze"),
            item(name="Traditional.ass", language="zh-tw"), item(name="", language="ZH-CN"),
            item(language="en"), item(language="ja"),
        ]}
        rows = provider.search(MOVIE, KEY)
        self.api.assert_called_once_with(KEY, params=dict(imdb_id=123456, type="movie",
                                                         languages="ze,zh-cn,zh-tw"))
        self.assertEqual([(r["lang"], r["subtitleFileName"]) for r in rows], [
            ("zho", "Example.srt"), ("zhe", "Bilingual.srt"), ("zht", "Traditional.srt"),
            ("zho", "Example.HMAX.srt"),
        ])
        self.assertEqual((rows[0]["file_id"], rows[0]["fpsMilli"], rows[0]["source"]),
                         (37, 23976, "OpenSubtitles.com"))
        self.file.assert_not_called()

    def test_movie_excludes_wrong_title_parts_and_automatic_translations(self):
        self.api.return_value = {"data": [
            item(dict(FEATURE, imdb_id=123457)), item(dict(FEATURE, episode_number=1)),
            item(dict(FEATURE, feature_type="Episode")), item(nb_cd=2),
            item(files=[dict(file_id=1), dict(file_id=2)]), item(files=[]),
            item(foreign_parts_only=True), item(ai_translated=True), item(machine_translated=True),
            item(files=[dict(file_id=True)]), item(files=[dict(file_id="0")]),
            None, {}, {"attributes": []},
        ]}
        self.assertEqual(provider.search(MOVIE, KEY), [])

    def test_episode_requires_exact_parent_season_and_episode(self):
        self.api.return_value = {"data": [
            item(EPISODE, name="Show.S02E05"), item(dict(EPISODE, season_number=1)),
            item(dict(EPISODE, episode_number=4)), item(dict(EPISODE, parent_imdb_id=None)),
            item(dict(EPISODE, parent_imdb_id=1111111, imdb_id=7654321)),
            item(dict(EPISODE, feature_type="Movie")),
        ]}
        rows = provider.search(SERIES, KEY)
        self.api.assert_called_once_with(KEY, params=dict(parent_imdb_id=7654321, season_number=2,
            episode_number=5, type="episode", languages="ze,zh-cn,zh-tw"))
        self.assertEqual([(r["season"], r["episode"], r["subtitleFileName"]) for r in rows],
                         [(2, 5, "Show.S02E05.srt")])

    def test_incomplete_identity_never_starts_a_search(self):
        for film in (Film("Test", 2031, "bad"), Film("Test", 2031, SERIES.imdb, 2, None),
                     Film("Test", 2031, SERIES.imdb, None, 5)):
            self.assertEqual(provider.search(film, KEY), [])
        self.api.assert_not_called()

    def test_last_ticket_still_delivers_data_then_pauses_until_reset(self):
        link = "https://example.invalid/download/fixture"
        self.api.return_value = dict(remaining=0, reset_time_utc="2030-01-01T00:01:00Z", link=link)
        self.file.return_value = b"fixture bytes"
        with patch.object(provider, "time") as clock:
            clock.time.return_value = 1893456000  # 2030-01-01 00:00 UTC
            clock.monotonic.return_value = 100
            self.assertEqual(provider.download(37, KEY), b"fixture bytes")
            clock.monotonic.return_value = 159
            self.assertEqual(provider.search(MOVIE, KEY), [])
            self.assertRaises(provider.ProviderError, provider.download, 38, KEY)
            self.api.assert_called_once_with(KEY, file_id=37)
            self.file.assert_called_once_with(link)
            clock.monotonic.return_value = 161
            self.api.return_value = {"data": [item()]}
            self.assertEqual(len(provider.search(MOVIE, KEY)), 1)
