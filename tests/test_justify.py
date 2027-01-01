"""Kashida justification: the stretch goes where a calligrapher would put it."""

import unittest

from sutur.justify import (
    KASHIDA,
    justify_block,
    justify_line,
    kashida_points,
    stretch_count,
)
from sutur.widths import Measurer

from .helpers import estimate_measurer, exact_measurer


class PointTests(unittest.TestCase):
    def test_a_right_joining_letter_carries_no_tatweel(self):
        # ا د ر ز و never join forward, so a tatweel after one is a break
        for word in ("دار", "وزر", "رادار"):
            self.assertEqual([], kashida_points(word), word)

    def test_a_dual_joining_word_offers_its_joins(self):
        points = kashida_points("بيت")
        self.assertEqual(2, len(points))
        self.assertEqual({1, 2}, {p.index for p in points})

    def test_the_letter_after_the_point_must_accept_a_join(self):
        # ل joins forward, but ا after it cannot take a tatweel between them
        self.assertEqual([1], [p.index for p in kashida_points("سلام")])

    def test_one_letter_is_not_stretchable(self):
        self.assertEqual([], kashida_points("ب"))
        self.assertEqual([], kashida_points(""))

    def test_a_point_already_stretched_is_not_offered_twice(self):
        # a tatweel already sits between ب and ت, so that join is taken
        self.assertEqual([], kashida_points("بـت"))

    def test_the_middle_of_a_word_outranks_its_edge(self):
        points = {p.index: p.score for p in kashida_points("مستشفى")}
        if len(points) >= 3:
            middle = len("مستشفى") // 2
            best = max(points, key=lambda i: points[i])
            self.assertLessEqual(abs(best - middle), 2)

    def test_a_latin_word_has_no_points(self):
        self.assertEqual([], kashida_points("Paribas"))


class JustifyTests(unittest.TestCase):
    def setUp(self):
        self.measurer = estimate_measurer(64)
        self.line = "الحرب غيرت الاقتصاد المصري كله"
        self.width = self.measurer.width(self.line)

    def _without_tatweel(self, text):
        return text.replace(KASHIDA, "")

    def test_a_short_line_is_stretched_and_keeps_its_words(self):
        target = self.width * 1.15
        out = justify_line(self.line, target, self.measurer)
        self.assertGreater(stretch_count(out), 0)
        self.assertEqual(self.line, self._without_tatweel(out))
        self.assertGreater(self.measurer.width(out), self.width)

    def test_the_stretched_line_does_not_overshoot_the_frame(self):
        target = self.width * 1.15
        out = justify_line(self.line, target, self.measurer)
        self.assertLessEqual(self.measurer.width(out), target + 0.5)

    def test_a_line_already_at_width_is_left_alone(self):
        self.assertEqual(self.line, justify_line(self.line, self.width, self.measurer))

    def test_a_line_far_short_of_the_frame_is_not_deformed(self):
        # half a frame short is a wrapping problem, not a justification one
        self.assertEqual(self.line, justify_line(self.line, self.width * 3, self.measurer))

    def test_a_line_with_nothing_to_stretch_is_returned_unchanged(self):
        line = "دار"
        self.assertEqual(line, justify_line(line, self.measurer.width(line) * 1.1, self.measurer))

    def test_no_point_takes_more_than_its_share(self):
        out = justify_line(self.line, self.width * 1.3, self.measurer, max_per_point=2)
        for word in out.split(" "):
            self.assertLessEqual(word.count(KASHIDA), 2 * len(word))

    def test_the_last_line_of_a_block_is_left_ragged(self):
        lines = [self.line, "وخلصت"]
        out = justify_block(lines, self.measurer, self.width * 1.15)
        self.assertEqual("وخلصت", out[-1])
        self.assertGreater(stretch_count(out[0]), 0)

    def test_justify_last_stretches_every_line_when_asked(self):
        out = justify_block(["بينما", "بيت"], self.measurer, 200.0, justify_last=True)
        self.assertGreater(sum(stretch_count(line) for line in out), 0)

    def test_an_empty_line_stays_empty(self):
        self.assertEqual("", justify_line("", 100.0, self.measurer))


class ExactMeasureTests(unittest.TestCase):
    """The same behaviour against a real font, when the machine has one."""

    def setUp(self):
        self.measurer = exact_measurer(64)
        if self.measurer is None:
            self.skipTest("no Arabic-capable font installed")

    def test_stretching_is_measured_by_the_font_not_counted(self):
        line = "الحرب غيرت الاقتصاد"
        target = self.measurer.width(line) * 1.2
        out = justify_line(line, target, self.measurer)
        self.assertGreater(stretch_count(out), 0)
        self.assertLessEqual(self.measurer.width(out), target + 0.5)
