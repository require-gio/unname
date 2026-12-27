"""Put the replacements of a PDF page where the original texts were in its content.

PyMuPDF adds everything it draws at the end of a page. A program that reads the file in the
order of its content, such as many AI services, then finds "Von:" and "IBAN:" without a value,
and all replacements after the last line. :func:`put_in_order` moves each one in front of the
text that followed the original. If the page looked different afterwards, it stays as it was.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

import fitz
import numpy as np

from .pdf_content import instructions, with_line_positions
from .pdf_text import Character

#: What a replacement must not take over from the text around it.
_TEXT_STATE: Final = b"0 Tc 0 Tw 100 Tz 0 Ts 0 Tr"
_PAINT_PATH: Final = frozenset({b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"S", b"s", b"n"})
_BUILD_PATH: Final = frozenset({b"m", b"l", b"c", b"v", b"y", b"h", b"re"})
#: How much a pixel may differ (of 255), for rounding at the edges of letters.
_PIXEL_TOLERANCE: Final = 48
#: How far a position may be off, as a part of the font size.
_LINE_TOLERANCE: Final = 0.1
_GAP_TOLERANCE: Final = 0.35


@dataclass(frozen=True, slots=True)
class Drawing:
    """A replacement as drawn at the end of the page."""

    #: What it covers on the unrotated page.
    cover: tuple[float, float, float, float]
    streams: tuple[int, ...]
    #: Where the removed text began, and the first letter after it that is still there.
    start: tuple[float, float]
    following: tuple[float, float] | None


@dataclass(frozen=True, slots=True)
class _Place:
    """A position in the content before which something can be drawn."""

    index: int
    matrix: fitz.Matrix
    clips: tuple[fitz.Rect | None, ...]

    def shows(self, cover: fitz.Rect) -> bool:
        return all(clip is not None and clip.contains(cover) for clip in self.clips)


@dataclass(slots=True)
class _Line:
    """Text from one ``Tm`` to the next."""

    place: _Place
    outer: tuple[_Place, ...]
    #: From the space of the text to the page.
    matrix: fitz.Matrix
    text: fitz.Matrix
    in_mark: bool
    size: float = 0
    #: Position of a ``TJ``, of a number in it and the width of the gap it leaves.
    gaps: list[tuple[int, int, float]] = field(default_factory=list)


def neighbours(
    characters: Sequence[Character], removed: Sequence[bool], rect: Sequence[float]
) -> tuple[tuple[float, float], tuple[float, float] | None] | None:
    """Start of the gap that contains ``rect``, and the first character kept after it."""

    box = fitz.Rect(rect)
    inside = [
        index for index, char in enumerate(characters) if removed[index] and _middle(char) in box
    ]
    if not inside:
        return None
    first, last = inside[0], inside[-1]
    # Two replacements without anything between them share one gap.
    while first and removed[first - 1] and characters[first - 1].line == characters[first].line:
        first -= 1
    following = next(
        (
            char.origin
            for char, gone in zip(characters[last:], removed[last:], strict=True)
            if not gone
        ),
        None,
    )
    return characters[first].origin, following


def missing(before: Sequence[Character], after: Sequence[Character]) -> list[bool]:
    """Which of the characters are no longer there."""

    # Rounding can put the same position into the next step.
    left = {
        (char.text, round(char.origin[0] * 10) + x, round(char.origin[1] * 10) + y)
        for char in after
        for x in (-1, 0, 1)
        for y in (-1, 0, 1)
    }
    return [
        (char.text, round(char.origin[0] * 10), round(char.origin[1] * 10)) not in left
        for char in before
    ]


def _middle(char: Character) -> fitz.Point:
    x0, y0, x1, y1 = char.box
    return fitz.Point((x0 + x1) / 2, (y0 + y1) / 2)


def put_in_order(page: fitz.Page, before: Sequence[int], drawings: Sequence[Drawing]) -> bool:
    """Moves the drawings of an unrotated page. ``before`` is the content without them."""

    document = page.parent
    contents = page.get_contents()
    old = b"\n".join(document.xref_stream(xref) for xref in before)
    parts = [[*operands, operator] for operands, operator in instructions(with_line_positions(old))]
    lines = _lines(parts)
    to_content = ~page.transformation_matrix
    inserts: dict[int, list[bytes]] = {}
    splits: dict[int, list[tuple[int, bytes]]] = {}
    used: dict[tuple[int, int], tuple[float, float]] = {}
    rest: list[bytes] = []
    for drawing in drawings:
        stream = b"\n".join(document.xref_stream(xref) for xref in drawing.streams)
        cover = (fitz.Rect(drawing.cover) * to_content).normalize()
        line = None
        if drawing.following is not None:
            following = fitz.Point(drawing.following) * to_content
            line = _line_at(lines, following)
        if line is None:
            rest.append(stream)
            continue
        inverse = ~line.matrix
        end = following * inverse
        if end.x > _LINE_TOLERANCE * line.size:
            # The text before the gap belongs to the same line.
            width = end.x - (fitz.Point(drawing.start) * to_content * inverse).x
            others = {gap for gap, start in used.items() if start != drawing.start}
            gap = _gap(line, width, others)
            if gap is None or line.in_mark or not line.place.shows(cover):
                rest.append(stream)
                continue
            origin = following * ~line.place.matrix
            position = fitz.Matrix(*tuple(line.text)[:4], origin.x, origin.y)
            piece = b"ET\n%b\nBT\n%b Tm" % (
                _isolated(stream, line.place.matrix),
                _numbers(position),
            )
            used[gap] = drawing.start
            splits.setdefault(gap[0], []).append((gap[1], piece))
            continue
        # A clip of the following text, like that of a table cell, would hide the drawing.
        if line.place.shows(cover) and not line.in_mark:
            place = line.place
            piece = b"ET\n%b\nBT" % _isolated(stream, place.matrix)
        else:
            outer = next((item for item in reversed(line.outer) if item.shows(cover)), None)
            if outer is None:
                rest.append(stream)
                continue
            place = outer
            piece = _isolated(stream, place.matrix)
        inserts.setdefault(place.index, []).append(piece)
    if len(rest) == len(drawings):
        return False
    output: list[bytes] = []
    for index, part in enumerate(parts):
        output += inserts.get(index, ())
        output.append(_split(part, splits[index]) if index in splits else b" ".join(part))
    picture = _pixels(page)
    xref = document.get_new_xref()
    document.update_object(xref, "<<>>")
    document.update_stream(xref, b"\n".join((*output, *rest)), new=True)
    document.xref_set_key(page.xref, "Contents", f"{xref} 0 R")
    changed = _pixels(page)
    if picture.shape == changed.shape and np.abs(picture - changed).max() <= _PIXEL_TOLERANCE:
        return True
    references = " ".join(f"{item} 0 R" for item in contents)
    document.xref_set_key(page.xref, "Contents", f"[{references}]")
    return False


def _pixels(page: fitz.Page) -> np.ndarray:
    pixmap = page.get_pixmap(colorspace=fitz.csGRAY, annots=False)
    return np.frombuffer(pixmap.samples, dtype=np.uint8).astype(np.int16)


def _lines(parts: Sequence[Sequence[bytes]]) -> list[_Line]:
    lines: list[_Line] = []
    matrix, clips = fitz.Matrix(1, 0, 0, 1, 0, 0), ()
    size = scale = 1.0
    # A place before each open "q", from the outside in.
    saved: list[tuple[_Place, float, float]] = []
    path: list[fitz.Rect | None] = []
    clipping = in_text = False
    marks = 0
    for index, part in enumerate(parts):
        operator, operands = part[-1], part[:-1]
        if operator == b"q":
            saved.append((_Place(index, matrix, clips), size, scale))
        elif operator == b"Q" and saved:
            place, size, scale = saved.pop()
            matrix, clips = place.matrix, place.clips
        elif operator == b"cm":
            matrix = fitz.Matrix(*map(float, operands[-6:])) * matrix
        elif operator in _BUILD_PATH:
            path.append(_rectangle(operands, matrix) if operator == b"re" else None)
        elif operator in (b"W", b"W*"):
            clipping = True
        elif operator in _PAINT_PATH:
            if clipping:
                clips = (*clips, path[0] if len(path) == 1 else None)
            path, clipping = [], False
        elif operator == b"BT":
            in_text, marks = True, 0
        elif operator == b"ET":
            in_text = False
        elif operator in (b"BDC", b"BMC"):
            marks += 1
        elif operator == b"EMC":
            marks -= 1
        elif operator == b"Tf":
            size = float(operands[-1])
        elif operator == b"Tz":
            scale = float(operands[-1]) / 100
        elif operator == b"Tm" and in_text:
            text = fitz.Matrix(*map(float, operands[-6:]))
            outer = tuple(place for place, _size, _scale in saved)
            place = _Place(index, matrix, clips)
            lines.append(_Line(place, outer, text * matrix, text, marks != 0))
        elif operator in (b"Tj", b"TJ") and in_text and lines:
            line = lines[-1]
            line.size = line.size or abs(size)
            line.in_mark = line.in_mark or marks != 0
            for number, operand in enumerate(operands):
                if operand[:1] in b"+-.0123456789":
                    width = -float(operand) / 1000 * size * scale
                    line.gaps.append((index, number, width))
    return [line for line in lines if line.size]


def _rectangle(operands: Sequence[bytes], matrix: fitz.Matrix) -> fitz.Rect | None:
    if matrix.b or matrix.c:
        return None
    x, y, width, height = map(float, operands[-4:])
    corners = fitz.Point(x, y) * matrix, fitz.Point(x + width, y + height) * matrix
    return fitz.Rect(*corners).normalize()


def _line_at(lines: Sequence[_Line], point: fitz.Point) -> _Line | None:
    """The line that contains the letter at this point."""

    best: tuple[float, _Line] | None = None
    for line in lines:
        if not line.matrix.a * line.matrix.d - line.matrix.b * line.matrix.c:
            continue
        place = point * ~line.matrix
        tolerance = _LINE_TOLERANCE * line.size
        if abs(place.y) > tolerance or place.x < -tolerance:
            continue
        if best is None or place.x < best[0]:
            best = place.x, line
    return None if best is None else best[1]


def _gap(line: _Line, width: float, used: set[tuple[int, int]]) -> tuple[int, int] | None:
    found = [
        (abs(gap - width), index, number)
        for index, number, gap in line.gaps
        if (index, number) not in used and abs(gap - width) <= _GAP_TOLERANCE * line.size
    ]
    # Of two equal gaps, the first: the drawings come in the order of the text.
    return min(found)[1:] if found else None


def _split(part: Sequence[bytes], pieces: Sequence[tuple[int, bytes]]) -> bytes:
    """A ``TJ`` with drawings instead of some of its gaps."""

    output: list[bytes] = []
    start = 0
    for number, piece in sorted(pieces, key=lambda piece: piece[0]):
        output += (b" ".join((*part[start:number], b"] TJ")), piece)
        start = number + 1
        output.append(b"[")
    output.append(b" ".join(part[start:]))
    return b"\n".join(output)


def _isolated(stream: bytes, matrix: fitz.Matrix) -> bytes:
    return b"q\n%b cm\n%b\n%b\nQ" % (_numbers(~matrix), _TEXT_STATE, stream)


def _numbers(matrix: fitz.Matrix) -> bytes:
    return b" ".join(f"{value:.6f}".encode() for value in matrix)


__all__ = ["Drawing", "missing", "neighbours", "put_in_order"]
