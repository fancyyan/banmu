import unittest

from subtitles import max_release, prepare, ranked


def row(name="samplefilm.web-dl.srt", lang="zho", **fields):
    return dict(lang=lang, subtitleFileName=name, **fields)


def sample(text="第{}次测试", count=20, encoding="utf-8"):
    chunks = []
    for i in range(count):
        t = i * 5
        start = f"00:{t // 60:02}:{t % 60:02}"
        end = f"00:{t // 60:02}:{t % 60 + 3:02}"
        chunks.append(f"{i + 1}\r\n{start},010 --> {end},800\r\n{text.replace('{}',str(i))}")
    return "\r\n\r\n".join(chunks).encode(encoding)


class SubtitleTests(unittest.TestCase):
    def test_max_release_requires_a_distribution_label(self):
        for candidate in (row("Film.HMAX.srt"), row(movieReleaseName="Film.HBO Max"),
                          row(releaseFormat="1080p MAX WEB-DL"), row("Show.S02E05.MAX.srt"),
                          row("Film.2031.MAX.WEBRip.srt")):
            self.assertTrue(max_release(candidate), candidate)
        for candidate in (row("Mad.Max.WEB-DL.srt"), row("Max.2031.WEB-DL.srt"),
                          row("Mad.Max.srt", releaseFormat="WEB"), row("Film.IMAX.srt"),
                          row(source="HMAX"), row(movieReleaseName=["HMAX"])):
            self.assertFalse(max_release(candidate), candidate)

    def test_rank_masters_and_languages(self):
        hmax = row("film.HMAX.WEB-DL.srt")
        dual = row("film.HBO.Max.WEB-DL.srt", "zhe")
        web = row()
        disc = row("film.bluray.srt", season=0, episode=0)
        tw = row("film.MAX.WEB-DL.srt", "zht")
        hk = row("film.hmax.srt", "zhc")
        got = ranked([disc, hk, tw, web, dual, hmax])
        self.assertEqual(got, [hmax, dual, web, disc, tw, hk])
        self.assertIs(got[0], hmax)

    def test_movie_episode_isolation(self):
        good = row("a.S01E02.srt", season="1", episode="2")
        hidden = row("a.srt", movieReleaseName="a.S01.E02")
        mislabeled = row("a.s02e02.srt", season=1, episode=2)
        rows = [good, hidden, mislabeled, row(season=1, episode=3), row()]
        self.assertEqual(ranked(rows), [row()])
        self.assertEqual(ranked(rows, 1, 2), [good, hidden])
        self.assertEqual(ranked(rows, 1), [])

    def test_single_episode_only(self):
        match=row("Series.S01E02-1080p.srt",season=0,episode=0)
        bad=[row("Series.S01E02"+tag+".srt",season=1,episode=2)
             for tag in ("E03","-E03","-03","&03","-S01E03")]
        bad += [row("Series.srt",season=0,episode=0),row("Series.S01E03.srt",season=0,episode=0)]
        self.assertEqual(ranked([match]+bad,1,2),[match])

    def test_skip_bad_rows(self):
        self.assertEqual(ranked([None, {}, row(lang="eng"), row("x.zip"),
                                 row("x.forced.srt"), row("x.ass"), row(format="vtt"),
                                 row(season="bad"), row(lang=[]) ]), [])

    def test_clean_bilingual(self):
        data = sample(r"{\an7}<i>這是測試</i><br>Example {}", encoding="utf-8-sig")
        out = prepare(data, row(lang="zhe"), 100).decode()
        self.assertEqual(out.count("这是测试"), 20)
        self.assertNotIn("Example", out)
        self.assertNotIn("<", out)
        self.assertTrue(out.startswith("1\n00:00:00,010 --> 00:00:03,800\n"))
        self.assertTrue(out.endswith("这是测试\n\n"))

    def test_encodings(self):
        for enc in ("utf-16", "gb18030", "big5"):
            with self.subTest(enc=enc):
                out = prepare(sample("實驗字幕", encoding=enc), row(SubEncoding=enc))
                self.assertIn("实验字幕", out.decode("utf-8"))

    def test_strip_spam_no_hidden_unicode(self):
        data = sample("中\u202e文:{}").replace("中\u202e文:0".encode(),
                                                "扫码访问 https://example.test".encode())
        out = prepare(data, row()).decode()
        self.assertNotIn("example", out)
        self.assertNotIn("\u202e", out)
        self.assertEqual(out.count("中文:"), 19)

    def test_reject_invalid_bytes_and_wrong_language(self):
        for data in (b"", b"PK\x03\x04", b"<html>", b"\x00\xff", b"x" * 4194305,
                     sample("no chinese"), sample("关注微信公众号"), sample("伪造<script>"),
                     sample("汉字&#x3c;iframe>"), sample(count=4), sample("文"*250),
                     sample().replace(b",010", b",010 ---->")):
            with self.assertRaises(ValueError):
                prepare(data, row())

    def test_duration_guard(self):
        data = sample()
        self.assertTrue(prepare(data, row(), 110))
        for seconds in (30, 3000):
            with self.assertRaises(ValueError):
                prepare(data, row(), seconds)


if __name__ == "__main__":
    unittest.main()
