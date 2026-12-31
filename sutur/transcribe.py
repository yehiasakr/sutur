"""Turn speech into captions, locally, with Whisper.

The point of this module is that the timings are Whisper's. A transcription
that is re-timed to fit a preset is not a transcription any more: the caption
drifts away from the mouth on screen and the drift grows over a long clip. So
nothing here spreads a duration out. Each segment keeps the start and end
Whisper gave it, and a segment that needs more lines than the preset allows is
cut at the start of one of its own words, which is a time Whisper measured.

The engine is `faster-whisper`, which runs the same Whisper models through
CTranslate2 on the CPU, quantised to int8. It is an optional extra: nothing
else in sutur imports it, and when it is missing the error says how to install
it instead of raising an ImportError out of the middle of a caption run.

Nothing here talks to a paid service and nothing needs an account or a key. The
model is downloaded once, from the Hugging Face hub, and kept in the usual
Hugging Face cache (or in ``SUTUR_MODEL_DIR`` when that is set).
"""

from __future__ import annotations

import os
import subprocess
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Sequence

from .subtitles import Cue

__all__ = [
    "TranscribeError",
    "Segment",
    "Word",
    "Transcript",
    "transcribe",
    "segments_to_cues",
    "MODEL_SIZES",
    "DEFAULT_MODEL",
    "INSTALL_HINT",
    "LANGUAGE_NAMES",
    "language_name",
    "have_engine",
    "DiarizeError",
    "Turn",
    "DIARIZE_INSTALL_HINT",
    "DIARIZE_MODEL_SIZES",
    "SAMPLE_RATE",
    "assign_speakers",
    "diarize_audio",
    "diarize_model_dir",
    "have_diarizer",
    "speaker_labels",
]

#: What the models cost to download, in round numbers, so the README and the
#: CLI can say it before anyone starts a download on a metered connection.
MODEL_SIZES = {
    "tiny": "75 MB",
    "base": "145 MB",
    "small": "484 MB",
    "medium": "1.5 GB",
    "large-v3": "3.1 GB",
    "large-v3-turbo": "1.6 GB",
}

#: The model a laptop finishes a ten-minute clip with. Measured on one CPU
#: core: 9.6 s of Arabic in 1.5 s with this model, about six times faster than
#: real time, so ten minutes is under two minutes of compute.
DEFAULT_MODEL = "small"

INSTALL_HINT = 'pip install "sutur[transcribe]"'

LANGUAGE_NAMES = {
    "ar": "Arabic", "en": "English", "fr": "French", "de": "German",
    "es": "Spanish", "he": "Hebrew", "ru": "Russian", "tr": "Turkish",
    "it": "Italian", "pt": "Portuguese", "hi": "Hindi", "fa": "Persian",
    "ur": "Urdu", "zh": "Chinese", "ja": "Japanese", "el": "Greek",
    "nl": "Dutch", "pl": "Polish", "uk": "Ukrainian", "id": "Indonesian",
}


def language_name(code: str) -> str:
    """``ar`` becomes ``Arabic``; an unknown code comes back as it is."""
    code = (code or "").strip()
    name = LANGUAGE_NAMES.get(code.lower())
    return "%s (%s)" % (name, code) if name else code


class TranscribeError(RuntimeError):
    """The transcription engine is missing, or could not run."""


def have_engine() -> bool:
    """True when the optional transcription engine is installed."""
    try:
        import faster_whisper  # noqa: F401
    except Exception:  # pragma: no cover - depends on the machine
        return False
    return True


_MEMORY_WORDS = ("out of memory", "insufficient memory", "bad_alloc", "cannot allocate",
                 "not enough memory", "memory allocation", "std::bad_alloc", "killed")

SMALLER_MODEL = {"medium": "small", "large-v3": "small", "large": "small", "base": "tiny"}


def _looks_like_memory_failure(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(word in text for word in _MEMORY_WORDS)


def _memory_message(model: str) -> str:
    """What to say when the model will not fit in this machine's memory."""
    smaller = SMALLER_MODEL.get(model, "base")
    return (
        "the %s model needs more memory than this computer has, so it could not "
        "be loaded. Try the smaller %s model (about %s): sutur transcribe FILE "
        "-o OUT.srt --model %s"
        % (model, smaller, MODEL_SIZES.get(smaller, "a smaller download"), smaller)
    )


def _load_engine(model: str):
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # pragma: no cover - depends on the machine
        raise TranscribeError(
            "transcription needs the optional engine, which is not installed: "
            "%s. It is the only extra sutur has, it runs Whisper locally on the "
            "CPU, and nothing else in sutur needs it." % INSTALL_HINT
        ) from exc
    directory = os.environ.get("SUTUR_MODEL_DIR") or None
    try:
        return WhisperModel(
            model,
            device="cpu",
            compute_type="int8",
            download_root=directory,
        )
    except Exception as exc:
        if _looks_like_memory_failure(exc):
            raise TranscribeError(_memory_message(model)) from exc
        raise TranscribeError(
            "could not load the Whisper model %r: %s. The first run downloads "
            "it (%s for %s) and keeps it in the Hugging Face cache; pass "
            "--model tiny for a smaller one." % (model, exc, MODEL_SIZES.get(model, "?"), model)
        ) from exc


@dataclass
class Word:
    """One word Whisper timed."""

    start: float
    end: float
    text: str


@dataclass
class Segment:
    """One stretch of speech Whisper timed, with the words inside it."""

    start: float
    end: float
    text: str
    words: List[Word] = field(default_factory=list)
    #: Who is speaking, when diarization was asked for: "Speaker 1", or the
    #: name that was given for that voice. None on a plain transcription.
    speaker: Optional[str] = None


@dataclass
class Transcript:
    """What the engine heard, before any caption work."""

    segments: List[Segment] = field(default_factory=list)
    language: Optional[str] = None
    language_probability: float = 0.0
    duration: float = 0.0
    model: str = DEFAULT_MODEL
    #: The voices found, in the order they first speak. Empty without
    #: diarization.
    speakers: List[str] = field(default_factory=list)

    def text(self) -> str:
        return " ".join(segment.text.strip() for segment in self.segments).strip()


FALLBACK_MODEL = "medium"


def _has_audio_signal(path: str) -> bool:
    """Is there sound in the file at all?

    A model that returns nothing on a silent file is right; one that returns
    nothing on a loud file has failed. This asks ffmpeg for the mean volume, so
    the difference can be told without guessing.
    """
    import subprocess

    try:
        completed = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", path, "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True,
            text=True,
        )
    except Exception:
        return True  # cannot tell, so do not claim the file is silent
    for line in completed.stderr.splitlines():
        if "mean_volume:" in line:
            try:
                level = float(line.split("mean_volume:")[1].split("dB")[0].strip())
            except ValueError:
                return True
            return level > -50.0
    return True


def _candidate_languages(engine, path) -> List[str]:
    """The languages worth trying when detection itself is unsure.

    Whisper's own detection comes first; when it is not confident, the next two
    guesses are tried too, and the attempt that produces the most text wins.
    This only ever runs on a file that has already produced nothing.
    """
    try:
        from faster_whisper.audio import decode_audio

        audio = decode_audio(path, sampling_rate=16000)
        detected, probability, ranked = engine.detect_language(audio)
    except Exception:
        return []
    if probability >= 0.5:
        return [detected]
    return [code for code, _score in ranked[:3]] or [detected]


def _collect(engine, path, language, beam_size, vad_filter, on_progress, word_timestamps=True, model=""):
    """Run one engine over the file and collect its segments."""
    try:
        segments, info = engine.transcribe(
            path,
            language=language or None,
            beam_size=beam_size,
            word_timestamps=word_timestamps,
            vad_filter=vad_filter,
        )
    except Exception as exc:  # pragma: no cover - depends on the machine
        if _looks_like_memory_failure(exc):
            raise TranscribeError(_memory_message(model)) from exc
        raise TranscribeError("transcription failed: %s" % exc) from exc

    collected: List[Segment] = []
    for segment in segments:
        words = [
            Word(start=float(word.start), end=float(word.end), text=word.word)
            for word in (segment.words or [])
        ]
        collected.append(
            Segment(
                start=float(segment.start),
                end=float(segment.end),
                text=segment.text.strip(),
                words=words,
            )
        )
        if on_progress is not None:
            on_progress(segment)
    return collected, info


def transcribe(
    path: str,
    model: str = DEFAULT_MODEL,
    language: Optional[str] = None,
    beam_size: int = 1,
    on_progress=None,
    allow_fallback: bool = True,
    diarize: bool = False,
    num_speakers: Optional[int] = None,
    speaker_names: Optional[dict] = None,
) -> Transcript:
    """Transcribe an audio or video file on this machine.

    ``language=None`` lets Whisper detect it, which is the default. Passing a
    language code (``ar``, ``en``, ``fr``) skips the detection step and is
    faster and steadier on a short clip.

    ffmpeg does the decoding, so any container ffmpeg reads works: mp4, mov,
    mkv, wav, mp3.

    If the default model finds nothing at all in a file that clearly has sound
    in it, the next model up is downloaded once and the file retried, because a
    person holding a real recording should not be left with an empty subtitle
    file and a flag to discover. ``allow_fallback=False`` turns that off.

    ``diarize=True`` also works out who is speaking, with the optional
    ``sutur[diarize]`` extra, and puts a speaker on every segment. The
    timings stay Whisper's: the diarization decides the name, never the cut.
    ``num_speakers`` tells the engine how many voices to expect, and
    ``speaker_names`` renames them, as ``{0: "نورة"}``.
    """
    if not os.path.exists(path):
        raise TranscribeError("no such file: %s" % path)
    if diarize:
        _require_diarizer()
    used = model
    engine = _load_engine(model)
    collected, info = _collect(
        engine, path, language, beam_size, True, on_progress, model=model
    )

    if (
        not collected
        and allow_fallback
        and model == DEFAULT_MODEL
        and _has_audio_signal(path)
    ):
        if on_progress is not None:
            on_progress(
                "the %s model found no speech in %s, though the file has sound. "
                "Downloading the %s model once (about %s) and trying again"
                % (model, os.path.basename(path), FALLBACK_MODEL,
                   MODEL_SIZES.get(FALLBACK_MODEL, "a gigabyte"))
            )
        used = FALLBACK_MODEL
        engine = _load_engine(FALLBACK_MODEL)
        # word timestamps are the strictest setting and the one that returns
        # nothing on hard audio, so the retry does without them
        candidates = [language] if language else _candidate_languages(engine, path)
        best: List[Segment] = []
        best_info = info
        for candidate in candidates or [None]:
            collected, info = _collect(
                engine, path, candidate, beam_size, False, on_progress,
                word_timestamps=False, model=used,
            )
            if sum(len(segment.text) for segment in collected) > sum(
                len(segment.text) for segment in best
            ):
                best, best_info = collected, info
            if best:
                break
        collected, info = best, best_info

    speakers: List[str] = []
    if diarize:
        speakers = _label_speakers(
            path, collected, num_speakers, speaker_names, on_progress
        )

    return Transcript(
        segments=collected,
        language=getattr(info, "language", None),
        language_probability=float(getattr(info, "language_probability", 0.0) or 0.0),
        duration=float(getattr(info, "duration", 0.0) or 0.0),
        model=used,
        speakers=speakers,
    )


def _require_diarizer() -> None:
    """Stop now, not after a long file, when the extra is not installed."""
    if not have_diarizer():
        raise TranscribeError(
            "speaker labels need the optional diarization engine, which is not "
            "installed: %s. Nothing else in sutur needs it, and the "
            "transcription itself does not either." % DIARIZE_INSTALL_HINT
        )


def _label_speakers(
    path: str,
    segments: List[Segment],
    num_speakers: Optional[int],
    speaker_names: Optional[dict],
    on_progress=None,
) -> List[str]:
    """Put a speaker on every segment, in place, and name the voices found.

    The engine is checked before it is used rather than after, so a missing
    extra is reported in the first second instead of after a long file has
    been transcribed.
    """
    if on_progress is not None:
        on_progress("working out who is speaking in %s" % os.path.basename(path))
    try:
        turns = diarize_audio(
            path, num_speakers=num_speakers, on_progress=on_progress
        )
    except DiarizeError as exc:
        raise TranscribeError(str(exc)) from exc
    assigned = assign_speakers(segments, turns)
    labels = speaker_labels(assigned, speaker_names)
    for segment, index in zip(segments, assigned):
        segment.speaker = labels.get(index) if index is not None else None
    ordered: List[str] = []
    for index in assigned:
        name = labels.get(index) if index is not None else None
        if name and name not in ordered:
            ordered.append(name)
    return ordered


def _word_times(segment: Segment, tokens: Sequence[str]) -> List[Optional[float]]:
    """The start time of each of ``tokens``, matched against Whisper's words.

    The tokens are the words of the wrapped lines, in order, so the i-th token
    is the i-th word Whisper timed. Where the two disagree - Whisper sometimes
    splits a hyphenated word, and punctuation is attached differently - the
    match falls back to None rather than to a guessed time.
    """
    if not segment.words or len(segment.words) != len(tokens):
        return [None] * len(tokens)
    return [word.start for word in segment.words]


def segments_to_cues(
    transcript: Transcript,
    measurer_for,
    max_width: float,
    max_lines: int = 3,
) -> List[Cue]:
    """Wrap each segment, keeping Whisper's timings.

    ``measurer_for`` is called with each segment's text and returns the
    measurer for it, exactly as the rest of sutur does, so a transcribed clip
    in Arabic, English and French gets the right face per caption.

    A segment that fits in ``max_lines`` becomes one cue with the segment's own
    start and end. A segment that needs more is cut into consecutive cues at
    the start of a word Whisper timed; when there are no word times to cut on,
    the segment stays one cue rather than being given invented timings.
    """
    from .breaks import normalize, tokenize, wrap_report

    cues: List[Cue] = []
    for segment in transcript.segments:
        text = normalize(segment.text)
        if not text:
            continue
        measurer = measurer_for(text)
        lines = wrap_report(text, measurer, max_width).lines
        if not lines:
            continue
        if len(lines) <= max_lines:
            cues.append(Cue(segment.start, segment.end, lines, speaker=segment.speaker))
            continue

        tokens = tokenize(text, glue_latin=None)
        times = _word_times(segment, tokens)
        chunks: List[List[str]] = []
        for start in range(0, len(lines), max_lines):
            chunks.append(lines[start:start + max_lines])
        if times and len(chunks) > 1:
            # the start of the first word of every chunk after the first, which
            # is a time Whisper measured rather than one we worked out
            cuts: List[float] = []
            consumed = 0
            usable = True
            for chunk in chunks[:-1]:
                consumed += sum(len(line.split(" ")) for line in chunk)
                if consumed >= len(times):
                    usable = False
                    break
                cuts.append(times[consumed])
            if usable and len(cuts) == len(chunks) - 1:
                clock = segment.start
                for index, chunk in enumerate(chunks):
                    end = cuts[index] if index < len(cuts) else segment.end
                    cues.append(
                        Cue(clock, max(end, clock + 0.2), chunk, speaker=segment.speaker)
                    )
                    clock = end
                continue
        # no usable word times: one cue, all the lines, the real duration
        cues.append(Cue(segment.start, segment.end, lines, speaker=segment.speaker))
    return cues


def write_srt(cues: Iterable[Cue], path: str) -> str:
    """Write cues as an SRT file, with their lines as they were wrapped."""
    blocks = []
    for index, cue in enumerate(cues, 1):
        lines = ([cue.speaker] if cue.speaker else []) + list(cue.lines)
        body = "\n".join(lines)
        blocks.append("%d\n%s --> %s\n%s\n" % (index, _srt_time(cue.start), _srt_time(cue.end), body))
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(blocks))
    return path


def _srt_time(seconds: float) -> str:
    """``HH:MM:SS,mmm``, the millisecond form SRT players expect."""
    millis = int(round(max(0.0, seconds) * 1000))
    hours, rest = divmod(millis, 3600000)
    minutes, rest = divmod(rest, 60000)
    secs, ms = divmod(rest, 1000)
    return "%02d:%02d:%02d,%03d" % (hours, minutes, secs, ms)


# ---------------------------------------------------------------------------
# Who is speaking
#
# An interview has two voices and a transcript that does not say which one is
# talking is only half a transcript. This section runs two small ONNX models -
# one that finds where the speech is and where the voice changes, one that
# turns a stretch of speech into a voice fingerprint - and groups the
# stretches by speaker. Both come from the sherpa-onnx releases and are
# downloaded once, to the same place as sutur's translation models.
#
# The engine is `sherpa-onnx`, which is Apache-2.0 and runs on the CPU through
# onnxruntime. It is an optional extra: nothing else in sutur imports it, and
# when it is missing the error says how to install it. It lives here rather
# than in a module of its own because it answers the same question this module
# answers - who said what, and when - and the segment timings it decorates are
# this module's own.
#
# What it does *not* do is decide where a caption breaks. Diarization says
# "this stretch is speaker 2"; :func:`assign_speakers` gives each Whisper
# segment the speaker who overlaps it most, so the segment keeps the timing
# Whisper measured. A voice that changes inside a two-second segment is not a
# caption boundary, and treating it as one would move the text off the mouth.
# ---------------------------------------------------------------------------

DIARIZE_INSTALL_HINT = 'pip install "sutur[diarize]"'

#: Everything the engine works at, in Hz.
SAMPLE_RATE = 16000

#: What the models cost to download, so the CLI can say it before anyone
#: starts a download on a metered connection.
DIARIZE_MODEL_SIZES = {"segmentation": "6.9 MB", "embedding": "39.6 MB"}

_SEGMENTATION_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
)
_EMBEDDING_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/"
    "3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx"
)

#: A segment shorter than this is not split across speakers, however the
#: diarization cuts it. Two voices inside five seconds is usually one voice
#: with a pause, and a caption that changes name mid-sentence reads as a
#: mistake.
MIN_SEGMENT_SECONDS = 5.0

#: A diarization turn shorter than this is ignored when assigning, for the
#: same reason: it is more often a breath than a second speaker.
MIN_TURN_SECONDS = 0.6


class DiarizeError(RuntimeError):
    """The diarization engine is missing, or could not run."""


@dataclass
class Turn:
    """One stretch of one voice, as the diarization engine heard it."""

    start: float
    end: float
    speaker: int

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def have_diarizer() -> bool:
    """Is the optional engine installed here?"""
    try:
        import sherpa_onnx  # noqa: F401
    except Exception:
        return False
    return True


def diarize_model_dir() -> str:
    """Where the two models live once downloaded."""
    root = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return os.path.join(root, "sutur", "models", "diarize")


def _say(on_progress: Optional[Callable[[str], None]], message: str) -> None:
    if on_progress is not None:
        on_progress(message)


def _fetch(url: str, destination: str, label: str, on_progress=None) -> str:
    """Download ``url`` to ``destination``, saying so before it starts."""
    if os.path.exists(destination) and os.path.getsize(destination) > 0:
        return destination
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    _say(
        on_progress,
        "downloading the %s model once (%s), which stays in %s"
        % (label, DIARIZE_MODEL_SIZES.get(label, "?"), diarize_model_dir()),
    )
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(destination))
    os.close(handle)
    try:
        with urllib.request.urlopen(url) as response, open(temporary, "wb") as out:
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
        os.replace(temporary, destination)
    except Exception as exc:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise DiarizeError(
            "could not download the %s model from %s: %s" % (label, url, exc)
        ) from exc
    return destination


def _ensure_models(on_progress=None) -> Dict[str, str]:
    """The two model paths, downloading whatever is not here yet."""
    directory = diarize_model_dir()
    segmentation = os.path.join(directory, "segmentation.onnx")
    embedding = os.path.join(directory, "3dspeaker.onnx")
    if not (os.path.exists(segmentation) and os.path.getsize(segmentation) > 0):
        archive = _fetch(
            _SEGMENTATION_URL, os.path.join(directory, "segmentation.tar.bz2"),
            "segmentation", on_progress,
        )
        _say(on_progress, "unpacking the segmentation model")
        with tarfile.open(archive, "r:bz2") as bundle:
            for member in bundle.getmembers():
                if member.name.endswith("/model.onnx"):
                    extracted = bundle.extractfile(member)
                    if extracted is None:  # pragma: no cover - defensive
                        continue
                    with open(segmentation, "wb") as out:
                        out.write(extracted.read())
                    break
        os.remove(archive)
        if not os.path.exists(segmentation):  # pragma: no cover - defensive
            raise DiarizeError(
                "the segmentation archive did not contain a model.onnx: %s" % archive
            )
    _fetch(_EMBEDDING_URL, embedding, "embedding", on_progress)
    return {"segmentation": segmentation, "embedding": embedding}


def _decode(path: str) -> "object":
    """The audio as a float32 numpy array at 16 kHz mono, via ffmpeg.

    ffmpeg does the decoding, exactly as it does for transcription, so any
    container it reads works here too.
    """
    try:
        import numpy
    except Exception as exc:  # pragma: no cover - depends on the machine
        raise DiarizeError(
            "diarization needs numpy, which comes with the optional engine: %s"
            % DIARIZE_INSTALL_HINT
        ) from exc
    completed = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", path,
            "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-",
        ],
        capture_output=True,
    )
    if completed.returncode != 0:
        raise DiarizeError(
            "ffmpeg could not decode %s: %s"
            % (path, completed.stderr.decode("utf-8", "replace").strip())
        )
    samples = numpy.frombuffer(completed.stdout, dtype="<f4")
    if samples.size == 0:
        raise DiarizeError("ffmpeg decoded no audio from %s" % path)
    return samples


def diarize_audio(
    path: str,
    num_speakers: Optional[int] = None,
    threshold: float = 0.5,
    on_progress: Optional[Callable[[str], None]] = None,
) -> List[Turn]:
    """Group the speech in ``path`` by voice.

    ``num_speakers`` is a hint: given it, the engine is told how many voices
    to find, which is steadier on a short recording. Without it the count
    comes from ``threshold``, where a larger number means fewer speakers.
    """
    try:
        import sherpa_onnx
    except Exception as exc:
        raise DiarizeError(
            "diarization needs the optional engine, which is not installed: %s"
            % DIARIZE_INSTALL_HINT
        ) from exc
    models = _ensure_models(on_progress)
    samples = _decode(path)
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=models["segmentation"]
            )
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=models["embedding"]
        ),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=-1 if num_speakers is None else int(num_speakers),
            threshold=float(threshold),
        ),
        min_duration_on=0.2,
        min_duration_off=0.3,
    )
    engine = sherpa_onnx.OfflineSpeakerDiarization(config)
    result = engine.process(samples).sort_by_start_time()
    return [
        Turn(float(item.start), float(item.end), int(item.speaker)) for item in result
    ]


def _duration(segment) -> float:
    """How long a segment is, whether or not it carries a duration itself."""
    return max(0.0, float(segment.end) - float(segment.start))


def _overlaps(segment, turns: Sequence[Turn]) -> Dict[int, float]:
    """Seconds of ``segment`` each speaker covers."""
    covered: Dict[int, float] = {}
    for turn in turns:
        if turn.duration < MIN_TURN_SECONDS:
            continue
        span = min(segment.end, turn.end) - max(segment.start, turn.start)
        if span <= 0:
            continue
        covered[turn.speaker] = covered.get(turn.speaker, 0.0) + span
    return covered


def assign_speakers(
    segments: Sequence,
    turns: Sequence[Turn],
    min_seconds: float = MIN_SEGMENT_SECONDS,
) -> List[Optional[int]]:
    """Give each Whisper segment the speaker who overlaps it most.

    Three guards, all there because a caption is read, not analysed:

    * a segment is never split between speakers, however the diarization
      cuts it - the segment's timing is Whisper's and its text stays together;
    * a segment shorter than ``min_seconds`` keeps the previous speaker
      unless the overlap is decisive, so a two-second interjection does not
      flip the name and flip it back;
    * a run of one speaker that sits between two runs of another, and is
      shorter than ``min_seconds``, is absorbed by its neighbours: one word
      from the wrong mouth is worse than one word unlabelled.

    A segment with no speech under it at all keeps the speaker of the nearest
    segment that has one, rather than being left blank mid-conversation.
    """
    if not turns:
        return [None] * len(segments)

    raw: List[Optional[int]] = []
    for segment in segments:
        covered = _overlaps(segment, turns)
        if not covered:
            raw.append(None)
            continue
        winner = max(covered, key=lambda speaker: covered[speaker])
        total = sum(covered.values()) or 1.0
        share = covered[winner] / total
        previous = raw[-1] if raw else None
        if (
            previous is not None
            and _duration(segment) < min_seconds
            and share < 0.6
        ):
            raw.append(previous)
        else:
            raw.append(winner)

    # a short lone run between two runs of one other speaker is a slip
    changed = True
    while changed:
        changed = False
        for index in range(1, len(raw) - 1):
            before, current, after = raw[index - 1], raw[index], raw[index + 1]
            if current is None or before != after or current == before:
                continue
            if _duration(segments[index]) < min_seconds:
                raw[index] = before
                changed = True

    # fill the gaps from the nearest labelled segment
    labels = list(raw)
    last: Optional[int] = None
    for index, value in enumerate(labels):
        if value is None:
            labels[index] = last
        else:
            last = value
    following: Optional[int] = None
    for index in range(len(labels) - 1, -1, -1):
        if labels[index] is None:
            labels[index] = following
        else:
            following = labels[index]
    return labels


def speaker_labels(
    assigned: Sequence[Optional[int]],
    names: Optional[Dict[int, str]] = None,
) -> Dict[int, str]:
    """The name each speaker index is written as.

    ``names`` renames the voices by the number they would be shown as, so
    ``{1: "نورة"}`` makes the first voice heard that instead of ``Speaker 1``.
    That is what a transcript of a known interview wants.
    """
    found: List[int] = []
    for value in assigned:
        if value is not None and value not in found:
            found.append(value)
    labels: Dict[int, str] = {}
    for index, speaker in enumerate(found, 1):
        override = (names or {}).get(index)
        labels[speaker] = override or "Speaker %d" % index
    return labels
