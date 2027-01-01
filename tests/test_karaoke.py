"""Word by word: timing, placement, and the line that must not move.

The unit tests need no font and no ffmpeg. The render test burns the caption
twice and compares the ink, which is the only check that matters: libass lays
the line out itself, so the promise that the highlight cannot shift it is a
promise about pixels.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from sutur import karaoke
from sutur.ass import AssDocument, Style
from sutur.presets import get_preset
from sutur.subtitles import CaptionEvent

from .helpers import estimate_measurer, exact_measurer, have_ffmpeg

try:  # the align extra brings numpy; without it these two tests cannot build logits
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except Exception:  # pragma: no cover - depends on the environment
    HAVE_NUMPY = False

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

ARABIC = "الحرب غيّرت الاقتصاد المصري"
ENGLISH = "the war changed the economy"


def caption(text, start=0.0, end=3.0, direction="rtl", measurer=None):
    measurer = measurer or estimate_measurer()
    return CaptionEvent(start, end, [text], direction=direction, measurer=measurer)


class ProportionalTiming(unittest.TestCase):
    def test_one_word_per_token(self):
        measurer = estimate_measurer()
        tokens = ENGLISH.split()
        words = karaoke.proportional(tokens, measurer, 0.0, 3.0)
        self.assertEqual([word.text for word in words], tokens)

    def test_the_caption_span_is_covered_exactly(self):
        measurer = estimate_measurer()
        words = karaoke.proportional(ARABIC.split(), measurer, 1.5, 6.5)
        self.assertAlmostEqual(words[0].start, 1.5, places=6)
        self.assertAlmostEqual(words[-1].end, 6.5, places=6)
        for before, after in zip(words, words[1:]):
            self.assertAlmostEqual(before.end, after.start, places=6)
        self.assertEqual([word.start for word in words], sorted((w.start for w in words)))

    def test_a_long_word_is_lit_longer_than_a_short_one(self):
        measurer = estimate_measurer()
        words = karaoke.proportional(["و", "الاقتصاد"], measurer, 0.0, 4.0)
        self.assertGreater(words[1].duration, words[0].duration)

    def test_every_word_is_held_for_the_minimum_when_it_fits(self):
        measurer = estimate_measurer()
        words = karaoke.proportional(["a", "b", "c"], measurer, 0.0, 3.0)
        for word in words:
            self.assertGreaterEqual(word.duration, karaoke.MIN_WORD_SECONDS - 1e-9)


class Segments(unittest.TestCase):
    def setUp(self):
        self.measurer = estimate_measurer()
        self.caption = caption(ARABIC, 0.0, 2.0, "rtl", self.measurer)
        self.tokens = ARABIC.split()
        self.timings = karaoke.proportional(self.tokens, self.measurer, 0.0, 2.0)

    def test_word_style_lights_one_word_at_a_time(self):
        spans = karaoke.segments(self.caption, self.timings, style="word")
        lit = [span[2] for span in spans]
        self.assertEqual(lit, [(0,), (1,), (2,), (3,)])

    def test_fill_style_keeps_every_spoken_word_lit(self):
        spans = karaoke.segments(self.caption, self.timings, style="fill")
        self.assertEqual([span[2] for span in spans], [(0,), (0, 1), (0, 1, 2), (0, 1, 2, 3)])

    def test_the_gap_before_the_first_word_is_covered_unlit(self):
        timings = [karaoke.Word("a", 0.5, 0.9)]
        spans = karaoke.segments(self.caption, timings, style="word")
        self.assertEqual(spans[0][0], 0.0)
        self.assertAlmostEqual(spans[0][1], 0.5)
        self.assertEqual(spans[0][2], ())

    def test_an_unknown_style_is_refused(self):
        with self.assertRaises(ValueError):
            karaoke.segments(self.caption, self.timings, style="sweep")


class WordFiles(unittest.TestCase):
    def write(self, data):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(data, handle)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_a_bare_list(self):
        path = self.write([{"word": "a", "start": 0, "end": 0.5}])
        self.assertEqual(karaoke.load_words(path), [karaoke.Word("a", 0.0, 0.5)])

    def test_whispers_own_output(self):
        path = self.write({"words": [{"word": "a", "start": 0, "end": 0.5, "probability": 0.9}]})
        self.assertEqual(len(karaoke.load_words(path)), 1)

    def test_whispers_segmented_output(self):
        path = self.write({"segments": [{"words": [{"word": "a", "start": 0, "end": 0.4}]},
                                        {"words": [{"word": "b", "start": 0.4, "end": 0.9}]}]})
        self.assertEqual([word.text for word in karaoke.load_words(path)], ["a", "b"])

    def test_an_entry_without_times_is_refused(self):
        path = self.write([{"word": "a"}])
        with self.assertRaises(karaoke.WordTimingError):
            karaoke.load_words(path)

    def test_an_entry_that_ends_before_it_starts_is_refused(self):
        path = self.write([{"word": "a", "start": 2, "end": 1}])
        with self.assertRaises(karaoke.WordTimingError):
            karaoke.load_words(path)

    def test_a_file_with_no_words_is_refused(self):
        path = self.write({"words": []})
        with self.assertRaises(karaoke.WordTimingError):
            karaoke.load_words(path)


class Alignment(unittest.TestCase):
    def test_words_inside_the_caption_are_taken(self):
        words = [karaoke.Word(t, 0.1 * i, 0.1 * i + 0.1) for i, t in enumerate(ENGLISH.split())]
        tokens = ENGLISH.split()
        aligned = karaoke.align(words, tokens, 0.0, 3.0)
        self.assertIsNotNone(aligned)
        self.assertEqual([word.text for word in aligned], tokens)

    def test_a_caption_that_does_not_match_gets_nothing(self):
        words = [karaoke.Word(t, 0.1 * i, 0.1 * i + 0.1) for i, t in enumerate(ENGLISH.split())]
        self.assertIsNone(karaoke.align(words, ["other", "words"], 0.0, 3.0))

    def test_punctuation_does_not_break_the_match(self):
        words = [karaoke.Word("economy,", 0.3, 0.6)]
        self.assertIsNotNone(karaoke.align(words, ["economy"], 0.0, 3.0))


class Geometry(unittest.TestCase):
    def test_words_are_placed_left_to_right_in_latin(self):
        measurer = estimate_measurer()
        geometry = karaoke.Geometry(width=1080, height=1920, margin_l=84, margin_r=148)
        tokens = ENGLISH.split()
        boxes = karaoke.word_boxes(measurer, ENGLISH, tokens, geometry, direction="ltr")
        self.assertEqual([box[0] for box in boxes], sorted((box[0] for box in boxes)))
        left = karaoke.line_left(measurer, ENGLISH, geometry)
        self.assertAlmostEqual(boxes[0][0], left, places=6)

    def test_the_first_arabic_word_sits_at_the_right_end(self):
        measurer = estimate_measurer()
        geometry = karaoke.Geometry(width=1080, height=1920, margin_l=84, margin_r=148)
        tokens = ARABIC.split()
        boxes = karaoke.word_boxes(measurer, ARABIC, tokens, geometry, direction="rtl")
        right = karaoke.line_left(measurer, ARABIC, geometry) + measurer.width(ARABIC)
        self.assertAlmostEqual(boxes[0][1], right, places=6)
        self.assertEqual([box[1] for box in boxes], sorted((box[1] for box in boxes), reverse=True))

    def test_the_boxes_span_the_line(self):
        measurer = estimate_measurer()
        geometry = karaoke.Geometry(width=1080, height=1920, margin_l=84, margin_r=148)
        boxes = karaoke.word_boxes(measurer, ARABIC, ARABIC.split(), geometry, direction="rtl")
        width = boxes[0][1] - boxes[-1][0]
        self.assertAlmostEqual(width, measurer.width(ARABIC), places=6)


class OneLineCaptions(unittest.TestCase):
    def test_a_caption_that_fits_stays_one_caption(self):
        measurer = estimate_measurer()
        pieces = karaoke.single_line(caption(ENGLISH, 0.0, 3.0, "ltr", measurer), 900)
        self.assertEqual(len(pieces), 1)
        self.assertEqual(pieces[0].lines, [ENGLISH])

    def test_a_long_caption_is_cut_into_one_line_each(self):
        measurer = exact_measurer_or_skip()
        text = " ".join(["كلمة"] * 40)
        pieces = karaoke.single_line(caption(text, 0.0, 6.0, "rtl", measurer), 400)
        self.assertGreater(len(pieces), 1)
        for piece in pieces:
            self.assertEqual(len(piece.lines), 1)
        self.assertAlmostEqual(pieces[0].start, 0.0, places=6)
        self.assertAlmostEqual(pieces[-1].end, 6.0, places=6)
        for before, after in zip(pieces, pieces[1:]):
            self.assertAlmostEqual(before.end, after.start, places=6)


def exact_measurer_or_skip():
    """A measurer that can draw Arabic, or a skip for machines without a font."""
    try:
        return exact_measurer(64, text=ARABIC)
    except unittest.SkipTest:
        raise


def black_video(path, seconds=4.0, size="1080x1920"):
    """A black clip, so that ink is ink and not the frame's own colour."""
    subprocess.run(
        [shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "error",
         "-y", "-f", "lavfi", "-i", "color=c=black:s=%s:d=%s" % (size, seconds),
         "-r", "30", "-pix_fmt", "yuv420p", path],
        check=True, capture_output=True,
    )
    return path


def _ink(path):
    image = Image.open(path).convert("RGB")
    width, height = image.size
    pixels = image.load()
    ink = []
    for y in range(0, height, 2):
        for x in range(0, width, 2):
            if sum(pixels[x, y]) > 60:
                ink.append((x, y))
    return ink, pixels


@unittest.skipUnless(have_ffmpeg() and Image is not None, "needs ffmpeg and Pillow")
class RenderTest(unittest.TestCase):
    """Burn two frames and check that only the colour moved."""

    def render(self, document, video, at):
        with tempfile.TemporaryDirectory() as tmp:
            ass_path = os.path.join(tmp, "k.ass")
            png_path = os.path.join(tmp, "frame.png")
            document.write(ass_path)
            subprocess.run(
                [shutil.which("ffmpeg") or "ffmpeg", "-hide_banner", "-loglevel", "error",
                 "-y", "-i", video, "-ss", "%.2f" % at, "-vf", "ass=%s" % ass_path,
                 "-frames:v", "1", png_path],
                check=True, capture_output=True,
            )
            return _ink(png_path)

    def test_the_lit_word_moves_and_the_line_does_not(self):
        measurer = exact_measurer(64, text=ARABIC)
        preset = get_preset("reels")
        event = caption(ARABIC, 0.0, 4.0, "rtl", measurer)
        tokens = karaoke.flat_tokens(event.lines)
        timings = karaoke.proportional(tokens, measurer, 0.0, 4.0)
        geometry = karaoke.Geometry(
            width=preset.width, height=preset.height,
            margin_l=preset.margin_left, margin_r=preset.margin_right,
            alignment=2, padding=preset.outline + preset.shadow + 2,
        )
        style = Style(
            font_name=measurer.face.family, font_size=measurer.ass_font_size,
            bold=True, outline=preset.outline, shadow=preset.shadow,
            alignment=2, margin_l=preset.margin_left, margin_r=preset.margin_right,
            margin_v=preset.margin_bottom,
        )
        document = AssDocument(width=preset.width, height=preset.height, style=style)
        document.add_lines(0.0, 4.0, [measurer.ass_text(ARABIC, direction="rtl")],
                           formatter=lambda line: line)
        for start, end, text in karaoke.events(event, timings, style="word",
                                               geometry=geometry):
            document.add_lines(start, end, [text], formatter=lambda line: line, layer=1)

        with tempfile.TemporaryDirectory() as tmp:
            video = black_video(os.path.join(tmp, "clip.mp4"))
            first, first_pixels = self.render(document, video, 0.1)
            last, last_pixels = self.render(document, video, 3.9)

        self.assertTrue(first)
        boxes = [tuple(p for p in (min(x for x, _ in ink), min(y for _, y in ink),
                                   max(x for x, _ in ink), max(y for _, y in ink)))
                 for ink in (first, last)]
        self.assertEqual(boxes[0], boxes[1], "the line moved between two lit words")

        def red_span(ink, pixels):
            red = [x for x, y in ink if pixels[x, y][0] > 120 and pixels[x, y][1] < 110]
            return (min(red), max(red)) if red else None

        first_red = red_span(first, first_pixels)
        last_red = red_span(last, last_pixels)
        self.assertIsNotNone(first_red, "no lit word in the first frame")
        self.assertIsNotNone(last_red, "no lit word in the last frame")
        self.assertGreater(first_red[0], last_red[1], "the lit word did not move right to left")
        # The first word of a right-to-left line is the rightmost one.
        right = max(x for x, _ in first)
        self.assertGreater(first_red[1], right - 5)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class ForcedAlignmentTests(unittest.TestCase):
    """The Viterbi pass and the word grouping, without the model.

    The logits here are made by hand: a high probability for one class over a
    known range of frames, so the correct path is known before the aligner
    looks at it.
    """

    def _logits(self, plan, frames=20, classes=5):
        """``plan`` is [(first_frame, last_frame, class), ...], all else blank."""
        import numpy

        out = numpy.full((frames, classes), -12.0, dtype="float32")
        out[:, 4] = 0.0                      # the blank
        for first, last, klass in plan:
            out[first:last, klass] = 6.0
            out[first:last, 4] = -12.0
        return out

    @unittest.skipUnless(HAVE_NUMPY, "needs numpy from the align extra")
    def test_the_path_finds_where_each_letter_was_said(self):
        from sutur.karaoke import _viterbi

        # two letters: class 1 over frames 2-6, class 2 over frames 10-16
        logits = self._logits([(2, 6, 1), (10, 16, 2)])
        found = _viterbi(logits, [1, 2], blank=4)
        self.assertEqual(len(found), 2)
        self.assertTrue(2 <= found[0] < 6, found)
        self.assertTrue(10 <= found[1] < 16, found)
        self.assertLess(found[0], found[1])

    @unittest.skipUnless(HAVE_NUMPY, "needs numpy from the align extra")
    def test_a_doubled_letter_needs_a_blank_between_it(self):
        from sutur.karaoke import _viterbi

        # class 1 twice, with a blank stretch between the two bursts
        logits = self._logits([(2, 5, 1), (9, 12, 1)])
        found = _viterbi(logits, [1, 1], blank=4)
        self.assertTrue(2 <= found[0] < 5, found)
        self.assertTrue(9 <= found[1] < 12, found)

    def test_words_split_on_the_separator(self):
        from sutur.karaoke import _aligner_tokens

        vocab = {"|": 0, "ا": 1, "ب": 2, "ت": 3}
        ids, starts = _aligner_tokens("اب ت اب", vocab)
        self.assertEqual(ids, [1, 2, 0, 3, 0, 1, 2])
        self.assertEqual(starts, [(0, 0), (1, 3), (2, 5)])

    def test_a_letter_the_model_does_not_know_is_skipped(self):
        from sutur.karaoke import _aligner_tokens

        vocab = {"|": 0, "ا": 1}
        ids, starts = _aligner_tokens("اX ا", vocab)
        self.assertEqual(ids, [1, 0, 1])
        self.assertEqual(starts, [(0, 0), (1, 2)])

    def test_an_install_hint_is_offered_when_the_engine_is_missing(self):
        import sutur.karaoke as karaoke

        with mock.patch.object(karaoke, "have_aligner", return_value=False):
            with self.assertRaises(karaoke.AlignError) as caught:
                karaoke.align_words("x.wav", "كلام")
        self.assertIn("sutur[align]", str(caught.exception))
