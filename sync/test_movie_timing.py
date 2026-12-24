"""Local synthetic movie clocks. No providers, media, accounts or files."""
import unittest

import movie_timing as timing


def stamp(ms):
    seconds, ms = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    return f"{minutes//60:02}:{minutes%60:02}:{seconds:02},{ms:03}"


def srt(shift=0, *, chinese=False, edit=lambda i: 0, count=120, repeated=False, grid=False):
    rows = []
    for i in range(count):
        start = 35000 + i*29000 + shift + edit(i)
        if not grid:
            start += (i*2577) % 12017
        line = "一段对白" if chinese else f"<i>The guest in room {i if not repeated else 0}.</i>"
        rows.append(f"{i+1}\n{stamp(start)} --> {stamp(start+1900)}\n{line}\n\n")
    return "".join(rows).encode()


def ref(tag, shift=0, **options):
    return (dict(lang="eng", subtitleFileName=f"Test.2030.{tag}.srt"),
            srt(shift, **options))


class MovieTiming(unittest.TestCase):
    def test_tags(self):
        for tag in ("HMAX", "HBO.Max", "HBOMax", "MAX.WEB-DL", "1080p.Max.WEBRip"):
            self.assertTrue(timing.is_target(ref(tag)[0]), tag)
        for title in ("Meet.Max", "Max.Payne", "Mad.Max.WEB-DL", "Maxwell", "MAX",
                      "HBO.MAX.trailer", "HMAX.Forced", "HMAX.s01e05", "HMAX.BluRay",
                      "HMAX.www.test.com", "HMAXplus", "HMAX.SAMPLE", "IMAX.WEB"):
            self.assertFalse(timing.is_target(dict(lang="eng", subtitleFileName=title+".srt")), title)
        self.assertFalse(timing.is_target(dict(ref("WEB")[0], source="HMAX")))
        self.assertFalse(timing.is_target(dict(ref("HMAX")[0], lang="zho")))
        self.assertTrue(timing.max_release({"movieReleaseName": "Example.S02E05.MAX"}))
        self.assertTrue(timing.max_release({"releaseFormat": "HBO Max"}))
        self.assertTrue(timing.max_release({"releaseFormat": "MAX WEB-DL"}))

    def test_engine_offset_in_both_directions_and_zero(self):
        refs = [ref("BluRay", -20000), ref("HMAX"), ref("AMZN", 12540)]
        for offset in (0, -20000, 12540):
            result = timing.estimate(srt(offset, chinese=True), refs, 3600)
            self.assertEqual(result, timing.Evidence(offset, 120))
        self.assertEqual(timing.estimate(srt(chinese=True), [ref("HMAX", 20000), ref("WEB")],
                                         3600).offset_ms, -20000)

    def test_jitter_and_some_extra_chinese_lines(self):
        refs = [ref("HBO.Max", 20000), ref("WEB", edit=lambda i: (i%3-1)*70)]
        zh = srt(chinese=True, edit=lambda i: 1050 if i%9 == 0 else 0)
        self.assertEqual(timing.estimate(zh, refs, 3600).offset_ms, -20000)

    def test_missing_or_conflicting_english_evidence(self):
        zh = srt(chinese=True)
        for refs in ([ref("HMAX")], [ref("DVD"), ref("WEB")],
                     [ref("HMAX"), ref("HBO.Max", 5000), ref("WEB")],
                     [ref("HMAX"), ref("DVD", repeated=True)],
                     [ref("HMAX"), ref("DVD", count=40)],
                     [ref("HMAX"), ref("DVD", edit=lambda i: i*30)],
                     [ref("HMAX"), ref("DVD", edit=lambda i: 4000 if i>=100 else 0)],
                     [ref("HMAX"), ref("WEB", 121000)]):
            self.assertIsNone(timing.estimate(zh, refs, 3600))

    def test_mixed_or_ambiguous_chinese_clock(self):
        refs = [ref("HMAX"), ref("WEB", 7000)]
        for zh in (srt(chinese=True, edit=lambda i: 7000 if i>=90 else 0),
                   srt(chinese=True, edit=lambda i: 7000 if 55<=i<65 else 0),
                   srt(chinese=True, edit=lambda i: i*35),
                   srt(chinese=True, count=45), srt(chinese=True, shift=3500), srt()):
            self.assertIsNone(timing.estimate(zh, refs, 3600))
        refs = [ref("HMAX", grid=True), ref("WEB", 29000, grid=True)]
        self.assertIsNone(timing.estimate(srt(chinese=True, grid=True), refs, 3600))

    def test_duration_and_input_bounds(self):
        good = [ref("HMAX"), ref("WEB", 10000)]
        zh = srt(chinese=True)
        for duration in (2500, 4500, 0, False, None, 3600.0):
            self.assertIsNone(timing.estimate(zh, good, duration))
        for bad in (b"\0", b"\xff", b"", b"X"*4194305, 123, zh+b"\n1\ninvalid"):
            self.assertIsNone(timing.estimate(bad, good, 3600))
        for bad in (None, [None]*2, good*7, [(None, zh), good[0]], [(dict(), None), good[0]]):
            self.assertIsNone(timing.estimate(zh, bad, 3600))


if __name__ == "__main__":
    unittest.main()
