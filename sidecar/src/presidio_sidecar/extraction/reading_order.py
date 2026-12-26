"""The order in which the words of a page are read, and where their lines run.

The page decides: a line can run in any direction, and only its own direction tells
which word comes next and which line follows.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from itertools import pairwise
from typing import TYPE_CHECKING, Any, Final

from ..text_direction import Box, slant, turned
from .ocr import OcrWord

if TYPE_CHECKING:
    from ..pdf_text import PdfWord

#: From this :func:`slant` on (ten degrees), a line crosses the others, like a watermark.
_CROSSING: Final = 0.17
#: Words whose top or bottom edges differ by less stand in one row, as in PyMuPDF.
_ROW_TOLERANCE_PT: Final = 3


def words_in_reading_order(page: Any) -> list[PdfWord]:
    """The words of a PDF page, row by row.

    Lines in another direction than most of the page, such as a note in the margin, come
    after all others. In between, they would tear a row of the page apart.
    """

    from ..pdf_text import page_words

    words = page_words(page, sort=True)
    if all(word.turn == 0 and slant(word.direction) < _CROSSING for word in words):
        return words

    words.sort(key=lambda word: (word.block, word.line, word.number))
    rows: defaultdict[int, list[PdfWord]] = defaultdict(list)
    crossing: list[PdfWord] = []
    for word in words:
        (crossing if slant(word.direction) >= _CROSSING else rows[word.turn]).append(word)
    by_size = sorted(rows, key=lambda turn: (-sum(len(word.text) for word in rows[turn]), turn))
    # Each crossing line is read on its own, in the order of the file.
    return [word for turn in by_size for word in _in_rows(rows[turn], turn)] + crossing


def _in_rows(words: Iterable[PdfWord], turn: int) -> list[PdfWord]:
    """Row by row like ``get_text("words", sort=True)``, but as seen from the line."""

    seen: list[tuple[Box, PdfWord]] = [(turned(word.box, turn), word) for word in words]
    seen.sort(key=lambda item: (item[0][3], item[0][0]))
    rows: list[list[tuple[Box, PdfWord]]] = []
    top = bottom = 0.0
    for box, word in seen:
        if rows and (
            abs(box[1] - top) <= _ROW_TOLERANCE_PT or abs(box[3] - bottom) <= _ROW_TOLERANCE_PT
        ):
            rows[-1].append((box, word))
            top, bottom = min(top, box[1]), max(bottom, box[3])
        else:
            rows.append([(box, word)])
            _left, top, _right, bottom = box
    return [word for row in rows for _box, word in sorted(row, key=lambda item: item[0][0])]


def ocr_turn(words: Sequence[OcrWord], rotation: int = 0) -> int:
    """The ``turn`` of the text in a picture, such as a page that was scanned sideways.

    OCR reads such a picture as if it was upright, but it does not say so. The words of a
    line tell, because it lists them in reading order. ``rotation`` is how the PDF page
    turns the picture.
    """

    steps: Counter[int] = Counter()
    down = 0
    for first, second in pairwise(words):
        right, below = second.left - first.left, second.top - first.top
        if first.line_id != second.line_id:
            down += (below > 0) - (below < 0)
            continue
        height = min(first.top + first.height, second.top + second.height)
        width = min(first.left + first.width, second.left + second.width)
        if 2 * (height - max(first.top, second.top)) >= min(first.height, second.height):
            steps[0 if right >= 0 else 180] += 1
        elif 2 * (width - max(first.left, second.left)) >= min(first.width, second.width):
            steps[90 if below >= 0 else 270] += 1
    if not steps and 2 * sum(word.height > word.width for word in words) > len(words):
        # Single words do not tell whether they run up or down. Most likely, only the view
        # of an upright page was turned.
        return rotation
    turn = max((0, 90, 180, 270), key=lambda turn: steps[turn])
    # In Arabic or Hebrew, the words of an upright line follow each other to the left.
    return 0 if turn == 180 and down >= 0 else turn


__all__ = ["ocr_turn", "words_in_reading_order"]
