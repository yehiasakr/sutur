"""Transcription: real timings kept, lines re-broken by the caption engine.

The engine is stubbed here, so these run without faster-whisper installed.
One end-to-end test uses a real engine and a real clip when
``SUTUR_ASR_AUDIO`` names one; it skips otherwise.
"""

import os
import tempfile
import unittest
import zipfile
from unittest import mock

from sutur import transcribe as asr
from sutur.subtitles import Cue, build_scripted_events, parse_srt
from sutur.transcribe import Segment, Turn, assign_speakers, speaker_labels, write_srt

WORDS = [
    ("في", 0.0, 0.4),
    ("الشهر", 0.4, 0.9),
    ("الأول", 0.9, 1.3),
    ("من", 1.3, 1.5),
    ("الحرب", 1.5, 2.0),
    ("فقد", 2.0, 2.4),
    ("الاقتصاد", 2.4, 3.0),
    ("المصري", 3.0, 3.5),
]


class FakeWord:
    def __init__(self, word, start, end):
        self.word = word
        self.start = start
        self.end = end


class FakeSegment:
    def __init__(self, text, start, end, words=None):
        self.text = text
        self.start = start
        self.end = end
        self.words = words


class FakeInfo:
    language = "ar"
    language_probability = 0.98
    duration = 3.5


class FakeEngine:
    def __init__(self, segments, info=None):
        self._segments = segments
        self._info = info or FakeInfo()

    def transcribe(self, path, **kwargs):
        self.called_with = kwargs
        return iter(self._segments), self._info


class FakeMeasurer:
    """Ten units per character, whatever the face."""

    def width(self, text):
        return len(text) * 10


def measurer(_text):
    return FakeMeasurer()


def _temp_clip(folder):
    path = os.path.join(folder, "clip.mp4")
    with open(path, "wb") as handle:
        handle.write(b"\x00")
    return path


class TranscribeTests(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.clip = _temp_clip(self._folder.name)

    def tearDown(self):
        self._folder.cleanup()

    def test_segments_keep_the_engine_timings(self):
        engine = FakeEngine(
            [
                FakeSegment(
                    "في الشهر الأول من الحرب",
                    0.0,
                    2.0,
                    [FakeWord(w, s, e) for w, s, e in WORDS[:5]],
                )
            ]
        )
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            transcript = asr.transcribe(self.clip, model="base")
        self.assertEqual(transcript.language, "ar")
        self.assertAlmostEqual(transcript.language_probability, 0.98)
        cues = asr.segments_to_cues(transcript, measurer, 600, 2)
        self.assertTrue(cues)
        self.assertAlmostEqual(cues[0].start, 0.0)
        self.assertAlmostEqual(cues[-1].end, 2.0)
        # every cue starts and ends on a time the engine measured
        allowed = {0.0, 2.0} | {s for _, s, _ in WORDS[:5]} | {e for _, _, e in WORDS[:5]}
        for cue in cues:
            self.assertIn(round(cue.start, 3), {round(a, 3) for a in allowed})
            self.assertIn(round(cue.end, 3), {round(a, 3) for a in allowed})

    def test_a_long_segment_is_split_only_at_measured_word_starts(self):
        text = " ".join(w for w, _, _ in WORDS)
        engine = FakeEngine(
            [FakeSegment(text, 0.0, 3.5, [FakeWord(w, s, e) for w, s, e in WORDS])]
        )
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            transcript = asr.transcribe(self.clip)
        cues = asr.segments_to_cues(transcript, measurer, 150, 1)
        self.assertGreater(len(cues), 1)
        starts = {s for _, s, _ in WORDS} | {0.0}
        ends = {e for _, _, e in WORDS} | {3.5}
        for cue in cues:
            self.assertIn(round(cue.start, 3), {round(x, 3) for x in starts})
            self.assertIn(round(cue.end, 3), {round(x, 3) for x in ends})
        # cues run forward without overlapping
        for earlier, later in zip(cues, cues[1:]):
            self.assertAlmostEqual(earlier.end, later.start)

    def test_word_times_of_the_wrong_length_are_not_used(self):
        # one word object for eight words: nothing lines up, so the segment
        # stays one cue rather than getting invented times
        engine = FakeEngine(
            [
                FakeSegment(
                    " ".join(w for w, _, _ in WORDS),
                    0.0,
                    3.5,
                    [FakeWord("في", 0.0, 0.4)],
                )
            ]
        )
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            transcript = asr.transcribe(self.clip)
        cues = asr.segments_to_cues(transcript, measurer, 300, 2)
        self.assertEqual(len(cues), 1)
        self.assertAlmostEqual(cues[0].start, 0.0)
        self.assertAlmostEqual(cues[0].end, 3.5)

    def test_language_is_passed_through_and_the_default_model_is_small(self):
        engine = FakeEngine([])
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            asr.transcribe(self.clip, language="ar", beam_size=1)
        self.assertEqual(engine.called_with["language"], "ar")
        self.assertEqual(engine.called_with["beam_size"], 1)
        self.assertIn(asr.DEFAULT_MODEL, asr.MODEL_SIZES)
        # small is the default because base is unusable on real Arabic audio
        self.assertEqual(asr.DEFAULT_MODEL, "small")
        self.assertEqual(asr.FALLBACK_MODEL, "medium")

    def test_a_missing_engine_names_the_install_command(self):
        with mock.patch.dict("sys.modules", {"faster_whisper": None}):
            with self.assertRaises(asr.TranscribeError) as caught:
                asr._load_engine("base")
        message = str(caught.exception)
        self.assertIn(asr.INSTALL_HINT, message)
        self.assertNotIn("Traceback", message)

    def test_empty_engine_output_gives_no_cues(self):
        engine = FakeEngine([])
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            transcript = asr.transcribe(self.clip)
        self.assertEqual(asr.segments_to_cues(transcript, measurer, 600, 2), [])


class WriteTests(unittest.TestCase):
    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.clip = _temp_clip(self._folder.name)
        engine = FakeEngine(
            [FakeSegment("في الشهر الأول من الحرب فقد الاقتصاد المصري", 0.0, 3.5,
                         [FakeWord(w, s, e) for w, s, e in WORDS])]
        )
        with mock.patch.object(asr, "_load_engine", return_value=engine):
            self.transcript = asr.transcribe(self.clip)
        self.cues = asr.segments_to_cues(self.transcript, measurer, 300, 2)
        self.dir = self._folder.name

    def tearDown(self):
        self._folder.cleanup()

    def test_srt_uses_milliseconds_and_parses_back(self):
        path = os.path.join(self.dir, "out.srt")
        asr.write_srt(self.cues, path)
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertRegex(text, r"\d\d:\d\d:\d\d,\d\d\d --> \d\d:\d\d:\d\d,\d\d\d")
        back = parse_srt(text)
        self.assertEqual(len(back), len(self.cues))
        for original, parsed in zip(self.cues, back):
            self.assertAlmostEqual(original.start, parsed.start, places=3)
            self.assertAlmostEqual(original.end, parsed.end, places=3)
            self.assertEqual(original.text, parsed.text)

    def test_docx_is_a_heading_and_a_table_of_cues(self):
        from sutur.docx import write_docx

        path = os.path.join(self.dir, "out.docx")
        write_docx(
            self.cues,
            path,
            title="interview.mp4",
            language="Arabic (ar)",
            date="16 December 2026",
            right_to_left=True,
        )
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            document = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("[Content_Types].xml", names)
        self.assertIn("word/document.xml", names)
        # a heading with the file, the language and the date
        self.assertIn("interview.mp4", document)
        self.assertIn("Arabic (ar)", document)
        self.assertIn("16 December 2026", document)
        # one table, a header row and one row per cue
        self.assertEqual(document.count("<w:tbl>"), 1)
        self.assertEqual(document.count("<w:tr>"), len(self.cues) + 1)
        self.assertIn("Timecode", document)
        self.assertIn("00:00:00.00 - 00:00:03.50", document)
        self.assertIn('<w:rtl w:val="0"/>', document)
        # two columns, the text in the second
        self.assertIn('<w:gridCol w:w="3700"/>', document)
        self.assertIn("<w:bidi/>", document)
        for cue in self.cues:
            self.assertIn(cue.lines[0], document)
        # the filename is not a line of body text before the table
        self.assertLess(document.index("interview.mp4"), document.index("<w:tbl>"))

    def test_docx_carries_a_translation_in_a_third_column(self):
        from sutur.docx import write_docx

        path = os.path.join(self.dir, "both.docx")
        translated = [["In the first month of the war"] for _ in self.cues]
        write_docx(
            self.cues,
            path,
            title="interview.mp4",
            language="Arabic (ar)",
            target_language="English (en)",
            translations=translated,
            date="16 December 2026",
        )
        with zipfile.ZipFile(path) as archive:
            document = archive.read("word/document.xml").decode("utf-8")
        self.assertEqual(document.count('<w:gridCol w:w="3150"/>'), 2)
        self.assertEqual(document.count("<w:tc>"), 3 * (len(self.cues) + 1))
        self.assertIn("English (en)", document)
        self.assertIn("In the first month of the war", document)

    def test_one_translation_per_cue_is_enforced(self):
        from sutur.docx import write_docx

        with self.assertRaises(ValueError):
            write_docx(self.cues, os.path.join(self.dir, "bad.docx"), translations=[])

    def test_the_same_transcript_writes_the_same_bytes(self):
        from sutur.docx import write_docx

        first = os.path.join(self.dir, "a.docx")
        second = os.path.join(self.dir, "b.docx")
        for path in (first, second):
            write_docx(self.cues, path, title="clip.mp4", date="16 December 2026")
        with open(first, "rb") as one, open(second, "rb") as two:
            self.assertEqual(one.read(), two.read())


class CliTests(unittest.TestCase):
    def test_missing_engine_exits_with_the_install_command(self):
        from sutur import cli

        with tempfile.TemporaryDirectory() as folder:
            clip = os.path.join(folder, "clip.mp4")
            with open(clip, "wb") as handle:
                handle.write(b"\x00")
            out = os.path.join(folder, "out.srt")
            with mock.patch.object(
                cli, "transcribe", side_effect=asr.TranscribeError(asr.INSTALL_HINT)
            ):
                with mock.patch("sys.stderr") as stderr:
                    code = cli.main(["transcribe", clip, "-o", out])
                    written = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertEqual(code, 5)
        self.assertIn("pip install", written)

    def test_a_real_clip_transcribes_end_to_end(self):
        clip = os.environ.get("SUTUR_ASR_AUDIO")
        if not clip or not os.path.exists(clip) or not asr.have_engine():
            self.skipTest("set SUTUR_ASR_AUDIO to a clip and install the extra to run this")
        from sutur import cli

        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "out.srt")
            code = cli.main(["transcribe", clip, "-o", out, "--model", "tiny"])
            self.assertEqual(code, 0)
            with open(out, encoding="utf-8") as handle:
                cues = parse_srt(handle.read())
        self.assertTrue(cues)
        self.assertTrue(all(cue.end > cue.start for cue in cues))


class FallbackTests(unittest.TestCase):
    """A real recording must not leave someone with an empty subtitle file."""

    def setUp(self):
        self._folder = tempfile.TemporaryDirectory()
        self.clip = _temp_clip(self._folder.name)

    def tearDown(self):
        self._folder.cleanup()

    def _segment(self):
        return FakeSegment("نص", 0.0, 1.0, [FakeWord("نص", 0.0, 1.0)])

    def test_an_empty_result_on_loud_audio_falls_back_to_the_larger_model(self):
        asked = []

        def load(model):
            asked.append(model)
            if model == asr.DEFAULT_MODEL:
                return FakeEngine([])
            return FakeEngine([self._segment()])

        messages = []
        with mock.patch.object(asr, "_load_engine", side_effect=load), \
             mock.patch.object(asr, "_has_audio_signal", return_value=True):
            transcript = asr.transcribe(self.clip, on_progress=messages.append)
        self.assertEqual(asked, [asr.DEFAULT_MODEL, asr.FALLBACK_MODEL])
        self.assertEqual(transcript.model, asr.FALLBACK_MODEL)
        self.assertEqual(len(transcript.segments), 1)
        self.assertTrue(any("no speech" in message for message in messages))
        notes = [message for message in messages if isinstance(message, str)]
        self.assertTrue(any("no speech" in note for note in notes))
        # the download is named before it happens, with its size
        self.assertTrue(any(asr.MODEL_SIZES[asr.FALLBACK_MODEL] in note for note in notes))

    def test_a_real_result_does_not_fall_back(self):
        asked = []

        def load(model):
            asked.append(model)
            return FakeEngine([self._segment()])

        with mock.patch.object(asr, "_load_engine", side_effect=load), \
             mock.patch.object(asr, "_has_audio_signal", return_value=True):
            transcript = asr.transcribe(self.clip)
        self.assertEqual(asked, [asr.DEFAULT_MODEL])
        self.assertEqual(transcript.model, asr.DEFAULT_MODEL)

    def test_a_silent_file_does_not_fall_back(self):
        asked = []

        def load(model):
            asked.append(model)
            return FakeEngine([])

        with mock.patch.object(asr, "_load_engine", side_effect=load), \
             mock.patch.object(asr, "_has_audio_signal", return_value=False):
            transcript = asr.transcribe(self.clip)
        self.assertEqual(asked, [asr.DEFAULT_MODEL])
        self.assertEqual(transcript.segments, [])

    def test_the_fallback_can_be_turned_off(self):
        asked = []

        def load(model):
            asked.append(model)
            return FakeEngine([])

        with mock.patch.object(asr, "_load_engine", side_effect=load), \
             mock.patch.object(asr, "_has_audio_signal", return_value=True):
            asr.transcribe(self.clip, allow_fallback=False)
        self.assertEqual(asked, [asr.DEFAULT_MODEL])


class MemoryTests(unittest.TestCase):
    def test_a_model_that_cannot_fit_says_so_and_names_the_smaller_one(self):
        with tempfile.TemporaryDirectory() as folder:
            clip = _temp_clip(folder)
            with mock.patch.object(asr, "_load_engine", side_effect=asr.TranscribeError(
                asr._memory_message("medium")
            )):
                with self.assertRaises(asr.TranscribeError) as caught:
                    asr.transcribe(clip)
        message = str(caught.exception)
        self.assertIn("more memory than this computer has", message)
        self.assertIn("--model small", message)
        self.assertNotIn("Traceback", message)

    def test_a_memory_failure_is_recognised_and_a_plain_error_is_not(self):
        self.assertTrue(asr._looks_like_memory_failure(RuntimeError("out of memory")))
        self.assertTrue(asr._looks_like_memory_failure(RuntimeError("std::bad_alloc")))
        self.assertFalse(asr._looks_like_memory_failure(RuntimeError("no such file")))

    def test_the_engine_load_turns_a_memory_error_into_that_message(self):
        class Boom(Exception):
            pass

        # a stand-in for the engine, so this runs on a machine without the
        # transcribe extra: the failure being tested is ours, not theirs
        fake_engine = mock.Mock()
        fake_engine.WhisperModel.side_effect = Boom("insufficient memory")
        with mock.patch.dict("sys.modules", {"faster_whisper": fake_engine}):
            with self.assertRaises(asr.TranscribeError) as caught:
                asr._load_engine("large-v3")
        self.assertIn("more memory than this computer has", str(caught.exception))


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# Who is speaking
#
# None of these need the diarization engine installed: the turns are made up
# here, and the engine is stubbed where it is needed at all.
# ---------------------------------------------------------------------------

class SpeakerMeasurer:
    """Ten units per character, whatever the face."""

    def width(self, text):
        return len(text) * 10

    def ass_text(self, line, direction="ltr"):
        return line


class SpeakerChooser:
    def measurer_for(self, text):
        return SpeakerMeasurer()


def speaker_seg(start, end, text="كلام"):
    return Segment(start=start, end=end, text=text)


class AssignTests(unittest.TestCase):
    def test_a_long_segment_takes_the_speaker_who_covers_most_of_it(self):
        turns = [Turn(0.0, 6.0, 0), Turn(6.0, 10.0, 1)]
        self.assertEqual(assign_speakers([speaker_seg(0.0, 10.0)], turns), [0])

    def test_a_short_segment_does_not_flip_on_a_small_overlap(self):
        # the previous speaker owns most of the segment; a second voice covers
        # the tail. Two seconds is not a reason to change the name.
        turns = [Turn(0.0, 4.0, 0), Turn(4.0, 4.6, 1), Turn(4.6, 20.0, 0)]
        segments = [speaker_seg(0.0, 4.0), speaker_seg(4.0, 4.6)]
        self.assertEqual(assign_speakers(segments, turns), [0, 0])

    def test_a_lone_short_run_between_one_voice_is_absorbed(self):
        turns = [Turn(0.0, 2.0, 0), Turn(2.0, 4.0, 1), Turn(4.0, 6.0, 0)]
        segments = [speaker_seg(0.0, 2.0), speaker_seg(2.0, 4.0), speaker_seg(4.0, 6.0)]
        self.assertEqual(assign_speakers(segments, turns), [0, 0, 0])

    def test_a_real_change_is_kept_when_the_segments_are_long(self):
        turns = [Turn(0.0, 8.0, 0), Turn(8.0, 16.0, 1)]
        segments = [speaker_seg(0.0, 8.0), speaker_seg(8.0, 16.0)]
        self.assertEqual(assign_speakers(segments, turns), [0, 1])

    def test_a_segment_with_no_speech_under_it_takes_its_neighbour(self):
        turns = [Turn(0.0, 5.0, 0), Turn(6.0, 11.0, 1)]
        segments = [speaker_seg(0.0, 5.0), speaker_seg(5.0, 6.0), speaker_seg(6.0, 11.0)]
        self.assertEqual(assign_speakers(segments, turns), [0, 0, 1])

    def test_no_turns_means_no_labels(self):
        self.assertEqual(assign_speakers([speaker_seg(0.0, 1.0)], []), [None])

    def test_a_breath_is_not_a_speaker(self):
        turns = [Turn(0.0, 5.0, 0), Turn(2.0, 2.3, 1), Turn(5.0, 10.0, 0)]
        self.assertEqual(assign_speakers([speaker_seg(0.0, 10.0)], turns), [0])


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
        events = build_scripted_events([cue], SpeakerChooser(), 200, 3)
        self.assertGreater(len(events), 1)
        self.assertEqual(events[0].lines[0], "نورة")
        for event in events:
            self.assertLessEqual(len(event.lines), 3)
        # the name belongs where the turn starts, not on every caption
        for event in events[1:]:
            self.assertNotIn("نورة", event.lines)

    def test_a_one_line_preset_puts_the_name_in_front_of_the_text(self):
        cue = Cue(0.0, 2.0, ["مرحبا"], speaker="نورة")
        events = build_scripted_events([cue], SpeakerChooser(), 400, 1)
        self.assertEqual(len(events), 1)
        self.assertEqual(len(events[0].lines), 1)
        self.assertTrue(events[0].lines[0].startswith("نورة:"))

    def test_a_cue_without_a_speaker_is_unchanged(self):
        cue = Cue(0.0, 2.0, ["مرحبا"])
        events = build_scripted_events([cue], SpeakerChooser(), 400, 3)
        self.assertEqual(events[0].lines, ["مرحبا"])

    def test_shifting_a_cue_keeps_its_speaker(self):
        self.assertEqual(Cue(1.0, 2.0, ["x"], speaker="نورة").shifted(1.0).speaker, "نورة")


class SpeakerTranscribeTests(unittest.TestCase):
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
            with mock.patch("sutur.transcribe.have_diarizer", return_value=False):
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
            with mock.patch("sutur.transcribe.have_diarizer", return_value=True):
                with mock.patch("sutur.transcribe.diarize_audio", return_value=turns):
                    transcript = asr.transcribe(
                        self.clip, diarize=True, speaker_names={2: "كريم"}
                    )
        self.assertEqual(transcript.speakers, ["Speaker 1", "كريم"])
        self.assertEqual(
            [segment.speaker for segment in transcript.segments],
            ["Speaker 1", "كريم"],
        )
        cues = asr.segments_to_cues(transcript, lambda _t: SpeakerMeasurer(), 600, 3)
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
