"""Exercise the provider chain with synthetic SRTs and no network or Keychain."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import finder


MOVIE = finder.Film("Test Film", 2031, "tt9000000001")
KEY = "fixture-only"
OFFICIAL = dict(file_id=42, lang="zho", subtitleFileName="Test.Film.HMAX.srt",
                source="OpenSubtitles.com")
LEGACY = dict(lang="zho", subtitleFileName="Test.Film.srt", source="The Subtitle DB",
              url="https://api.thesubtitledb.org/get/10")
STREMIO = dict(LEGACY, source="OpenSubtitles v3", url="https://subs5.strem.io/test",
               subtitleFileName="Test.Film.2031.MAX.WEB-DL.srt")
SRT = "".join(f"{i+1}\n00:00:{i*5:02},000 --> 00:00:{i*5+3:02},000\n字幕测试\n\n"
              for i in range(10)).encode()


class ProviderChain(TestCase):
    def fake(self, name, value):
        target = patch(name, return_value=value)
        self.addCleanup(target.stop)
        return target.start()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.key = self.fake("os_provider.get_key", KEY)
        self.search = self.fake("os_provider.search", [OFFICIAL.copy()])
        self.download = self.fake("os_provider.download", SRT)
        self.tsdb = self.fake("finder.tsdb", [LEGACY.copy()])
        self.stremio = self.fake("finder.opensubs", [])
        self.get = self.fake("finder.get", SRT)

    def test_cached_subtitle_uses_no_quota(self):
        (self.folder / MOVIE.filename).write_bytes(SRT)
        self.assertEqual(finder.fetch(MOVIE, folder=self.folder).provider, "本地字幕库")
        for request in (self.key, self.search, self.download, self.tsdb, self.stremio, self.get):
            request.assert_not_called()

    def test_public_max_precedes_generic_direct_without_spending_quota(self):
        self.search.return_value = [dict(OFFICIAL, subtitleFileName="Test.Film.WEB-DL.srt")]
        self.stremio.return_value = [dict(STREMIO, lang="zhe", file_id=99)]
        self.assertEqual(finder.fetch(MOVIE, folder=self.folder).provider, "OpenSubtitles v3")
        self.get.assert_called_once_with(STREMIO["url"], file=True)
        self.download.assert_not_called()

    def test_equal_generic_candidates_prefer_direct(self):
        self.search.return_value = [dict(OFFICIAL, subtitleFileName=LEGACY["subtitleFileName"])]
        self.stremio.return_value = [dict(STREMIO, lang="eng"), dict(STREMIO, season=1, episode=2)]
        self.assertEqual(finder.fetch(MOVIE, folder=self.folder).provider, "OpenSubtitles.com")
        self.get.assert_not_called()
        self.download.assert_called_once_with(42, KEY)

    def test_invalid_public_max_then_one_direct_then_generic_public(self):
        generic = dict(OFFICIAL, subtitleFileName="Test.Film.WEB-DL.srt")
        self.search.return_value = [generic, dict(generic, file_id=43)]
        self.stremio.return_value = [STREMIO]
        self.get.side_effect = [b"not an SRT", SRT]
        self.download.return_value = b"not an SRT"
        self.assertEqual(finder.fetch(MOVIE, folder=self.folder).provider, "The Subtitle DB")
        self.download.assert_called_once_with(42, KEY)
        self.assertEqual([call.args[0] for call in self.get.call_args_list],
                         [STREMIO["url"], LEGACY["url"]])

    def test_no_key_parallel_public_search_and_tie_order(self):
        from threading import Barrier
        self.key.return_value = ""
        rendezvous = Barrier(2, timeout=2)
        def lookup(row):
            rendezvous.wait()
            return [row]
        self.tsdb.side_effect = lambda film: lookup(dict(LEGACY, movieReleaseName="Test.HMAX"))
        self.stremio.side_effect = lambda film: lookup(STREMIO)
        self.assertEqual(finder.fetch(MOVIE, folder=self.folder).provider, "The Subtitle DB")
        self.search.assert_not_called()
        self.download.assert_not_called()
        self.get.assert_called_once_with(LEGACY["url"], file=True)

    def test_temporary_failure_skips_repeated_requests_to_same_source(self):
        self.key.return_value = ""
        self.stremio.return_value = [STREMIO, dict(STREMIO, url="https://subs5.strem.io/other")]
        self.get.side_effect = [finder.SourceUnavailable("限流"), SRT]
        self.assertEqual(finder.fetch(MOVIE, folder=self.folder).provider, "The Subtitle DB")
        self.assertEqual([call.args[0] for call in self.get.call_args_list],
                         [STREMIO["url"], LEGACY["url"]])

    def test_official_first_and_rank_before_spending(self):
        self.search.return_value.insert(0, dict(OFFICIAL, file_id=41, subtitleFileName="Test.DVD.srt"))
        result = finder.fetch(MOVIE, folder=self.folder)
        self.assertEqual((result.provider, result.cues), ("OpenSubtitles.com", 10))
        self.search.assert_called_once_with(MOVIE, KEY)
        self.download.assert_called_once_with(42, KEY)
        self.tsdb.assert_not_called()
        self.stremio.assert_not_called()
        self.get.assert_not_called()

    def test_no_key_keeps_existing_sources(self):
        self.key.return_value = ""
        self.assertEqual(finder.fetch(MOVIE, folder=self.folder).provider, "The Subtitle DB")
        self.search.assert_not_called()
        self.download.assert_not_called()

    def test_search_limit_falls_back(self):
        from os_provider import ProviderError
        self.search.side_effect = ProviderError("限流")
        self.assertEqual(finder.fetch(MOVIE, folder=self.folder).provider, "The Subtitle DB")
        self.download.assert_not_called()

    def test_download_limit_or_bad_content_only_spends_once(self):
        for response in (finder.LookupFailure("限流"), b"not an SRT"):
            with self.subTest(response=response), TemporaryDirectory() as tmp:
                self.search.return_value = [OFFICIAL.copy(), dict(OFFICIAL, file_id=43)]
                self.download.reset_mock()
                self.download.side_effect = [response, SRT]
                result = finder.fetch(MOVIE, folder=Path(tmp))
                self.assertEqual((result.provider, result.cues), ("The Subtitle DB", 10))
                self.download.assert_called_once_with(42, KEY)

    def test_wrong_episode_never_downloaded(self):
        show = finder.Film("Test Series", 2031, "tt9000000002", 2, 5)
        self.search.return_value = [dict(OFFICIAL, subtitleFileName="Series.S02E04.srt",
                                         season=2, episode=4)]
        self.tsdb.return_value = []
        with self.assertRaises(finder.LookupFailure):
            finder.fetch(show, folder=self.folder)
        self.search.assert_called_once_with(show, KEY)
        self.download.assert_not_called()

    def test_public_episode_requires_matching_language_and_numbers(self):
        show = finder.Film("Test Series", 2031, "tt9000000002", 2, 5)
        self.search.return_value = [dict(OFFICIAL, subtitleFileName="Series.S02E05.srt")]
        match = dict(STREMIO, subtitleFileName="Series.S02E05.HMAX.srt")
        self.stremio.return_value = [
            dict(match, lang="eng", url="https://subs5.strem.io/english"),
            dict(match, season=2, episode=4, url="https://subs5.strem.io/wrong"),
            match,
        ]
        self.assertEqual(finder.fetch(show, folder=self.folder).provider, "OpenSubtitles v3")
        self.tsdb.assert_not_called()
        self.get.assert_called_once_with(match["url"], file=True)
        self.download.assert_not_called()

    def test_legacy_file_id_cannot_trigger_official_download(self):
        self.search.return_value = []
        self.tsdb.return_value = []
        url = "https://subs5.strem.io/test"
        self.stremio.return_value = [dict(LEGACY, source="OpenSubtitles v3", file_id=42, url=url)]
        result = finder.fetch(MOVIE, folder=self.folder)
        self.assertEqual(result.provider, "OpenSubtitles v3")
        self.get.assert_called_once_with(url, file=True)
        self.download.assert_not_called()
