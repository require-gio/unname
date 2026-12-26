"""Where masked text stood between two words that now follow each other.

PDF text and OCR continue after a masked place as if nothing had been there: "Anna" and
"Huber" on both sides of a masked "Kronkraft" read like the "Anna Huber" that was masked
elsewhere. The check of a saved PDF must not take them for a value that was overlooked,
or the document could not be saved.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from itertools import islice, pairwise
from typing import TYPE_CHECKING, Final

import fitz

from .extraction.reading_order import ocr_turn
from .pdf_text import Character, page_characters
from .placement import same_line
from .text_direction import turned, turned_back

if TYPE_CHECKING:
    from .extraction.ocr import OcrWord

#: MuPDF can move a character by a fraction of a point when it rewrites a page.
_SHIFT_PT: Final = 0.05


def pdf_text_with_gaps(
    readings: Sequence[str],
    page: fitz.Page,
    source: fitz.Page,
    places: Sequence[fitz.Rect],
    *,
    tolerance: float = _SHIFT_PT,
) -> list[str]:
    """Readings of a page, with a NUL character wherever masked text is gone.

    ``places`` is where ``source`` lost text, and ``tolerance`` how far the rest may have moved.
    """

    characters, original = page_characters(page), page_characters(source)
    positions = _positions(characters, original, tolerance)
    gaps: set[int] = set()
    for number, (first, second) in enumerate(pairwise(positions), start=1):
        left, right = characters[number - 1 : number + 1]
        parted = False
        if first is not None and second is not None:
            parted = _parted(original[first : second + 1], places)
        elif first is None and second is None and left.line != right.line:
            # The text layer of a scan has no source, only a layout. Its words are written
            # one by one, so the line always breaks where one of them is gone.
            parted = bool(_between(left, right, places))
        if parted:
            gaps.add(number)
    letters = "".join(char.text for char in characters)
    return [_with_gaps(reading, letters, gaps) for reading in readings]


def ocr_text_with_gaps(words: Sequence[OcrWord], places: Sequence[fitz.Rect]) -> str:
    """The recognized words, with a NUL character wherever masked text is gone.

    ``places`` are in the pixels of the image, like the words.
    """

    turn = ocr_turn(words)
    return words_with_gaps(
        [
            (
                word.text,
                (word.left, word.top, word.left + word.width, word.top + word.height),
                turn,
            )
            for word in words
        ],
        places,
    )


def words_with_gaps(
    words: Sequence[tuple[str, Sequence[float], int]], places: Sequence[fitz.Rect]
) -> str:
    """Words that only have a layout, with a NUL character wherever masked text is gone.

    Each one has its box and the ``turn`` of its line.
    """

    parts = [text for text, _box, _turn in words[:1]]
    for (_text, left, turn), (text, right, _turn) in pairwise(words):
        if _places_between(*_seen([left, right], turn), _seen(places, turn)):
            parts.append("\0")
        parts.append(text)
    return " ".join(parts)


def _positions(
    characters: Sequence[Character], original: Sequence[Character], tolerance: float
) -> list[int | None]:
    """Where each character stands in the source, ``None`` if the export wrote it.

    Masking changes neither the order nor the place of the other characters.
    """

    known: defaultdict[str, list[int]] = defaultdict(list)
    for index, char in enumerate(original):
        known[char.text].append(index)
    positions: list[int | None] = []
    last = -1
    for char in characters:
        same = known[char.text]
        position = next(
            (
                index
                for index in islice(same, bisect_right(same, last), None)
                if abs(original[index].origin[0] - char.origin[0]) <= tolerance
                and abs(original[index].origin[1] - char.origin[1]) <= tolerance
            ),
            None,
        )
        positions.append(position)
        last = last if position is None else position
    return positions


def _parted(text: Sequence[Character], places: Sequence[fitz.Rect]) -> bool:
    """Whether masked text parts the first and the last of these source characters.

    It has to stand between them in the file, which other programs extract, and on the
    page. Each one alone could hide a value that was overlooked: A file can store a table
    row by row, and then "Anna" above "Huber" is one name whatever stood in the next cell.
    """

    left, *between, right = text
    if not between:
        return False
    return (
        (between[0].line == left.line and _masked(between[:1], places))
        or (between[-1].line == right.line and _masked(between[-1:], places))
        or _masked(between, _between(left, right, places))
    )


def _masked(text: Sequence[Character], places: Sequence[fitz.Rect]) -> bool:
    return any(
        place.x0 < x1 and x0 < place.x1 and place.y0 < y1 and y0 < place.y1
        for place in places
        for x0, y0, x1, y1 in (char.box for char in text)
    )


def _between(left: Character, right: Character, places: Sequence[fitz.Rect]) -> list[fitz.Rect]:
    """The places between two characters, as seen from their line."""

    first, last = _seen([left.box, right.box], left.turn)
    between = _places_between(first, last, _seen(places, left.turn))
    return [fitz.Rect(turned_back(place, left.turn)) for place in between]


def _seen(boxes: Iterable[Sequence[float]], turn: int) -> list[fitz.Rect]:
    """The boxes as seen from a line with this ``turn``."""

    return [fitz.Rect(turned(box, turn)) for box in boxes]


def _places_between(
    left: fitz.Rect, right: fitz.Rect, places: Sequence[fitz.Rect]
) -> list[fitz.Rect]:
    """The places between two words of the page: on the same line or on a line in between.

    At the end of a line, a place could just as well belong to the next column.
    """

    # OCR often extends a word into the space beside it. Only its outer letter is certain.
    start = left.x0 + min(left.width, left.height) / 2
    end = right.x1 - min(right.width, right.height) / 2
    if same_line(left, right):
        return [
            place
            for place in places
            if start <= place.x0 and place.x1 <= end and same_line(left, place)
        ]
    start, end = sorted((start, end))
    return [
        place
        for place in places
        if left.y1 <= (place.y0 + place.y1) / 2 <= right.y0
        and place.x0 <= end
        and start <= place.x1
    ]


def _with_gaps(reading: str, letters: str, gaps: Collection[int]) -> str:
    """Put a NUL character in front of the numbered letters, not counting spaces."""

    if not gaps or "".join(reading.split()) != letters:
        return reading
    parts: list[str] = []
    number = 0
    for char in reading:
        if not char.isspace():
            if number in gaps:
                parts.append("\0")
            number += 1
        parts.append(char)
    return "".join(parts)
