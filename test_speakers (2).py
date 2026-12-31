"""Who is speaking: the guards, the names, and where the name is drawn.

None of these need the diarization engine installed: the turns are made up
here, and the engine is stubbed where it is needed at all.
"""

import os
import tempfile
import unittest
import zipfile
from unittest import mock

from sutur import transcribe as asr
from sutur.diarize import Turn, assign_speakers, speaker_labels
from sutur.subtitles import Cue, build_scripted_events
from sutur.transcribe import Segment, write_srt


class FakeMeasurer:
    """Ten units per character, whatever the face."""

    def width(self, text):
        return len(text) * 10

    def ass_text(self, line, direction="ltr"):
        return line


class FakeChooser:
    def measurer_for(self, text):
        return FakeMeasurer()


def seg(start, end, text="كلام"):
    return Segment(start=start, end=end, text=text)


class AssignTests(unittest.TestCase):
    def test_a_long_segment_takes_the_speaker_who_covers_most_of_it(self):
        turns = [Turn(0.0, 6.0, 0), Turn(6.0, 10.0, 1)]
        self.assertEqual(assign_speakers([seg(0.0, 10.0)], turns), [0])

    def test_a_short_segment_does_not_flip_on_a_small_overlap(self):
        # the previous speaker owns most of the segment; a second voice covers
        # the tail. Two seconds is not a reason to change the name.
        turns = [Turn(0.0, 4.0, 0), Turn(4.0, 4.6, 1), Turn(4.6, 20.0, 0)]
        segments = [seg(0.0, 4.0), seg(4.0, 4.6)]
        self.assertEqual(assign_speakers(segments, turns), [0, 0])

    def test_a_lone_short_run_between_one_voice_is_absorbed(self):
        turns = [Turn(0.0, 2.0, 0), Turn(2.0, 4.0, 1), Turn(4.0, 6.0, 0)]
        segments = [seg(0.0, 2.0), seg(2.0, 4.0), seg(4.0, 6.0)]
        self.assertEqual(assign_speakers(segments, turns), [0, 0, 0])

    def test_a_real_change_is_kept_when_the_segments_are_long(self):
        turns = [Turn(0.0, 8.0, 0), Turn(8.0, 16.0, 1)]
        segments = [seg(0.0, 8.0), seg(8.0, 16.0)]
        self.assertEqual(assign_speakers(segments, turns), [0, 1])

    def test_a_segment_with_no_speech_under_it_takes_its_neighbour(self):
        turns = [Turn(0.0, 5.0, 0), Turn(6.0, 11.0, 1)]
        segments = [seg(0.0, 5.0), seg(5.0, 6.0), seg(6.0, 11.0)]
        self.assertEqual(assign_speakers(segments, turns), [0, 0, 1])

    def test_no_turns_means_no_labels(self):
        self.assertEqual(assign_speakers([seg(0.0, 1.0)], []), [None])

    def test_a_breath_is_not_a_speaker(self):
        turns = [Turn(0.0, 5.0, 0), Turn(2.0, 2.3, 1), Turn(5.0, 10.0, 0)]
        self.assertEqual(assign_speakers([seg(0.0, 10.0)], turns), [0])


class LabelTests(unittest.TestCase):
    def test_numbers_follow_the_order_the_voices_are_heard(self):
        self.assertEqual(
            speaker_labels([3, 7, 3]), {3: "Speaker 1", 7: "Speaker 2"}
        )

    def test_a_name_replaces_a_number_by_the_number_shown(self):
        self.assertEqual(
            speaker_labels([0, 1, 0], {2: "كريم"}), {0: "Speaker 1", 1: "كريم"}
        )

    def test_an_unassigned_segment_does_not_become_a_speaker(self):
        self.assertEqual(speaker_labels([None, None]), {})


class CueTests(unittest.TestCase):
    def test_the_name_is_a_line_of_its_own_in_the_srt(self):
        cues = [Cue(0.0, 1.0, ["مرحبا"], speaker="نورة")]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "out.srt")
            write_srt(cues, path)
            body = open(path, encoding="utf-8").read()
        self.assertIn("1\n00:00:00,000 --> 00:00:01,000\nنورة\nمرحبا\n", body)

    def test_the_name_takes_one_of_the_allowed_lines(self):
        cue = Cue(0.0, 4.0, ["كلام طويل جدا يحتاج الى اكثر من سطر واحد في الشاشة"], speaker="نورة")
        events = build_scripted_events([cue], FakeChooser(), 200, 3)
        self.assertGreater(len(events), 1)
        self.assertEqual(events[0].lines[0], "نورة")
        for event in events:
            self.assertLessEqual(len(event.lines), 3)
        # the name belongs where the turn starts, not on every caption
        for event in events[1:]:
            self.assertNotIn("نورة", event.lines)

    def test_a_one_line_preset_puts_the_name_in_front_of_the_text(self):
        cue = Cue(0.0, 2.0, ["مرحبا"], speaker="نورة")
        events = build_scripted_events([cue], FakeChooser(), 400, 1)
        self.assertEqual(len(events), 1)
        self.assertEqual(len(events[0].lines), 1)
        self.assertTrue(events[0].lines[0].startswith("نورة:"))

    def test_a_cue_without_a_speaker_is_unchanged(self):
        cue = Cue(0.0, 2.0, ["مرحبا"])
        events = build_scripted_events([cue], FakeChooser(), 400, 3)
        self.assertEqual(events[0].lines, ["مرحبا"])

    def test_shifting_a_cue_keeps_its_speaker(self):
        self.assertEqual(Cue(1.0, 2.0, ["x"], speaker="نورة").shifted(1.0).speaker, "نورة")


class TranscribeTests(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.clip = os.path.join(self._folder.name, "clip.mp4")
        with open(self.clip, "wb") as handle:
            handle.write(b"\x00")

    def tearDown(self):
        self._folder.cleanup()

    def test_a_missing_engine_is_reported_before_the_transcription(self):
        engine = mock.Mock()
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            with mock.patch("sutur.diarize.have_engine", return_value=False):
                with self.assertRaises(asr.TranscribeError) as caught:
                    asr.transcribe(self.clip, diarize=True)
        self.assertIn('sutur[diarize]', str(caught.exception))
        # it stopped before spending the transcription
        engine.transcribe.assert_not_called()

    def test_speakers_reach_the_segments_and_the_cues(self):
        class Engine:
            def transcribe(self, path, **kwargs):
                class Info:
                    language = "ar"
                    language_probability = 0.99
                    duration = 12.0

                return (
                    iter(
                        [
                            type("S", (), {"text": "أنا أتكلم", "start": 0.0, "end": 6.0, "words": []})(),
                            type("S", (), {"text": "وأنا أرد", "start": 6.0, "end": 12.0, "words": []})(),
                        ]
                    ),
                    Info(),
                )

        turns = [Turn(0.0, 6.0, 0), Turn(6.0, 12.0, 1)]
        with mock.patch.object(asr, "_load_engine", return_value=Engine()):
            with mock.patch("sutur.diarize.have_engine", return_value=True):
                with mock.patch("sutur.diarize.diarize", return_value=turns):
                    transcript = asr.transcribe(
                        self.clip, diarize=True, speaker_names={2: "كريم"}
                    )
        self.assertEqual(transcript.speakers, ["Speaker 1", "كريم"])
        self.assertEqual(
            [segment.speaker for segment in transcript.segments],
            ["Speaker 1", "كريم"],
        )
        cues = asr.segments_to_cues(transcript, lambda _t: FakeMeasurer(), 600, 3)
        self.assertEqual([cue.speaker for cue in cues], ["Speaker 1", "كريم"])


class DocxTests(unittest.TestCase):
    def test_the_name_is_a_bold_prefix_in_the_word_file(self):
        from sutur.docx import write_docx

        cues = [Cue(0.0, 1.0, ["مرحبا"], speaker="نورة")]
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "out.docx")
            write_docx(cues, path)
            with zipfile.ZipFile(path) as archive:
                document = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("<w:b/>", document)
        self.assertIn("نورة: ", document)
        self.assertIn("مرحبا", document)


if __name__ == "__main__":
    unittest.main()


class ParserTests(unittest.TestCase):
    def test_transcribe_carries_what_the_ass_writer_needs(self):
        # --ass goes through the same style code as build, so the parser has to
        # carry the style options; without them the write fails at the end of a
        # long transcription
        from sutur.cli import build_parser

        args = build_parser().parse_args(
            ["transcribe", "v.mp4", "-o", "o.srt", "--ass", "o.ass", "--diarize",
             "--speakers", "2", "--speaker-name", "1=نورة"]
        )
        for name in ("color", "outline_color", "no_bold", "ass", "diarize", "speakers", "speaker_name"):
            self.assertTrue(hasattr(args, name), name)
        self.assertEqual(args.speaker_name, ["1=نورة"])

    def test_speaker_names_are_read_as_numbers(self):
        from sutur.cli import _speaker_names

        self.assertEqual(_speaker_names(["1=نورة", "2=كريم"]), {1: "نورة", 2: "كريم"})
        with self.assertRaises(SystemExit):
            _speaker_names(["نورة"])
