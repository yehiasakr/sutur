"""RTL normalisation: punctuation, brackets and mixed Arabic and Latin runs.

Speech recognition and hand-typed scripts arrive with the punctuation of the
keyboard they were typed on, not the punctuation of the language: ``,`` where
Arabic wants ``،``, ``?`` where it wants ``؟``, a space before the comma, a
bracket pair that came out reversed because the line was retyped right to
left. None of that is a caption-fitting problem, but every one of it is
visible in the caption, so it is cleaned before the text is measured.

The rules are deliberately narrow. This pass touches only what it can decide
from the characters themselves:

* ASCII ``,`` ``;`` ``?`` become ``،`` ``؛`` ``؟`` when the letter beside them
  is Arabic. Inside a Latin run - ``3.5``, ``a, b``, ``BNP Paribas`` - they
  are left alone, because there they are correct.
* A space in front of closing punctuation is removed, and Arabic punctuation
  is followed by one space. Latin punctuation is not given a space, since
  ``3.5`` must not become ``3. 5``.
* A bracket pair that came out reversed in a right-to-left line is put back
  the right way round. The rule fires only when the counts match and the
  closing bracket comes first, so an unbalanced line is left for a human.
* A Latin run inside an Arabic line can be isolated with direction marks, on
  request. This is off by default: the marks change the string, so whatever
  measures the line has to measure the marked string, and callers that do not
  want that should not get it.

Nothing here changes a word, a digit or the order of the letters. It changes
the marks between them.
"""

from __future__ import annotations

import re
from typing import List, Tuple

__all__ = [
    "ARABIC_PUNCT",
    "normalize_rtl",
    "latin_runs",
    "has_arabic",
    "has_latin",
    "isolate_latin",
    "LRM",
    "RLM",
]

#: ASCII mark to the Arabic mark that means the same thing.
ARABIC_PUNCT = {",": "،", ";": "؛", "?": "؟"}

#: LEFT-TO-RIGHT MARK and RIGHT-TO-LEFT MARK. Invisible, and zero width in
#: every shaper that matters, which is why they can be added to a line that
#: has already been measured.
LRM = "\u200e"
RLM = "\u200f"

_ARABIC = re.compile(r"[\u0620-\u064a\u066e-\u06d3\u06fa-\u06ff]")
_LATIN = re.compile(r"[A-Za-z\u00c0-\u024f]")
_SPACE_BEFORE = re.compile(r"[ \t]+([،؛؟,.!?:;])")
_SPACE_AFTER_ARABIC = re.compile(r"([،؛؟])(?=[^\s،؛؟])")


def has_arabic(text: str) -> bool:
    return bool(_ARABIC.search(text))


def has_latin(text: str) -> bool:
    return bool(_LATIN.search(text))


def latin_runs(text: str) -> List[Tuple[int, int]]:
    """The spans of ``text`` that are Latin words.

    A run is a stretch of Latin letters that may contain digits, apostrophes
    and hyphens inside it, so ``BNP Paribas`` is two runs and ``don't`` is one.
    """
    runs: List[Tuple[int, int]] = []
    start = None
    for i, char in enumerate(text):
        if _LATIN.match(char):
            if start is None:
                start = i
        elif start is not None and (char.isdigit() or char in "'’-"):
            continue
        else:
            if start is not None:
                runs.append((start, i))
                start = None
    if start is not None:
        runs.append((start, len(text)))
    return runs


def _neighbour_is_arabic(text: str, index: int) -> bool:
    """True when the nearest letter on either side of ``index`` is Arabic.

    Either side, not the first one found: in ``2026, بشرط`` the mark sits
    between a digit and an Arabic word, and that is an Arabic comma.
    """
    for step in (-1, 1):
        i = index + step
        while 0 <= i < len(text) and not text[i].isalnum():
            i += step
        if 0 <= i < len(text) and _ARABIC.match(text[i]):
            return True
    return False


def _fix_brackets(line: str) -> str:
    """Put a reversed bracket pair back the right way round.

    A line retyped right to left often comes out as ``)نص(``: the pair is
    balanced but the opening mark is on the wrong side. When the counts match
    and the closing mark comes first, every bracket in the line is flipped.
    """
    opens, closes = line.count("("), line.count(")")
    if opens != closes or opens == 0:
        return line
    first_open, first_close = line.find("("), line.find(")")
    if first_close == -1 or first_open == -1 or first_open < first_close:
        return line
    table = str.maketrans({"(": ")", ")": "("})
    return line.translate(table)


def normalize_rtl(text: str) -> str:
    """Clean the punctuation and brackets of a right-to-left line.

    A line with no Arabic in it is returned unchanged: the rules are about
    what Arabic typography wants, and applying them to English would be
    wrong.
    """
    if not text or not has_arabic(text):
        return text
    lines = []
    for line in text.split("\n"):
        if not has_arabic(line):
            lines.append(line)
            continue
        line = _fix_brackets(line)
        out = []
        for i, char in enumerate(line):
            if char in ARABIC_PUNCT and _neighbour_is_arabic(line, i):
                out.append(ARABIC_PUNCT[char])
            else:
                out.append(char)
        line = "".join(out)
        line = _SPACE_BEFORE.sub(r"\1", line)
        line = _SPACE_AFTER_ARABIC.sub(r"\1 ", line)
        lines.append(line)
    return "\n".join(lines)


def isolate_latin(text: str) -> str:
    """Wrap each Latin run in a left-to-right mark.

    Inside an Arabic line the marks tell the shaper where a Latin run starts
    and stops, which is what keeps ``BNP Paribas`` in one piece and in the
    right order next to Arabic words. The marks are zero width, so the line
    measures the same as it did before.

    The text that comes back is not the text that went in. Measure and write
    this string, not the original.
    """
    if not text or not has_arabic(text) or not has_latin(text):
        return text
    out: List[str] = []
    cursor = 0
    for start, end in latin_runs(text):
        out.append(text[cursor:start])
        out.append(LRM + text[start:end] + LRM)
        cursor = end
    out.append(text[cursor:])
    return "".join(out)
