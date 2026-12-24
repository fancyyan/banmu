"""Synthetic English dictation and two independently shifted SRT clocks."""
from unittest import TestCase

import speech_timing as timing
from test_movie_timing import stamp


LINE = "I can't believe the captain hid three emeralds beneath the wooden bridge"
OTHER = "Yesterday the gardener finally repaired our broken fountain"


def start(i):
    return 55000 + i*28500 + (i*2577) % 12017


def track(chinese=False, shift=0, *, edit=lambda i: 0, replace=None):
    lines = {21: "<i>[softly] " + LINE + ".</i>", 78: OTHER}
    lines.update(replace or {})
    result = []
    for i in range(120):
        t = start(i) + shift + edit(i)
        line = "一段对白" if chinese else lines.get(i, f"The guest in room {i}.")
        result.append(f"{i+1}\n{stamp(t)} --> {stamp(t+4200)}\n{line}\n\n")
    return "".join(result).encode()


def reference(**kw):
    return dict(lang="eng", subtitleFileName="Example.BluRay.srt"), track(**kw)


def estimate(samples, zh=None, refs=None):
    return timing.estimate(track(True) if zh is None else zh,
                           [reference()] if refs is None else refs, 3600, samples)


class SpeechTiming(TestCase):
    def test_absolute_signed_offsets_no_platform_label(self):
        for correction in (-120000, -18123, 0, 7200, 120000):
            result = estimate([(start(21)-correction, LINE)])
            self.assertEqual(result, timing.Evidence(correction, 12))

    def test_errors_tags_case_and_mid_cue(self):
        words = "I CAN’T believe that captain hid emeralds beneath the wooden bridge!"
        self.assertEqual(estimate([(start(21), words)]), timing.Evidence(0, 10))
        words = "captain hid three emeralds beneath the wooden bridge"
        self.assertEqual(estimate([(start(21)+1400, words)]), timing.Evidence(0, 8))
        words = "he won't believe the captain hid three emeralds beneath the wooden bridge"
        self.assertEqual(estimate([(start(21), words)]), timing.Evidence(0, 10))

    def test_cross_cue_speech(self):
        lines = {21: "CAPTAIN: I can't believe the captain hid",
                 22: "three emeralds beneath the wooden bridge."}
        edit = lambda i: start(21)+4320-start(22) if i == 22 else 0
        samples = [(start(21), LINE)]
        self.assertEqual(estimate(samples, track(True, edit=edit),
                                  [reference(replace=lines, edit=edit)]), timing.Evidence(0, 12))
        self.assertIsNone(estimate(samples, refs=[reference(replace=lines)]))

    def test_separate_release_and_phone_clocks(self):
        samples = [(start(21)-5000, LINE), (start(78)-5600, OTHER)]
        result = estimate(samples, track(True, 14000, edit=lambda i: (i%3-1)*40),
                          [reference(shift=-7400)])
        self.assertEqual(result, timing.Evidence(19300, 20))

    def test_inconsistent_controls_and_out_of_bounds(self):
        self.assertIsNone(estimate([(start(21), LINE), (start(78)+3800, OTHER)]))
        self.assertIsNone(estimate([(start(21)+120001, LINE)]))
        self.assertIsNone(estimate([(start(21), LINE), (start(78), "plane train boat suit box")]))

    def test_ambiguous_repeated_or_weak_dialogue(self):
        for other in (LINE, LINE.replace("wooden", "iron")):
            self.assertIsNone(estimate([(start(21), LINE)], refs=[reference(replace={24: other})]))
        for text in ("hello", "I can't believe", "emeralds bridge three captain beneath believe wooden"):
            self.assertIsNone(estimate([(start(21), text)]))
        common = "you know what I am going to do now"
        self.assertIsNone(estimate([(start(21), common)], refs=[reference(replace={21: common})]))

    def test_ambiguous_cue_schedule(self):
        def regular(i):
            return -((i*2577) % 12017)
        self.assertIsNone(estimate([(start(21)+regular(21), LINE)], track(True, edit=regular),
                                   [reference(edit=regular)]))

    def test_cut_changes_and_conflicting_tracks(self):
        samples = [(start(21), LINE)]
        for edit in (lambda i: i*60, lambda i: 2500 if i == 21 else 0,
                     lambda i: 5400 if 52 <= i < 64 else 0,
                     lambda i: 3000 if i >= 80 else 0):
            self.assertIsNone(estimate(samples, track(True, edit=edit)))
        self.assertIsNone(estimate(samples, refs=[reference(), reference(replace={21: OTHER, 22: LINE})]))

    def test_no_skipping_a_word_across_long_silence(self):
        dialogue = timing._dialogue(track(replace={20: "yesterday", 21: LINE}))
        self.assertIsNone(timing._locate(dialogue, timing._words("yesterday " + LINE)))
        self.assertIsNone(timing.estimate(track(True), [reference()], 3600,
                                          [(start(21), LINE)], elapsed_ms=1000))

    def test_reject_untrusted_inputs(self):
        for samples in (None, [], [()], [(True, LINE)], [(10, None)], [(10, LINE*32)],
                        [(start(21), LINE)]*13, [(3600000, LINE)], [(-1, LINE)]):
            self.assertIsNone(estimate(samples))
        samples = [(start(21), LINE)]
        for refs in ([], [None], [(None, None)], [(dict(lang="zho"), track())],
                     [reference()]*13, [(reference()[0], b"\xff")]):
            self.assertIsNone(estimate(samples, refs=refs))
        for chinese in (b"", b"\0", b"a"*4194305, track()):
            self.assertIsNone(estimate(samples, zh=chinese))
        for duration in (None, False, 3600.0, 2000, 9000):
            self.assertIsNone(timing.estimate(track(True), [reference()], duration, samples))
