"""Words and characters of a PDF page, with the direction their lines run in.

With small glyph heights, PyMuPDF mirrors the boxes of upside-down text at the baseline,
so that they cover the line above instead. It also makes every box as high as the font size.
The Type 3 fonts of payroll and bank printouts are drawn much smaller than their size says, so
these boxes reach into the lines above and below. Here, every box fits its text.
"""

from __future__ import annotations

import weakref
from bisect import bisect_left, bisect_right
from collections.abc import Iterator, Mapping, Sequence
from typing import Any, Final, NamedTuple

import fitz

from .text_direction import SLANTED, Box, quarter_turn, slant, turned, turned_back

# Redactions in PyMuPDF remove every character with a non-empty bounding-box
# overlap. The compact glyph geometry prevents closely adjacent lines from being
# cut off by the redaction box of the target line, and :func:`fitting_box` relies on it.
# This setting is process-wide; setting it to ``True`` is therefore deterministic even
# for parallel jobs.
fitz.TOOLS.set_small_glyph_heights(True)

#: Below this share of the font size, the letters of a Type 3 font do not fill their boxes.
_FLAT: Final = 0.7
#: Space above and below the letters, as a share of their height.
_FLAT_MARGIN: Final = 0.08


class PdfWord(NamedTuple):
    """Like a word of ``page.get_text("words")``, and where its line runs."""

    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    block: int
    line: int
    number: int
    direction: tuple[float, float]

    @property
    def box(self) -> Box:
        return self[:4]

    @property
    def turn(self) -> int:
        return quarter_turn(self.direction)


class Character(NamedTuple):
    text: str
    origin: tuple[float, float]
    #: On the unrotated page, like the origin.
    box: Box
    #: Number of the text line it belongs to, and where that line runs.
    line: int
    direction: tuple[float, float]

    @property
    def turn(self) -> int:
        return quarter_turn(self.direction)


def page_words(page: fitz.Page, *, sort: bool = False, annotations: bool = True) -> list[PdfWord]:
    """The words of a page, in the order of its content or sorted into rows.

    Without ``annotations``, those of form fields and notes are left out.
    """

    flags = fitz.TEXTFLAGS_WORDS
    textpage = page.get_textpage(flags=flags) if annotations else _content(page, flags)
    directions = _line_directions(textpage)
    flat = has_flat_fonts(page)
    # Few pages need their spans. To read those takes longer than all else.
    spans = _spans(textpage) if flat or any(map(_is_upside_down, directions.values())) else {}
    words: list[PdfWord] = []
    for word in page.get_text("words", textpage=textpage, sort=sort):
        direction = directions.get((word[5], word[6]), (1.0, 0.0))
        box = word[:4]
        if flat or _is_upside_down(direction):
            # Words of one line can differ in their baseline, like a code among the words
            # of a scan. The span that covers most of the word tells.
            span = _span_of(word, spans[word[5], word[6]], quarter_turn(direction))
            box = fitting_box(box, span["origin"], direction, span if flat else None)
        words.append(PdfWord(*box, *word[4:8], direction))
    return words


def _span_of(word: Sequence[Any], spans: Sequence[dict[str, Any]], turn: int) -> dict[str, Any]:
    start, _y0, end, _y1 = turned(word[:4], turn)

    def shared(span: dict[str, Any]) -> float:
        x0, _y0, x1, _y1 = turned(span["bbox"], turn)
        return min(x1, end) - max(x0, start)

    return max(spans, key=shared)


def has_flat_fonts(page: fitz.Page) -> bool:
    """Whether the page has fonts whose size may say nothing about their height."""

    return any(font[2] == "Type3" for font in page.get_fonts(full=True))


def flatness(span: Mapping[str, Any]) -> float:
    """The height of the letters as a share of the font size, 1 unless they are much lower."""

    height = span["ascender"] - span["descender"]
    return height if 0 < height < _FLAT else 1.0


def _line_directions(textpage: fitz.TextPage) -> dict[tuple[int, int], tuple[float, float]]:
    """Where each line runs, by the numbers of its block and of the line in it."""

    return {
        (block_number, number): (line.m_internal.dir.x, line.m_internal.dir.y)
        for block_number, block in enumerate(textpage.this)
        if block.m_internal.type == fitz.mupdf.FZ_STEXT_BLOCK_TEXT
        for number, line in enumerate(block)
    }


def _spans(textpage: fitz.TextPage) -> dict[tuple[int, int], list[dict[str, Any]]]:
    return {
        (block["number"], number): line["spans"]
        for block in textpage.extractDICT()["blocks"]
        for number, line in enumerate(block.get("lines", ()))
    }


def page_characters(
    page: fitz.Page, *, annotations: bool = True, spaces: bool = False
) -> list[Character]:
    """The characters of a page, in the order of its content; ``spaces`` adds those as well.

    Without ``annotations``, those of form fields and notes are left out.
    """

    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    textpage = page.get_textpage(flags=flags) if annotations else _content(page, flags)
    flat = has_flat_fonts(page)
    characters: list[Character] = []
    number = 0
    for block in textpage.extractRAWDICT()["blocks"]:
        for line in block.get("lines", ()):
            number += 1
            direction = line["dir"]
            pairs = ((span, char) for span in line["spans"] for char in span["chars"])
            for span, char in pairs:
                if char["c"].strip() or (spaces and not char.get("synthetic", True)):
                    origin = char["origin"]
                    box = fitting_box(char["bbox"], origin, direction, span if flat else None)
                    characters.append(Character(char["c"], origin, box, number, direction))
                elif char.get("synthetic", True):
                    # The file has no space here, like between the cells of a table.
                    number += 1
    return characters


def _content(page: fitz.Page, flags: int) -> fitz.TextPage:
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    try:
        textpage = fitz.TextPage(page.get_displaylist(annots=False).get_textpage(flags))
        # PyMuPDF only accepts a text page that knows its page.
        textpage.parent = weakref.proxy(page)
        return textpage
    finally:
        if rotation:
            page.set_rotation(rotation)


def _is_upside_down(direction: Sequence[float]) -> bool:
    return direction[0] == -1


def fitting_box(
    box: Any,
    origin: Sequence[float],
    direction: Sequence[float],
    span: Mapping[str, Any] | None = None,
) -> Box:
    """The box from PyMuPDF, moved to its text if the line is upside down.

    With a ``span`` of a page with flat fonts, it is also as low as the letters.
    """

    if _is_upside_down(direction):
        x0, y0, x1, y1 = box
        box = (x0, 2 * origin[1] - y1, x1, 2 * origin[1] - y0)
    # A slanted line needs its whole box, because its letters are at different heights.
    if span is None or (height := flatness(span)) == 1.0 or slant(direction) > SLANTED:
        return box
    turn = quarter_turn(direction)
    x0, _y0, x1, _y1 = turned(box, turn)
    baseline = turned((*origin, *origin), turn)[1]
    margin = height * _FLAT_MARGIN
    return turned_back(
        (
            x0,
            baseline - (span["ascender"] + margin) * span["size"],
            x1,
            baseline - (span["descender"] - margin) * span["size"],
        ),
        turn,
    )


def characters_in(
    characters: Sequence[Character], places: Sequence[Sequence[float]]
) -> Iterator[list[Character]]:
    """For each place, the characters that stand in it with their middle."""

    middles = sorted(
        ((char.box[1] + char.box[3]) / 2, index) for index, char in enumerate(characters)
    )
    heights = [middle for middle, _index in middles]
    for x0, y0, x1, y1 in places:
        rows = middles[bisect_left(heights, y0) : bisect_right(heights, y1)]
        found = (characters[index] for index in sorted(index for _middle, index in rows))
        yield [char for char in found if x0 <= (char.box[0] + char.box[2]) / 2 <= x1]


__all__ = [
    "Character",
    "PdfWord",
    "characters_in",
    "fitting_box",
    "flatness",
    "has_flat_fonts",
    "page_characters",
    "page_words",
]
