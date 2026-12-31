"""Who spoke, from the audio, without a paid service or an account.

An interview has two voices and a transcript that does not say which one is
talking is only half a transcript. This module runs two small ONNX models -
one that finds where speech is and where the voice changes, one that turns a
stretch of speech into a voice fingerprint - and groups the stretches by
speaker. Both come from the sherpa-onnx releases and are downloaded once, to
the same place as sutur's translation models.

The engine is `sherpa-onnx`, which is Apache-2.0 and runs on the CPU through
onnxruntime. It is an optional extra: nothing else in sutur imports it, and
when it is missing the error says how to install it.

What this module does *not* do is decide where a caption breaks. Diarization
says "this stretch is speaker 2"; :func:`assign_speakers` gives each Whisper
segment the speaker who overlaps it most, so the segment keeps the timing
Whisper measured. A voice that changes inside a two-second segment is not a
caption boundary, and treating it as one would move the text off the mouth.
"""

from __future__ import annotations

import os
import subprocess
import tarfile
import tempfile
import urllib.request
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

__all__ = [
    "DiarizeError",
    "Turn",
    "INSTALL_HINT",
    "MODEL_SIZES",
    "SAMPLE_RATE",
    "assign_speakers",
    "diarize",
    "have_engine",
    "model_dir",
    "speaker_labels",
]

INSTALL_HINT = 'pip install "sutur[diarize]"'

#: Everything the engine works at, in Hz.
SAMPLE_RATE = 16000

#: What the models cost to download, so the CLI can say it before anyone
#: starts a download on a metered connection.
MODEL_SIZES = {"segmentation": "6.9 MB", "embedding": "39.6 MB"}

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


def have_engine() -> bool:
    """Is the optional engine installed here?"""
    try:
        import sherpa_onnx  # noqa: F401
    except Exception:
        return False
    return True


def model_dir() -> str:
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
        % (label, MODEL_SIZES.get(label, "?"), model_dir()),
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
    directory = model_dir()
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
            % INSTALL_HINT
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


def diarize(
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
            % INSTALL_HINT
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
