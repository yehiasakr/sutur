"""Word-by-word captions: the word being said is lit, the rest of the line is not.

That is the caption every short-form video has now, and it is the one thing a
plain ASS karaoke tag cannot give you.

``\\k`` fills cumulatively
    A syllable that has been reached stays in the primary colour until the end
    of the line. That is a sweeping fill, not a moving highlight: to light one
    word and unlight the word before it, the colours have to be written into
    the text.

``\\k`` follows the shaped order, not the reading order
    libass attaches karaoke timings to glyphs in the order it shaped them. On
    a right-to-left line that order is not the order the words are spoken, so
    ``\\k`` on Arabic can light the words backwards.

And a colour override *inside* a line breaks the line. libass runs the bidi
algorithm over the text between override blocks, not over the line: put
``{\\c...}`` in front of the second word of an Arabic caption and libass lays
that word and everything after it out left to right, so the words come out in
the wrong order. Measured on ffmpeg 8.1.3 / libass 0.17.5, with both ``\\c``
and ``\\k``: it is the block, not the tag. The library's existing rule - one
style for the whole file - is the same fact.

So the caption is drawn twice. The first event is the whole line in the base
colour, untouched: one run, correct order. The second is the same line in the
lit colour with a ``\\clip`` in front of it, a rectangle over the one word being
spoken and nothing else. The two events carry identical text, so libass lays
the line out identically both times: the highlight cannot move the line, re-
break it, or change its width, it can only change the colour of the pixels
inside the rectangle. The rectangle comes from the same measured widths the
line breaker used, so the word that is lit is the word that is spoken. Two
frames are burned and their ink compared in ``tests/test_render.py``.

A clip can only be trusted on one line at a time - the same x range appears on
every line of a caption - so ``--karaoke`` sets one line per caption and a cue
that wraps to two becomes two captions, each timed from the widths of its own
words.

Timings come from a ``--words`` JSON file when one is given - any tool that
writes word timings can produce it - and otherwise from the caption itself:
the cue's own span is split between its words in proportion to the width each
word is *measured* at, so a long word stays lit longer than a short one and
the timing follows the line rather than a character count.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.request
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .breaks import tokenize

__all__ = [
    "Word",
    "AlignError",
    "ALIGNER_FRAME",
    "align_words",
    "aligner_dir",
    "have_aligner",
    "WordTimingError",
    "STYLES",
    "line_tokens",
    "flat_tokens",
    "proportional",
    "load_words",
    "align",
    "events",
]

#: ``word`` lights only the word being spoken; ``fill`` keeps every spoken word lit.
STYLES = ("word", "fill")

#: How long a word is held at least, when the caption can afford it.
MIN_WORD_SECONDS = 0.12

#: How far outside its own cue a ``--words`` entry may start and still belong to it.
_WORD_WINDOW = 0.25


class WordTimingError(ValueError):
    """A word-timing file sutur cannot read without guessing at it."""


@dataclass(frozen=True)
class Word:
    """One word and when it is spoken."""

    text: str
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


def line_tokens(lines: Sequence[str]) -> List[List[str]]:
    """The words of each caption line, in reading order.

    The same tokenizer the line breaker used, so a word is the unit that was
    measured and a Latin phrase glued by the breaker stays one token here. If
    re-joining the tokens does not reproduce the line, the line is split on
    whitespace instead: a caption that cannot be taken apart exactly is not
    worth re-breaking for a highlight.
    """
    out: List[List[str]] = []
    for line in lines:
        tokens = tokenize(line)
        if not tokens or " ".join(tokens) != line.strip():
            tokens = line.split()
        out.append(tokens)
    return out


def flat_tokens(lines: Sequence[str]) -> List[str]:
    """Every word of a caption in one list, line by line."""
    return [token for line in line_tokens(lines) for token in line]


def proportional(
    tokens: Sequence[str],
    measurer,
    start: float,
    end: float,
    min_duration: float = MIN_WORD_SECONDS,
) -> List[Word]:
    """Split a caption's span between its words by measured width.

    Same rule the plain-text timing uses: a word takes the share of the time
    that it takes of the line. A word that is measured wide is spoken longer
    than one that is narrow, and Arabic is measured as it is drawn, so a
    joined word is not over-timed the way a character count over-times it.
    """
    if not tokens:
        return []
    duration = max(0.0, float(end) - float(start))
    space = measurer.width(" ")
    weights = [max(1.0, measurer.width(token) + space) for token in tokens]
    total = float(sum(weights)) or 1.0
    spans = [duration * weight / total for weight in weights]
    if min_duration > 0 and duration >= min_duration * len(spans):
        for _ in range(4):
            deficit = sum(max(0.0, min_duration - span) for span in spans)
            if deficit <= 1e-9:
                break
            spare = sum(max(0.0, span - min_duration) for span in spans)
            if spare <= 1e-9:
                break
            spans = [
                min_duration
                if span < min_duration
                else span - (span - min_duration) * deficit / spare
                for span in spans
            ]
    scale = duration / (sum(spans) or 1.0)
    spans = [span * scale for span in spans]
    words: List[Word] = []
    clock = float(start)
    for token, span in zip(tokens, spans):
        word_end = min(float(end), clock + span)
        words.append(Word(token, clock, word_end))
        clock += span
    return words


def load_words(path: str) -> List[Word]:
    """Read word timings from a JSON file.

    Three shapes are accepted, because three tools write three shapes: a bare
    list of ``{"word": ..., "start": ..., "end": ...}``, an object with a
    ``words`` key (whisper's own output), and an object with ``segments``,
    each carrying ``words`` (whisper's verbose JSON). Times are seconds.
    """
    with open(path, "r", encoding="utf-8-sig") as handle:
        try:
            data = json.load(handle)
        except ValueError as exc:
            raise WordTimingError("%s is not JSON: %s" % (path, exc)) from None

    if isinstance(data, dict):
        if isinstance(data.get("words"), list):
            rows = data["words"]
        elif isinstance(data.get("segments"), list):
            rows = []
            for segment in data["segments"]:
                if isinstance(segment, dict):
                    rows.extend(segment.get("words") or [])
        else:
            raise WordTimingError(
                "%s has neither a 'words' nor a 'segments' list; a word-timing "
                "file is a list of {\"word\", \"start\", \"end\"}" % path
            )
    elif isinstance(data, list):
        rows = data
    else:
        raise WordTimingError("%s is not a word-timing file: %s" % (path, type(data).__name__))

    words: List[Word] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise WordTimingError("%s: entry %d is not an object" % (path, index + 1))
        text = row.get("word", row.get("text"))
        start = row.get("start")
        end = row.get("end")
        if not isinstance(text, str) or not text.strip():
            raise WordTimingError("%s: entry %d has no word" % (path, index + 1))
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            raise WordTimingError(
                "%s: entry %d (%r) has no numeric start and end"
                % (path, index + 1, text.strip())
            )
        if float(end) < float(start):
            raise WordTimingError(
                "%s: entry %d (%r) ends at %s, before it starts at %s"
                % (path, index + 1, text.strip(), end, start)
            )
        words.append(Word(text.strip(), float(start), float(end)))
    if not words:
        raise WordTimingError("%s carries no words" % path)
    return words


_PUNCTUATION_RE = re.compile(r"[\W_]+", re.UNICODE)


def _bare(text: str) -> str:
    """A word with its punctuation and spacing removed, for comparing two lists."""
    return _PUNCTUATION_RE.sub("", text)


def align(
    words: Sequence[Word],
    tokens: Sequence[str],
    start: float,
    end: float,
) -> Optional[List[Word]]:
    """The ``words`` that belong to one caption, or None if they do not fit it.

    A word-timing file covers the whole recording; a caption covers a few
    seconds of it. The entries inside this caption's window are taken, and
    they are only used if they are the same words the caption is made of -
    same count, same words in the same order, punctuation ignored. Anything
    else is a mismatch between two files that were not made together, and the
    caller falls back to timing the caption from its own widths rather than
    lighting the wrong word.
    """
    window = [
        word
        for word in words
        if start - _WORD_WINDOW <= word.start <= end + 0.05
    ]
    if len(window) != len(tokens):
        return None
    if [_bare(word.text) for word in window] != [_bare(token) for token in tokens]:
        return None
    return window


def _colour_tag(ass_colour: str) -> str:
    """An inline ``\\c`` override from a style colour like ``&H00FFFFFF``."""
    digits = ass_colour
    if digits.upper().startswith("&H"):
        digits = digits[2:]
    digits = digits.rstrip("&")
    if len(digits) == 8:  # drop the alpha the style carries, inline takes BGR
        digits = digits[2:]
    return "{\\c&H%s&}" % digits


@dataclass(frozen=True)
class Geometry:
    """Where the frame and the style put a line, for the clip rectangle.

    The caption's own numbers, not a guess: the style's margins and alignment
    are what libass centres the line inside, and the measured width is what the
    line breaker promised libass would draw.
    """

    width: int
    height: int
    margin_l: int = 0
    margin_r: int = 0
    alignment: int = 2
    padding: float = 0.0

    @property
    def available(self) -> float:
        return max(0.0, self.width - self.margin_l - self.margin_r)


def line_left(measurer, line: str, geometry: Geometry) -> float:
    """The left edge of a drawn line, from the style's alignment and margins."""
    width = measurer.width(line)
    column = (geometry.alignment - 1) % 3  # 0 left, 1 centre, 2 right
    if column == 0:
        return float(geometry.margin_l)
    if column == 2:
        return float(geometry.width - geometry.margin_r) - width
    return geometry.margin_l + (geometry.available - width) / 2.0


def word_boxes(
    measurer,
    line: str,
    tokens: Sequence[str],
    geometry: Geometry,
    direction: str = "ltr",
) -> List[Tuple[float, float]]:
    """The ``(x1, x2)`` each word occupies on the drawn line.

    Right to left, the first word sits at the right end of the line and each
    word after it starts where the previous one ends. The space between two
    words is measured, not assumed: the same space width the line breaker
    added.
    """
    left = line_left(measurer, line, geometry)
    right = left + measurer.width(line)
    space = measurer.width(" ")
    boxes: List[Tuple[float, float]] = []
    run = 0.0
    for token in tokens:
        width = measurer.width(token)
        if direction == "rtl":
            boxes.append((right - run - width, right - run))
        else:
            boxes.append((left + run, left + run + width))
        run += width + space
    return boxes


def segments(
    caption,
    timings: Sequence[Word],
    style: str = "word",
) -> List[Tuple[float, float, Tuple[int, ...]]]:
    """When each combination of lit words is on screen.

    ``word`` lights one word at a time; ``fill`` lights every word up to the
    one being spoken. The gaps before the first word and after the last are
    kept, in the caption's base colour, so a caption never blinks out while
    the timing file catches up.
    """
    if style not in STYLES:
        raise ValueError("karaoke style must be one of %s, got %r" % (", ".join(STYLES), style))
    if not timings:
        return [(caption.start, caption.end, ())]

    spans: List[Tuple[float, float, Tuple[int, ...]]] = []
    first = min(max(timings[0].start, caption.start), caption.end)
    if first > caption.start:
        spans.append((caption.start, first, ()))

    if style == "fill":
        for index, word in enumerate(timings):
            lit = tuple(range(index + 1))
            start = min(max(word.start, caption.start), caption.end)
            if index + 1 < len(timings):
                end = min(max(timings[index + 1].start, start), caption.end)
            else:
                end = caption.end
            if end > start:
                spans.append((start, end, lit))
    else:
        for index, word in enumerate(timings):
            start = min(max(word.start, caption.start), caption.end)
            end = min(max(word.end, start), caption.end)
            if end > start:
                spans.append((start, end, (index,)))

    last_end = spans[-1][1] if spans else caption.start
    if last_end < caption.end:
        lit = tuple(range(len(timings))) if style == "fill" else ()
        spans.append((last_end, caption.end, lit))
    return spans


def _clip_tag(boxes: Sequence[Tuple[float, float]], lit: Sequence[int], geometry: Geometry) -> str:
    """A ``\\clip`` covering the lit words, padded past the outline."""
    if not lit:
        return ""
    x1 = min(boxes[index][0] for index in lit)
    x2 = max(boxes[index][1] for index in lit)
    pad = geometry.padding
    x1 = max(0.0, x1 - pad)
    x2 = min(float(geometry.width), x2 + pad)
    return "\\clip(%.1f,0,%.1f,%d)" % (x1, x2, geometry.height)


def events(
    caption,
    timings: Sequence[Word],
    style: str = "word",
    highlight_colour: str = "&H004D4DFF",
    geometry: Optional[Geometry] = None,
) -> List[Tuple[float, float, str]]:
    """One caption as ``(start, end, ASS text field)``, ready to write.

    Two kinds of event come back: the line in the style's own colour, and the
    same line in the lit colour clipped to the words being spoken. Both carry
    the line unchanged, which is what keeps it still.

    ``caption`` is a :class:`sutur.subtitles.CaptionEvent` holding one line;
    ``timings`` is one :class:`Word` per word of it, in reading order.
    """
    if style not in STYLES:
        raise ValueError("karaoke style must be one of %s, got %r" % (", ".join(STYLES), style))
    measurer = getattr(caption, "measurer", None)
    if measurer is None:  # pragma: no cover - defensive
        raise ValueError("a caption needs the measurer that measured it")
    if len(caption.lines) != 1:
        raise ValueError(
            "karaoke draws one line at a time; this caption has %d" % len(caption.lines)
        )
    if geometry is None:
        raise ValueError("karaoke needs the frame geometry to place the clip")

    line = caption.lines[0]
    tokens = line_tokens([line])[0]
    if len(tokens) != len(timings):
        raise WordTimingError(
            "caption at %s has %d word(s) but %d timing(s)"
            % (caption.start, len(tokens), len(timings))
        )

    text = measurer.ass_text(line, direction=caption.direction)
    boxes = word_boxes(measurer, line, tokens, geometry, direction=caption.direction)
    prefix = _colour_tag(highlight_colour)

    out: List[Tuple[float, float, str]] = []
    for start, end, lit in segments(caption, timings, style=style):
        clip = _clip_tag(boxes, lit, geometry)
        if clip:
            out.append((start, end, "{%s%s}" % (prefix[1:-1], clip) + text))
        else:
            out.append((start, end, text))
    return out


def single_line(caption, max_width: float, min_duration: float = 0.3):
    """The caption cut into one line per caption, each with its own share of time.

    A clip rectangle can only be trusted on one line: the same x range turns
    up on every line of a caption, so a highlight meant for one line would
    light the same column of the others. So karaoke draws one line at a time,
    and a cue that wraps to two becomes two captions. The time is split by the
    width of each line, the same rule the rest of the timing uses.
    """
    from .subtitles import CaptionEvent
    from .breaks import wrap_report

    measurer = caption.measurer
    duration = max(0.0, caption.end - caption.start)
    text = " ".join(caption.lines)
    lines = wrap_report(text, measurer, max_width).lines
    if len(lines) <= 1:
        return [CaptionEvent(caption.start, caption.end, lines or caption.lines,
                             direction=caption.direction, measurer=measurer)]

    space = measurer.width(" ")
    weights = [max(1.0, measurer.width(line) + space) for line in lines]
    total = float(sum(weights)) or 1.0
    spans = [duration * weight / total for weight in weights]
    if duration >= min_duration * len(spans):
        for _ in range(4):
            deficit = sum(max(0.0, min_duration - span) for span in spans)
            if deficit <= 1e-9:
                break
            spare = sum(max(0.0, span - min_duration) for span in spans)
            if spare <= 1e-9:
                break
            spans = [
                min_duration
                if span < min_duration
                else span - (span - min_duration) * deficit / spare
                for span in spans
            ]
    scale = duration / (sum(spans) or 1.0)
    spans = [span * scale for span in spans]

    out = []
    clock = caption.start
    for index, (line, span) in enumerate(zip(lines, spans)):
        end = caption.end if index == len(lines) - 1 else min(caption.end, clock + span)
        out.append(CaptionEvent(clock, max(end, clock + 0.05), [line],
                                direction=caption.direction, measurer=measurer))
        clock = end
    return out


# ---------------------------------------------------------------------------
# Where word timings come from
#
# Whisper times words itself, from its cross-attention, and it is roughly
# right: measured against the acoustic onsets of nine Egyptian clips, its word
# starts sit a median of 30 ms away, with the worst 170 ms out. That is enough
# for a caption and not enough for a word-by-word one, where the highlight is
# the thing being watched.
#
# Forced alignment does better because it is not guessing: given the words,
# it finds where each one must have been said. A CTC model gives one
# probability per frame per letter; the best path through those frames that
# spells the text exactly is the alignment, and it is a Viterbi pass, not a
# model run. The same nine clips, aligned with the Egyptian Arabic CTC model
# below, put the word starts a median of 10 ms from an acoustic onset - the
# frame size of the model, which is as close as it can get.
#
# The model is an int8 ONNX export (Apache-2.0) run through onnxruntime, which
# faster-whisper already installs. No torch, no GPU, no account.
# ---------------------------------------------------------------------------

#: The aligner: an int8 ONNX CTC model for Egyptian Arabic, and its vocabulary.
ALIGNER_REPO = "agharib/egyptian-arabic-wav2vec2-xlsr-53-onnx"
ALIGNER_FILES = {
    "model": ("onnx/model_int8.onnx", "317 MB"),
    "vocab": ("vocab.json", "small"),
}

#: The frame the model emits, in seconds. One frame per 320 samples at 16 kHz.
ALIGNER_FRAME = 0.02
ALIGNER_RATE = 16000

ALIGN_INSTALL_HINT = 'pip install "sutur[align]"'


class AlignError(RuntimeError):
    """The aligner is missing, or the text cannot be aligned to the audio."""


def have_aligner() -> bool:
    """Is the optional aligner installed here?"""
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except Exception:
        return False
    return True


def aligner_dir() -> str:
    """Where the model and its vocabulary live once downloaded."""
    root = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share"
    )
    return os.path.join(root, "sutur", "models", "align")


def _fetch_aligner(on_progress=None) -> Tuple[str, str]:
    """The model and vocabulary paths, downloading whatever is not here yet."""
    directory = aligner_dir()
    paths = {}
    for name, (remote, size) in ALIGNER_FILES.items():
        local = os.path.join(directory, os.path.basename(remote))
        paths[name] = local
        if os.path.exists(local) and os.path.getsize(local) > 0:
            continue
        os.makedirs(directory, exist_ok=True)
        url = "https://huggingface.co/%s/resolve/main/%s" % (ALIGNER_REPO, remote)
        if on_progress is not None:
            on_progress(
                "downloading the word aligner once (%s), which stays in %s"
                % (size, directory)
            )
        handle, temporary = tempfile.mkstemp(dir=directory)
        os.close(handle)
        try:
            with urllib.request.urlopen(url) as response, open(temporary, "wb") as out:
                while True:
                    chunk = response.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
            os.replace(temporary, local)
        except Exception as exc:
            if os.path.exists(temporary):
                os.remove(temporary)
            raise AlignError(
                "could not download the word aligner from %s: %s" % (url, exc)
            ) from exc
    return paths["model"], paths["vocab"]


def _aligner_audio(path: str):
    """16 kHz mono, normalised to zero mean and unit variance, as the model asks."""
    import numpy

    completed = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", path,
            "-vn", "-ac", "1", "-ar", str(ALIGNER_RATE), "-f", "f32le", "-",
        ],
        capture_output=True,
    )
    if completed.returncode != 0:
        raise AlignError(
            "ffmpeg could not decode %s: %s"
            % (path, completed.stderr.decode("utf-8", "replace").strip())
        )
    audio = numpy.frombuffer(completed.stdout, dtype="<f4").astype("float32")
    if audio.size == 0:
        raise AlignError("ffmpeg decoded no audio from %s" % path)
    return (audio - audio.mean()) / (float(audio.std()) + 1e-7)


def _aligner_tokens(text: str, vocab: dict) -> Tuple[List[int], List[Tuple[int, int]]]:
    """The text as CTC ids, and (word index, id index) where each word starts.

    A word with no letter the model knows is left out of both, and the word
    index keeps the remaining words pointing at the word they came from: a
    dropped word must not shift every word after it.
    """
    separator = vocab.get("|")
    ids: List[int] = []
    starts: List[Tuple[int, int]] = []
    for index, word in enumerate(text.split()):
        if index and ids and ids[-1] != separator:
            ids.append(separator)
        began = False
        for character in word:
            if character in vocab:
                if not began:
                    starts.append((index, len(ids)))
                    began = True
                ids.append(vocab[character])
    return ids, starts


def _log_softmax(values):
    import numpy

    shifted = values - values.max(-1, keepdims=True)
    return shifted - numpy.log(numpy.exp(shifted).sum(-1, keepdims=True))


def _viterbi(logits, ids: List[int], blank: int) -> List[int]:
    """The best frame for each id, the classic CTC path.

    ``logits`` is ``[frames, classes]``. The path may repeat a letter only
    across a blank, which is what lets a word with a doubled letter be
    aligned at all.
    """
    import numpy

    logp = _log_softmax(numpy.asarray(logits, dtype="float64"))
    frames, classes = logp.shape
    states = 2 * len(ids) + 1
    extended = numpy.full(states, blank, dtype=int)
    extended[1::2] = ids
    neg = -1e30
    score = numpy.full(states, neg)
    score[0] = logp[0, blank]
    if states > 1:
        score[1] = logp[0, extended[1]]
    back = numpy.zeros((frames, states), dtype="int8")
    for frame in range(1, frames):
        stay = score
        step = numpy.concatenate(([neg], score[:-1]))
        skip = numpy.full(states, neg)
        skip[2:] = numpy.where(
            extended[2:] != blank,
            numpy.where(extended[2:] != extended[:-2], score[:-2], neg),
            neg,
        )
        candidates = numpy.stack([stay, step, skip])
        choice = candidates.argmax(0)
        score = candidates[choice, numpy.arange(states)] + logp[frame, extended]
        back[frame] = choice
    state = int(numpy.argmax(score)) if score[-1] >= score[-2] else states - 2
    found = [0] * len(ids)
    frame = frames - 1
    while frame >= 0 and state >= 0:
        if state % 2 == 1:
            found[state // 2] = frame
        state -= int(back[frame, state]) if frame else 0
        frame -= 1
    return found


def align_words(path: str, text: str, on_progress=None) -> List[Word]:
    """Time every word of ``text`` against the speech in ``path``.

    The text is the transcript, so the words are known; only their times are
    in question. Returns one :class:`Word` per word of ``text``, in order, with
    the start of the word's first letter and the end of its last. A word with
    no letters the model knows is dropped rather than given a guessed time.
    """
    if not have_aligner():
        raise AlignError(
            "word alignment needs the optional aligner, which is not installed: %s"
            % ALIGN_INSTALL_HINT
        )
    import onnxruntime
    model_path, vocab_path = _fetch_aligner(on_progress)
    vocab = json.load(open(vocab_path, encoding="utf-8"))
    blank = vocab.get("[PAD]")
    ids, word_starts = _aligner_tokens(text, vocab)
    if not ids or not word_starts:
        raise AlignError("there are no alignable words in that text")

    audio = _aligner_audio(path)
    session = onnxruntime.InferenceSession(model_path)
    logits = session.run(None, {session.get_inputs()[0].name: audio[None, :]})[0][0]
    frames = _viterbi(logits, ids, blank)

    words = text.split()
    found: List[Word] = []
    for position, (word_index, index) in enumerate(word_starts):
        start = frames[index] * ALIGNER_FRAME
        if position + 1 < len(word_starts):
            last = word_starts[position + 1][1] - 2
        else:
            last = len(ids) - 1
        last = max(index, min(last, len(ids) - 1))
        end = (frames[last] + 1) * ALIGNER_FRAME
        if end <= start:
            end = start + ALIGNER_FRAME
        found.append(Word(start=start, end=end, text=words[word_index]))
    return found
