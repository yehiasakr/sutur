"""Kashida justification: stretch a line by extending its joins.

A caption line that stops short of the frame leaves a ragged edge on the side
the eye starts from, and in a right-to-left caption that edge is the one the
reader lands on first. The classical Arabic answer is the kashida (كشيدة), the
tatweel ``ـ`` drawn inside a word to lengthen the join between two letters
that already connect, so the line reaches the margin without changing a word,
a space or the letter order.

The technique is read from ``aliftype/raqim-kashida`` and rebuilt here in
sutur's own terms; no code was taken from it. The rule that library states and
this one keeps: find the insertion points and rank them, and leave the actual
drawing to the caller, because only the caller knows the font and the width.

Three things decide whether a tatweel may go somewhere:

* The letter before it must join to the letter after it. ``ب`` does; ``ا``,
  ``د``, ``ر``, ``ز``, ``و`` and ``ة`` do not, and a tatweel after one of
  those stands alone on the line and reads as a separate stroke rather than a
  stretch.
* The letter after it must accept a join from the right. ``ء`` never does.
* Some points look worse than others. Stretching straight after the first
  letter of a word pulls it away from the rest, and a stretch after a
  right-joining letter is not available at all. The ranking below prefers the
  middle of a word, which is where a calligrapher puts it.

Justification is only attempted when the line is close to the frame. A line
that is half a frame short is not a justification problem; it is a line that
was wrapped for a narrower frame, and stretching it would produce a word with
four tatweels in it and a visible seam.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from .widths import Measurer

__all__ = [
    "KASHIDA",
    "KashidaPoint",
    "kashida_points",
    "justify_line",
    "justify_block",
    "stretch_count",
]

#: The tatweel. Unicode calls it ARABIC TATWEEL and gives it no width of its
#: own in shaping: it takes the medial form of the letter before it.
KASHIDA = "\u0640"

#: Arabic letters that join to the letter that follows them. A tatweel can
#: only be drawn after one of these.
JOINS_FORWARD = frozenset(
    "بپتثجچحخسشصضطظعغفقکگلمنهيىیئ"
)

#: Letters that take no connection from the letter before them: the alef and
#: its hamza forms, the four letters that only join rightwards (د ذ ر ز and
#: their sisters و ؤ), the ta marbuta and the hamza. A tatweel in front of one
#: of these ends the stroke instead of lengthening it, so the point is not
#: offered.
NO_JOIN_BACKWARD = frozenset("ءاأإآٱدذرزوؤةى")

#: Letters after which a stretch is legal but reads poorly, so the point is
#: ranked last: the right-joining letters cannot carry a tatweel at all, and
#: these are the ones that can but rarely should.
LOW_PRIORITY = frozenset("رزژوؤةى")

#: Letters whose medial form is wide, which makes a single tatweel after them
#: buy more width than one after a narrow letter. Used only to break ties.
WIDE_MEDIAL = frozenset("سشصضقفنميكلتبثجحخعغه")


@dataclass(frozen=True)
class KashidaPoint:
    """One place a tatweel may be inserted.

    ``index`` is a position in the word, so the tatweel goes in front of
    ``word[index]``. ``score`` ranks the points against each other; higher is
    better and the caller is expected to spend its width on the best ones
    first.
    """

    index: int
    score: float


def _is_arabic_letter(char: str) -> bool:
    return "\u0620" <= char <= "\u064a" or "\u066e" <= char <= "\u06d3"


def kashida_points(word: str) -> List[KashidaPoint]:
    """The places a tatweel may go in ``word``, best first.

    An empty list means the word cannot be stretched: a single letter, a word
    of right-joining letters, or a word in a script that has no kashida.
    """
    points: List[KashidaPoint] = []
    if len(word) < 2:
        return points
    middle = len(word) / 2.0
    for i in range(1, len(word)):
        before, after = word[i - 1], word[i]
        if before == KASHIDA or after == KASHIDA:
            continue
        if before not in JOINS_FORWARD:
            continue
        if not _is_arabic_letter(after) or after in NO_JOIN_BACKWARD:
            continue
        score = 1.0
        if before in WIDE_MEDIAL:
            score += 0.5
        if before in LOW_PRIORITY:
            score -= 1.5
        if i == 1:
            # straight after the opening letter: legal, but it separates the
            # first letter from the word and the seam shows
            score -= 1.0
        # the middle of the word is where the stretch looks like calligraphy
        distance = abs(i - middle) / max(1.0, middle)
        score += 1.0 * (1.0 - distance)
        points.append(KashidaPoint(index=i, score=round(score, 3)))
    points.sort(key=lambda p: (-p.score, p.index))
    return points


def stretch_count(text: str) -> int:
    """How many tatweels ``text`` carries. Used by the tests and the report."""
    return text.count(KASHIDA)


def _insert(text: str, positions: Sequence[int]) -> str:
    """Put a tatweel at each position, counting from the original string."""
    if not positions:
        return text
    out: List[str] = []
    wanted = set(positions)
    for i, char in enumerate(text):
        if i in wanted:
            out.append(KASHIDA)
        out.append(char)
    return "".join(out)


def justify_line(
    line: str,
    target_width: float,
    measurer: Measurer,
    *,
    max_per_point: int = 3,
    max_deficit_ratio: float = 0.35,
    tolerance: float = 0.5,
) -> str:
    """Stretch ``line`` toward ``target_width`` with kashida.

    Returns the line unchanged when it is already at least that wide, when it
    is so far short that stretching would deform it, or when it holds no
    stretchable word. The line is measured as a whole on every step, so the
    result is judged by the same measurer that will draw it.
    """
    if not line.strip():
        return line
    width = measurer.width(line)
    deficit = target_width - width
    if deficit <= tolerance:
        return line
    if deficit > target_width * max_deficit_ratio:
        return line

    # every point in the line, grouped by the word it belongs to, with the
    # offset that maps it back to the string
    words: List[List[KashidaPoint]] = []
    offset = 0
    for word in line.split(" "):
        group = [
            KashidaPoint(index=offset + point.index, score=point.score)
            for point in kashida_points(word)
        ]
        group.sort(key=lambda p: (-p.score, p.index))
        words.append(group)
        offset += len(word) + 1
    if not any(words):
        return line

    used: dict[int, int] = {}
    taken: dict[int, int] = {}
    chosen: List[int] = []
    current = width
    while current < target_width - tolerance:
        progressed = False
        # one stretch per word before any word gets a second: a line stretched
        # twice in the same word and not at all in its neighbour reads as a
        # mistake, however evenly the width came out
        for group in words:
            for point in group:
                if taken.get(id(point), 0) >= 1:
                    continue
                if used.get(point.index, 0) >= max_per_point:
                    continue
                used[point.index] = used.get(point.index, 0) + 1
                taken[id(point)] = taken.get(id(point), 0) + 1
                chosen.append(point.index)
                candidate = _insert(line, sorted(chosen))
                grown = measurer.width(candidate)
                if grown > target_width + tolerance:
                    # this one overshot: take it back and leave the point be
                    chosen.pop()
                    used[point.index] -= 1
                    taken[id(point)] = 0
                    continue
                current = grown
                progressed = True
                break
            if current >= target_width - tolerance:
                break
        if not progressed:
            break
    return _insert(line, sorted(chosen))


def justify_block(
    lines: Sequence[str],
    measurer: Measurer,
    width: Optional[float] = None,
    *,
    justify_last: bool = False,
    **kwargs,
) -> List[str]:
    """Justify every line of a caption except, by default, the last one.

    The last line of a paragraph is set short on purpose: stretching it to the
    margin is what makes justified text look wrong at the end of a block.

    ``width`` defaults to the widest line in the block, not to the frame. The
    wrapper balances its lines, so they end well short of the frame on
    purpose; justifying each one to the frame would stretch a line that is a
    fifth short into a word full of tatweels. The block's own measure is the
    edge the eye reads down, and reaching it is the whole point.
    """
    lines = list(lines)
    if not lines:
        return lines
    if width is None:
        width = max(measurer.width(line) for line in lines)
    out: List[str] = []
    last = len(lines) - 1
    for i, line in enumerate(lines):
        if i == last and not justify_last:
            out.append(line)
        else:
            out.append(justify_line(line, width, measurer, **kwargs))
    return out
