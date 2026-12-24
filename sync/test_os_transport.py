"""Verify request boundaries and setup without reading a real API key."""
import io
import json
from contextlib import redirect_stdout
from unittest import TestCase
from unittest.mock import MagicMock, patch

import requests

import finder
import os_provider as provider
import os_key

SECRET = "synthetic-credential"
LINK = "https://www.opensubtitles.com/download/synthetic/subfile/media.srt"


def response(value, status=200, location=""):
    resp = MagicMock(status_code=status, is_redirect=bool(location))
    resp.headers = {"Location": location} if location else {}
    resp.__enter__.return_value = resp
    resp.iter_content.return_value = [value if isinstance(value, bytes) else json.dumps(value).encode()]
    return resp


class Transport(TestCase):
    def setUp(self):
        self.enterContext(patch.object(provider, "_retry_at", 0.0))
        self.http = self.enterContext(patch.object(requests.Session, "request"))

    def test_verification_is_search_only(self):
        self.http.return_value = response({"data": []})
        provider.verify(SECRET)
        self.http.assert_called_once()
        args, kwargs = self.http.call_args
        self.assertEqual(args, ("GET", provider.API+"/subtitles?imdb_id=133093&languages=zh-cn"))
        self.assertEqual(kwargs["headers"]["Api-Key"], SECRET)
        self.assertFalse(kwargs["allow_redirects"])
        self.assertIn("Banmu", kwargs["headers"]["User-Agent"])

    def test_redirect_only_for_same_search(self):
        url = provider.API+"/subtitles?languages=zh-cn&imdb_id=133093"
        self.http.side_effect = [response({}, 301, url), response({"data": []})]
        provider.verify(SECRET)
        self.assertEqual(self.http.call_count, 2)
        self.http.side_effect = None
        for other in (url+"9", url.replace("https:", "http:"), "https://example.org/"):
            self.http.reset_mock()
            self.http.return_value = response({}, 302, other)
            self.assertRaises(provider.ProviderError, provider.verify, SECRET)
            self.http.assert_called_once()

    def test_no_key_in_file_request(self):
        self.http.side_effect = [response(dict(link=LINK)), response(b"subtitle data")]
        self.assertEqual(provider.download(17, SECRET), b"subtitle data")
        api, file = self.http.call_args_list
        self.assertEqual(api.args, ("POST", provider.API+"/download"))
        self.assertEqual(api.kwargs["json"], {"sub_format": "srt", "file_id": 17})
        self.assertEqual(api.kwargs["headers"]["Api-Key"], SECRET)
        self.assertEqual(file.args, ("GET", LINK))
        self.assertFalse(file.kwargs["allow_redirects"])
        self.assertNotIn(SECRET, str(file))

    def test_external_link_and_redirect_not_followed(self):
        for url in (LINK.replace("https:", "http:"), LINK.replace(".com/", ".com.invalid/"),
                    LINK.replace(".com/", ".com@example.invalid/"), "file:///bad", None):
            self.assertRaises(provider.ProviderError, provider._file, url)
        self.http.assert_not_called()
        self.http.side_effect = [response(dict(link=LINK)), response({},302,"https://example.org/x")]
        self.assertRaises(provider.ProviderError, provider.download, 17, SECRET)
        self.assertEqual(self.http.call_count, 2)

    def test_failures_are_bounded_and_redacted(self):
        for code in (403, 406, 429, 502):
            self.http.return_value = response(dict(message=SECRET), code)
            with self.assertRaises(provider.ProviderError) as caught:
                provider.verify(SECRET)
            self.assertNotIn(SECRET, str(caught.exception))
        self.assertGreater(provider._retry_at, 0)
        self.http.return_value = response(b"too large")
        with patch.object(provider, "LIMIT", 5):
            self.assertRaises(provider.ProviderError, provider._file, LINK)
        self.http.side_effect = requests.RequestException(LINK)
        with self.assertRaises(provider.ProviderError) as caught:
            provider._file(LINK)
        self.assertNotIn(LINK, str(caught.exception))

    def test_complete_episode_lookup(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        film = finder.Film("Test Show", 2031, "tt1234567", 2, 5)
        data = {"attributes": dict(language="zh-cn", release="Test.Show.S02E05.MAX",
                feature_details=dict(feature_type="Episode", parent_imdb_id=1234567,
                                     season_number=2, episode_number=5),
                files=[dict(file_id=55, file_name="Test.Show.S02E05")])}
        srt = "".join(f"{i+1}\n00:00:{i*5:02},000 --> 00:00:{i*5+3:02},000\n字幕測試\n\n"
                      for i in range(10)).encode()
        self.http.side_effect = [response({"data": [data]}), response(dict(link=LINK)), response(srt)]
        with patch.object(provider, "get_key", return_value=SECRET), TemporaryDirectory() as folder:
            result = finder.fetch(film, folder=Path(folder))
            self.assertEqual(result.provider, "OpenSubtitles.com")
            self.assertIn("字幕测试", result.path.read_text())
            self.assertEqual(finder.fetch(film, folder=Path(folder)).provider, "本地字幕库")
        self.assertEqual(self.http.call_count, 3)
        self.assertNotIn(SECRET, str(self.http.call_args_list[2]))


class Credentials(TestCase):
    def setUp(self):
        self.vault = self.enterContext(patch.object(os_key, "vault")).return_value
        self.verify = self.enterContext(patch.object(os_key, "verify"))
        self.input = self.enterContext(patch.object(os_key, "getpass", return_value=SECRET))
        self.terminal = self.enterContext(patch.object(os_key.sys.stdin, "isatty", return_value=True))
        self.out = self.enterContext(redirect_stdout(io.StringIO()))

    def test_set_only_after_verification_and_remove(self):
        self.vault.get_password.return_value = SECRET
        self.assertEqual(os_key.main([]), 0)
        self.verify.assert_called_once_with(SECRET)
        self.vault.set_password.assert_called_once_with(provider.SERVICE, provider.ACCOUNT, SECRET)
        self.assertEqual(os_key.main(["status"]), 0)
        self.assertEqual(os_key.main(["check"]), 0)
        self.assertEqual(os_key.main(["remove"]), 0)
        self.vault.delete_password.assert_called_once_with(provider.SERVICE, provider.ACCOUNT)
        self.assertNotIn(SECRET, self.out.getvalue())

    def test_cancel_invalid_and_noninteractive_never_overwrite(self):
        self.assertEqual(os_key.main([SECRET]), 1)
        self.terminal.return_value = False
        self.assertEqual(os_key.main([]), 1)
        self.input.assert_not_called()
        self.terminal.return_value = True
        self.verify.side_effect = provider.ProviderError("invalid")
        self.assertEqual(os_key.main([]), 1)
        self.input.return_value = ""
        self.assertEqual(os_key.main([]), 0)
        self.vault.set_password.assert_not_called()
        self.vault.delete_password.assert_not_called()
        self.assertNotIn(SECRET, self.out.getvalue())

    def test_locked_keychain_is_optional(self):
        with patch.object(provider, "vault", side_effect=OSError(SECRET)):
            self.assertEqual(provider.get_key(), "")
