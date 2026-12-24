"""Words and characters of a PDF page, with the direction their lines run in.

With small glyph heights, PyMuPDF mirrors the boxes of upside-down text at the baseline,
so that they cover the line above instead. Here, every box fits its text.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterator, Sequence
from typing import Any, NamedTuple

import fitz

from .text_direction import Box, quarter_turn

# Redactions in PyMuPDF remove every character with a non-empty bounding-box
# overlap. The compact glyph geometry prevents closely adjacent lines from being
# cut off by the redaction box of the target line, and :func:`fitting_box` relies on it.
# This setting is process-wide; setting it to ``True`` is therefore deterministic even
# for parallel jobs.
fitz.TOOLS.set_small_glyph_heights(True)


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


def page_words(page: fitz.Page, *, sort: bool = False) -> list[PdfWord]:
    """The words of a page, in the order of its content or sorted into rows."""

    textpage = page.get_textpage(flags=fitz.TEXTFLAGS_WORDS)
    lines = {
        (block["number"], number): line
        for block in textpage.extractDICT()["blocks"]
        for number, line in enumerate(block.get("lines", ()))
    }
    words: list[PdfWord] = []
    for word in page.get_text("words", textpage=textpage, sort=sort):
        line = lines.get((word[5], word[6]))
        direction = line["dir"] if line else (1.0, 0.0)
        box = word[:4]
        if line and _is_upside_down(direction):
            # Words of one line can differ in their baseline, like a code among the words
            # of a scan. The span that covers most of the word tells.
            span = max(
                line["spans"],
                key=lambda span: min(span["bbox"][2], word[2]) - max(span["bbox"][0], word[0]),
            )
            box = fitting_box(box, span["origin"], direction)
        words.append(PdfWord(*box, *word[4:8], direction))
    return words


def page_characters(page: fitz.Page, *, annotations: bool = True) -> list[Character]:
    """The characters of a page except spaces, in the order of its content.

    Without ``annotations``, those of form fields and notes are left out.
    """

    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    textpage = page.get_textpage(flags=flags) if annotations else _content(page, flags)
    characters: list[Character] = []
    number = 0
    for block in textpage.extractRAWDICT()["blocks"]:
        for line in block.get("lines", ()):
            number += 1
            direction = line["dir"]
            for char in (char for span in line["spans"] for char in span["chars"]):
                if char["c"].strip():
                    origin = char["origin"]
                    box = fitting_box(char["bbox"], origin, direction)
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
        return fitz.TextPage(page.get_displaylist(annots=False).get_textpage(flags))
    finally:
        if rotation:
            page.set_rotation(rotation)


def _is_upside_down(direction: Sequence[float]) -> bool:
    return direction[0] == -1


def fitting_box(box: Any, origin: Sequence[float], direction: Sequence[float]) -> Box:
    """The box from PyMuPDF, moved to its text if the line is upside down."""

    if not _is_upside_down(direction):
        return box
    x0, y0, x1, y1 = box
    return (x0, 2 * origin[1] - y1, x1, 2 * origin[1] - y0)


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
    "page_characters",
    "page_words",
]
