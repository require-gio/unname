"""Rewrite the content of a PDF page so that it can be edited, without changing how it looks.

:func:`place_lines` gives every line its own position. A program can also place a line relative
to the one before it (``Td``, ``T*``, ``'``). When MuPDF removes text or cleans a page, it can
lose such a step, and all following lines move. With an absolute position (``Tm``) for each
line, there is nothing to lose.

:func:`in_points` is for the few pages that have a unit of their own, such as large plans.

:func:`without_marks` leaves out what hidden layers paint, and the notes about the content.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from typing import Final

import fitz
import regex

#: Strings can contain parentheses and operators, so they have to be read as a whole.
_TOKEN: Final = regex.compile(
    rb"%[^\r\n]*"
    rb"|(?P<string>\((?:[^()\\]++|\\.|(?&string))*+\))"
    rb"|<<|>>|<[^<>]*>|[\[\]{}]"
    rb"|/[^\s\0()<>\[\]{}/%]*"
    rb"|[^\s\0()<>\[\]{}/%]+",
    regex.DOTALL,
)
_OPERATOR: Final = regex.compile(rb"[A-Za-z'\"][A-Za-z0-9*'\"]*")
#: Not operators, although they look like one.
_CONSTANTS: Final = frozenset({b"true", b"false", b"null"})
#: The data of an inline image ends here.
_IMAGE_END: Final = regex.compile(rb"\sEI(?=[\s\0]|$)")
#: Without a mark, the content does not have to be taken apart.
_MARK: Final = regex.compile(rb"\b(?:B[DM]C|[DM]P)\b")
#: What a hidden layer must not do. A path can still limit what is painted after it.
_PAINT_PATH: Final = frozenset({b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"S", b"s"})
_PAINT: Final = frozenset({b"Tj", b"TJ", b"Do", b"sh", b"BI"})
_NEXT_LINE: Final = frozenset({b"'", b'"'})

_Matrix = tuple[float, float, float, float, float, float]
_START: Final[_Matrix] = (1, 0, 0, 1, 0, 0)


def place_lines(page: fitz.Page) -> fitz.Page:
    """Rewrites the content of the page, including the forms it uses."""

    document = page.parent
    for form in [item[0] for item in page.get_xobjects()]:
        document.update_stream(form, with_line_positions(document.xref_stream(form)))
    return _with_content(page, with_line_positions(page.read_contents()))


def in_points(page: fitz.Page) -> fitz.Page:
    """The page without a ``UserUnit``, but in the same size.

    PyMuPDF reads coordinates in points. It writes them in the unit of the page, so everything
    that is drawn would end up in another place.
    """

    document = page.parent
    kind, value = document.xref_get_key(page.xref, "UserUnit")
    if kind not in ("int", "float") or float(value) == 1:
        return page
    unit = float(value)
    media, crop = page.mediabox, page.cropbox
    page.wrap_contents()
    scale = _number(unit)
    page = _with_content(page, b"q %b 0 0 %b 0 0 cm\n%b\nQ" % (scale, scale, page.read_contents()))
    document.xref_set_key(page.xref, "UserUnit", "null")
    page.set_mediabox(media * unit)
    if (crop.width, crop.height) != (media.width, media.height):
        page.set_cropbox(crop * unit)
    return document.load_page(page.number)


def _with_content(page: fitz.Page, content: bytes) -> fitz.Page:
    document = page.parent
    xref = document.get_new_xref()
    document.update_object(xref, "<<>>")
    document.update_stream(xref, content, new=True)
    document.xref_set_key(page.xref, "Contents", f"{xref} 0 R")
    return document.load_page(page.number)


def with_line_positions(content: bytes) -> bytes:
    """The same content, but with ``Tm`` instead of all relative text positions."""

    parts: list[bytes] = []
    line, leading = _START, 0.0
    saved: list[float] = []
    for operands, operator in instructions(content):
        if operator == b"q":
            saved.append(leading)
        elif operator == b"Q" and saved:
            leading = saved.pop()
        elif operator == b"TL":
            (leading,) = _numbers(operands, 1)
        elif operator == b"BT":
            line = _START
            parts += (b"BT", _position(line))
            continue
        elif operator == b"Tm":
            line = _numbers(operands, 6)  # type: ignore[assignment]
        elif operator in (b"Td", b"TD"):
            x, y = _numbers(operands, 2)
            if operator == b"TD":
                leading = -y
                parts.append(b"%s TL" % _number(leading))
            line = _moved(line, x, y)
            parts.append(_position(line))
            continue
        elif operator in (b"T*", b"'", b'"'):
            line = _moved(line, 0, -leading)
            if operator == b'"':
                parts.append(b"%s Tw %s Tc" % (operands[0], operands[1]))
            parts.append(_position(line))
            if operator != b"T*":
                parts.append(operands[-1] + b" Tj")
            continue
        parts.append(b" ".join((*operands, operator)))
    return b"\n".join(parts)


def without_marks(
    content: bytes,
    mark: Callable[[Sequence[bytes]], tuple[bool, bytes | None]],
    is_hidden: Callable[[bytes], bool],
) -> bytes:
    """The same content without hidden layers and without marks.

    A mark tells which layer or paragraph a part of the content belongs to, or describes it.
    ``mark`` returns for its operands whether this is a hidden layer, and the text that the
    mark gives to its glyphs. The review shows this text, so only marks with one are kept.
    ``is_hidden`` tells the same for the name of a form or an image.
    """

    parts: list[bytes] = []
    marks: list[tuple[bool, bool]] = []
    for operands, operator in instructions(content):
        hidden = any(hides for hides, _kept in marks)
        if operator == b"Do" and operands and is_hidden(operands[-1]):
            continue
        if operator in (b"BDC", b"BMC"):
            hides, text = mark(operands) if operator == b"BDC" and operands else (False, None)
            kept = text is not None and not hidden and not hides
            if kept:
                parts.append(b"/Span <</ActualText %b>> BDC" % text)
            marks.append((hides, kept))
        elif operator == b"EMC":
            if marks and marks.pop()[1]:
                parts.append(operator)
        elif operator in (b"MP", b"DP"):
            continue
        elif hidden and operator in _PAINT_PATH:
            parts.append(b"n")
        elif hidden and operator in _NEXT_LINE:
            parts.append(b"T*")
        elif not hidden or (operator not in _PAINT and not operator.startswith(b"ID")):
            parts.append(b" ".join((*operands, operator)))
    parts += [b"EMC" for _hides, kept in marks if kept]
    return b"\n".join(parts)


def has_marks(content: bytes) -> bool:
    return _MARK.search(content) is not None


def instructions(content: bytes) -> Iterator[tuple[list[bytes], bytes]]:
    operands: list[bytes] = []
    depth = position = 0
    while (match := _TOKEN.search(content, position)) is not None:
        token, position = match.group(), match.end()
        if token.startswith(b"%"):
            continue
        depth += (token in (b"[", b"<<")) - (token in (b"]", b">>"))
        if depth or token in _CONSTANTS or not _OPERATOR.fullmatch(token):
            operands.append(token)
            continue
        if token == b"ID":
            end = _IMAGE_END.search(content, position)
            position = len(content) if end is None else end.end()
            token = content[match.start() : position]
        yield operands, token
        operands = []


def _numbers(operands: Sequence[bytes], count: int) -> tuple[float, ...]:
    if len(operands) < count:
        raise ValueError("PDF-Textposition ist unvollstaendig.")
    return tuple(float(value) for value in operands[-count:])


def _moved(line: _Matrix, x: float, y: float) -> _Matrix:
    a, b, c, d, e, f = line
    return (a, b, c, d, a * x + c * y + e, b * x + d * y + f)


def _position(line: _Matrix) -> bytes:
    return b" ".join(map(_number, line)) + b" Tm"


def _number(value: float) -> bytes:
    return f"{value:.6f}".rstrip("0").rstrip(".").encode()


__all__ = [
    "has_marks",
    "in_points",
    "instructions",
    "place_lines",
    "with_line_positions",
    "without_marks",
]
