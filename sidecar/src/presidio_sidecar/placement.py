"""Placement plan: where and how a replacement sits.

When saving, the PDF export removes the original text and then draws the
area and replacement text. *Where* the replacement text fits is decided by
a placement search in the line. The same calculation is needed by the
review view during Apply (dry-run) to overlay the result on the page image
without changing the PDF. To keep view and file consistent there is a
single function for this: :func:`plan_replacements`. Both calls see the same obstacles
(the page words that are not edited).

Typography: The replacement text is left-aligned at the
start of the span, on the baseline of the first affected text span, using
its size, color and font class (``sans``/``serif``/``mono``, normal or
bold → Base-14 ``helv``/``tiro``/``cour`` or ``hebo``/``tibo``/``cobo``).
The spans are read by :func:`page_styles` from the unmodified page – in
Apply as in saving. If no span (images, OCR words) a size from line height,
Helvetica and a baseline at line middle are used.

All geometry here is unrotated – the export also works with
(``set_rotation(0)``). Only the response to the view is rotated into the
display space (:func:`placement_out`). Text that is sideways on the unrotated
page is planned as seen from its line (:mod:`~presidio_sidecar.text_direction`),
so that the replacement runs in the same direction.

The module knows no export types; it works on any object that has
``rect``, ``replacement``, ``font_size``, ``fill`` and ``text_color``
(:class:`~presidio_sidecar.exporting.PdfRedaction`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any, Final, Protocol

import fitz

from .pdf_text import fitting_box, flatness, has_flat_fonts
from .text_direction import SLANTED, quarter_turn, slant, turned, turned_back

#: Font for replacement text when no reference exists on the page (Base-14 Helvetica).
PDF_REPLACEMENT_FONT: Final = "helv"
#: Font class and weight → Base-14 font used for export. The view uses
#: metrically equivalent web fonts (Arimo, Tinos, Cousine).
BASE14_FONTS: Final[dict[tuple[str, bool], str]] = {
    ("sans", False): "helv",
    ("sans", True): "hebo",
    ("serif", False): "tiro",
    ("serif", True): "tibo",
    ("mono", False): "cour",
    ("mono", True): "cobo",
}
#: Smallest readable font size for a replacement. Codes must mainly be on the
#: text layer (round-trip via a language model); they are readable enough for
#: the eye as is.
PDF_MIN_DRAWN_FONT_SIZE: Final = 2.5
#: Gap between replacement text and the next remaining word on the line.
PDF_TEXT_GAP: Final = 1.5
#: Baseline position without reference: line middle plus this fraction of
#: the font size.
_BASELINE_SHIFT: Final = 0.35
#: Above this luminance an original color on a white area is no longer
#: readable (white UI text, light text on dark logo); the code is then set
#: to black.
_MAX_TEXT_LUMINANCE: Final = 0.6
#: How far a baseline may miss the box of its line, for rounding.
_BASELINE_TOLERANCE: Final = 0.5
#: Characters missing in the Base-14 fonts that have a plain twin. An invented phone number
#: keeps them from the original, where Word sets them to avoid a line break.
_PLAIN_CHARACTERS: Final = str.maketrans(
    {"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2007": " ", "\u2009": " ", "\u202f": " "}
)

_BLACK: Final = (0.0, 0.0, 0.0)


@dataclass(frozen=True, slots=True)
class TextStyle:
    """A text span from the unmodified page (``get_text("dict")``), unrotated."""

    rect: tuple[float, float, float, float]
    #: As seen from the line (``turn``); ``None`` if a slanted line crosses its box.
    baseline: float | None
    size: float
    color: tuple[float, float, float]
    font: str
    bold: bool
    #: How far the line is turned clockwise on the unrotated page.
    turn: int = 0
    glyphless: bool = False

    def as_tuple(self) -> tuple[Any, ...]:
        """Compact representation for per-job cache (JSON)."""

        return (
            *self.rect,
            self.baseline,
            self.size,
            *self.color,
            self.font,
            self.bold,
            self.turn,
            self.glyphless,
        )

    @classmethod
    def from_tuple(cls, raw: Sequence[Any]) -> TextStyle:
        return cls(
            rect=(float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3])),
            baseline=None if raw[4] is None else float(raw[4]),
            size=float(raw[5]),
            color=(float(raw[6]), float(raw[7]), float(raw[8])),
            font=str(raw[9]),
            bold=bool(raw[10]),
            turn=int(raw[11]),
            glyphless=bool(raw[12]),
        )


def page_styles(page: fitz.Page) -> tuple[TextStyle, ...]:
    """The text spans of a page with baseline, size, color and font.

    Must run on the page *before* editing: after that the text is gone.
    Coordinates are unrotated like ``get_text("words")``.
    """

    styles: list[TextStyle] = []
    flat = has_flat_fonts(page)
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    for block in page.get_text("dict", flags=flags)["blocks"]:
        for line in block.get("lines", ()):
            turn, slanted = quarter_turn(line["dir"]), slant(line["dir"]) > SLANTED
            for span in line.get("spans", ()):
                if not str(span.get("text", "")).strip():
                    continue
                name = str(span.get("font", ""))
                font, bold = font_class(name, int(span.get("flags", 0)))
                height = flatness(span) if flat else 1.0
                box = fitting_box(span["bbox"], span["origin"], line["dir"], span if flat else None)
                x0, y0, x1, y1 = (float(value) for value in box)
                _x, baseline, _x, _y = turned((*span["origin"], *span["origin"]), turn)
                styles.append(
                    TextStyle(
                        rect=(x0, y0, x1, y1),
                        baseline=None if slanted else baseline,
                        size=float(span["size"]) * height,
                        color=fitz.sRGB_to_pdf(int(span.get("color", 0))),
                        font=font,
                        bold=bold,
                        turn=turn,
                        glyphless=name.rsplit("+", 1)[-1].casefold() == "glyphlessfont",
                    )
                )
    return tuple(styles)


def font_class(name: str, flags: int) -> tuple[str, bool]:
    """Determine font class (``sans``/``serif``/``mono``) and bold flag from name and flags.

    MuPDF flags (4 = serif, 8 = mono, 16 = bold) are missing for some embedded fonts;
    the name is used as a fallback.
    """

    lower = name.lower()
    if flags & 8 or any(key in lower for key in ("courier", "mono", "consol", "cousine")):
        font = "mono"
    elif "sans" in lower or any(key in lower for key in ("helvetica", "arial", "arimo")):
        font = "sans"
    elif flags & 4 or any(
        key in lower for key in ("times", "serif", "roman", "georgia", "cambria", "tinos")
    ):
        font = "serif"
    else:
        font = "sans"
    bold = bool(flags & 16) or any(key in lower for key in ("bold", "black", "heavy"))
    return font, bold


class Replaceable(Protocol):
    """Interface required by the placement algorithm."""

    @property
    def rect(self) -> tuple[float, float, float, float]: ...

    @property
    def replacement(self) -> str: ...

    @property
    def font_size(self) -> float: ...


@dataclass(frozen=True, slots=True)
class PlannedReplacement:
    """Result of the placement search for a single entry."""

    #: Index of the entry in the input.
    index: int
    #: Pixels to remove, before making room for the replacement.
    removal: fitz.Rect
    #: Box of the replacement text; ``None`` if no text or no space.
    text_rect: fitz.Rect | None
    #: Font size of the replacement text (0 if no text).
    size: float
    #: Replacement text could not be placed; the area is blackened instead.
    blackened: bool = False
    #: Baseline of the replacement text, as seen from the line (``turn``).
    baseline: float = 0.0
    #: Font class ``sans``/``serif``/``mono`` and weight.
    font: str = "sans"
    bold: bool = False
    #: Text color as RGB 0…1.
    color: tuple[float, float, float] = _BLACK
    #: How far the line is turned clockwise on the unrotated page.
    turn: int = 0

    @property
    def cover(self) -> fitz.Rect:
        """Area to fill, including any extra space needed by the replacement."""

        rect, text = self.removal, self.text_rect
        if text is None:
            return rect
        # MuPDF's rectangle union rounds to float32 and can move the left
        # edge past an OCR word's exact start, invalidating the redaction.
        return fitz.Rect(
            min(rect.x0, text.x0),
            min(rect.y0, text.y0),
            max(rect.x1, text.x1),
            max(rect.y1, text.y1),
        )

    @property
    def origin(self) -> fitz.Point | None:
        """Start of the baseline where the export inserts the text."""

        if self.text_rect is None:
            return None
        start = turned(self.text_rect, self.turn)[0]
        return fitz.Point(turned_back((start, self.baseline) * 2, self.turn)[:2])

    @property
    def width(self) -> float:
        """Length of the replacement text along its line."""

        return 0.0 if self.text_rect is None else _seen(self.text_rect, self.turn).width

    @property
    def fontname(self) -> str:
        """Base-14 font used by the export for the replacement text."""

        return BASE14_FONTS[(self.font, self.bold)]


def same_line(word: fitz.Rect, rect: fitz.Rect, *, share: float = 0.5) -> bool:
    overlap = min(word.y1, rect.y1) - max(word.y0, rect.y0)
    return overlap > 0 and overlap >= min(word.height, rect.height) * share


def _seen(rect: fitz.Rect, turn: int) -> fitz.Rect:
    """A rectangle of the page as seen from a line with this ``turn``."""

    return fitz.Rect(turned(rect, turn)) if turn else rect


def _scan_box(
    rect: fitz.Rect, turn: int, bounds: fitz.Rect, styles: Sequence[TextStyle]
) -> fitz.Rect:
    """Include the ink below the baseline that Tesseract's GlyphLessFont omits."""

    # Allow for descenders and the rounding of the OCR box. In tight rows,
    # reserve the lower three quarters of the baseline gap for the next line.
    # Its own OCR box can reach all the way up to the current baseline.
    descent = rect.height * 0.30
    for style in styles:
        if not style.glyphless or style.turn != turn:
            continue
        x0, _, x1, baseline = turned(style.rect, turn)
        gap = baseline - rect.y1
        if x0 < rect.x1 and rect.x0 < x1 and gap > rect.height / 2:
            descent = min(descent, gap / 4)
    page = _seen(bounds, turn)
    top = max(page.y0, rect.y0 - 0.5)
    bottom = min(page.y1, rect.y1 + descent)
    return fitz.Rect(rect.x0, min(rect.y0, top), rect.x1, max(rect.y1, bottom))


def untouched_words(
    words: Sequence[fitz.Rect], targets: Sequence[fitz.Rect], turns: Sequence[int] = ()
) -> tuple[int, ...]:
    """Indices of words that are not part of any entry.

    The export must see the same set of protected words after processing,
    and these words also act as obstacles for placement. ``turns`` tells how
    the line of each target is turned; without it, all run from left to right.
    """

    places = [
        (turn, _seen(target, turn))
        for target, turn in zip(targets, turns or [0] * len(targets), strict=True)
    ]
    seen = {turn: [_seen(word, turn) for word in words] for turn, _ in places}
    return tuple(
        index
        for index in range(len(words))
        if not any(
            same_line(box := seen[turn][index], place) and box.x0 < place.x1 and place.x0 < box.x1
            for turn, place in places
        )
    )


def plan_replacements(
    bounds: fitz.Rect,
    obstacles: Sequence[fitz.Rect],
    redactions: Sequence[Replaceable],
    styles: Sequence[TextStyle] = (),
) -> tuple[PlannedReplacement, ...]:
    """Areas and replacement texts for a page, in reading order.

    A code is always placed if any space is found: left-aligned at the start
    of the entry in original size; if it does not fit up to the next word,
    it shifts left into free line space, then shrinks (down to
    :data:`PDF_MIN_DRAWN_FONT_SIZE`). If no space is found, the area is
    blackened (``blackened``). Placed texts become obstacles for subsequent
    entries.

    ``bounds`` is the unrotated page (or the image for image pages),
    ``obstacles`` are the words that remain fixed, ``styles`` are the text
    spans of the unchanged page (:func:`page_styles`; empty for images).
    """

    turns = [getattr(item, "turn", 0) for item in redactions]
    # Everything below is seen from the line of the entry.
    placed = {
        turn: [_seen(fitz.Rect(rect), turn) for rect in obstacles] for turn in dict.fromkeys(turns)
    }
    rects = [
        _seen(fitz.Rect(item.rect), turn) for item, turn in zip(redactions, turns, strict=True)
    ]
    order = sorted(
        range(len(redactions)),
        key=lambda index: (turns[index], rects[index].y0, rects[index].x0),
    )
    plans: list[PlannedReplacement] = []
    has_glyphless = any(style.glyphless for style in styles)
    for index in order:
        item, rect, turn = redactions[index], rects[index], turns[index]
        text_rect: fitz.Rect | None = None
        size = 0.0
        style = _style_for(rect, turn, styles) if item.replacement or has_glyphless else None
        if style is not None and style.glyphless:
            # Only boxes from the embedded layer end at the baseline. Fresh OCR
            # already measures the pixels. Neither needs the dummy font's metrics
            # for a visible code: its underscore would fall outside the box.
            if getattr(item, "verify_source_text", True):
                rect = _scan_box(rect, turn, bounds, styles)
            style = None
        removal = _seen(rect, -turn % 360)
        font, bold = (style.font, style.bold) if style is not None else ("sans", False)
        if item.replacement:
            others = [
                _seen(fitz.Rect(other.rect), turn)
                for position, other in enumerate(redactions)
                if position != index
            ]
            start = getattr(item, "text_x", None)
            text_rect, size = _slot(
                _seen(bounds, turn),
                rect,
                rect.x0 if start is None else start,
                item,
                [*placed[turn], *others],
                style,
                BASE14_FONTS[(font, bold)],
            )
        if text_rect is not None:
            baseline = style.baseline if style is not None else None
            if baseline is None or not _has_baseline(text_rect, baseline):
                baseline = _baseline(text_rect, size)
            on_page = _seen(text_rect, -turn % 360)
            plans.append(
                PlannedReplacement(
                    index,
                    removal,
                    on_page,
                    size,
                    baseline=baseline,
                    font=font,
                    bold=bold,
                    color=_text_color(item, style),
                    turn=turn,
                )
            )
            for other, rows in placed.items():
                rows.append(_seen(on_page, other))
        else:
            plans.append(
                PlannedReplacement(
                    index,
                    removal,
                    None,
                    0.0,
                    blackened=bool(item.replacement),
                    turn=turn,
                )
            )
    return tuple(plans)


def _style_for(rect: fitz.Rect, turn: int, styles: Sequence[TextStyle]) -> TextStyle | None:
    """First (leftmost) text span on the line that intersects the position.

    The box of a slanted line, such as a watermark, covers other lines as well. So does a
    large initial, whose baseline is that of a line further down. They only count if there
    is no other.
    """

    hits = [
        (
            style.baseline is None or not _has_baseline(rect, style.baseline),
            style.baseline is None,
            max(box.x0, rect.x0),
            position,
        )
        for position, style in enumerate(styles)
        if style.turn == turn
        and same_line(box := _seen(fitz.Rect(style.rect), turn), rect)
        and box.x0 < rect.x1
        and rect.x0 < box.x1
    ]
    return styles[min(hits)[-1]] if hits else None


def _has_baseline(rect: fitz.Rect, baseline: float) -> bool:
    return rect.y0 - _BASELINE_TOLERANCE <= baseline <= rect.y1 + _BASELINE_TOLERANCE


def _text_color(item: Replaceable, style: TextStyle | None) -> tuple[float, float, float]:
    color = style.color if style is not None else getattr(item, "text_color", _BLACK)
    red, green, blue = (float(value) for value in color[:3])
    if 0.2126 * red + 0.7152 * green + 0.0722 * blue > _MAX_TEXT_LUMINANCE:
        return _BLACK
    return (red, green, blue)


@cache
def _font(fontname: str) -> fitz.Font:
    return fitz.Font(fontname)


def pdf_text_width(text: str, fontname: str, size: float) -> float:
    # get_text_length can skip the letter after an umlaut by advancing a
    # Python string index by the UTF-8 byte count. Font measures each glyph.
    if text.isascii():
        return fitz.get_text_length(text, fontname, size)
    return _font(fontname).text_length(text, fontsize=size)


def plain_text(text: str) -> str:
    """The text with ordinary hyphens and spaces, which every font has."""

    return text.translate(_PLAIN_CHARACTERS)


def has_glyphs(text: str, fontname: str) -> bool:
    """Whether the font can write each character of the text."""

    return text.isascii() or all(_font(fontname).has_glyph(ord(char)) for char in text)


def insert_text(
    target: fitz.Page | fitz.Shape,
    origin: Sequence[float],
    text: str,
    *,
    fontname: str,
    **options: Any,
) -> None:
    """Writes a text with a Base-14 font, including characters outside of Latin-1.

    PyMuPDF only writes those with an embedded font. Otherwise, they become dots, like the
    apostrophe in "[Driver’s license number]". A ``Shape`` collects many texts for one page,
    which would otherwise be read again for each of them.
    """

    if any(ord(char) > 0xFF for char in text) and has_glyphs(text, fontname):
        embedded = f"{fontname}-embedded"
        page = target.page if isinstance(target, fitz.Shape) else target
        page.insert_font(fontname=embedded, fontbuffer=_font(fontname).buffer)
        fontname = embedded
    target.insert_text(origin, text, fontname=fontname, **options)


def _slot(
    bounds: fitz.Rect,
    rect: fitz.Rect,
    start: float,
    item: Replaceable,
    obstacles: Sequence[fitz.Rect],
    style: TextStyle | None,
    fontname: str,
) -> tuple[fitz.Rect | None, float]:
    try:
        unit_width = pdf_text_width(item.replacement, fontname, 1.0)
    except (ValueError, RuntimeError):
        return None, 0.0
    if unit_width <= 0 or not has_glyphs(item.replacement, fontname):
        return None, 0.0
    # Free space on the line: up to the next remaining word or code token.
    left = bounds.x0 + PDF_TEXT_GAP
    right = bounds.x1 - PDF_TEXT_GAP
    center = (rect.x0 + rect.x1) / 2
    for other in obstacles:
        if not same_line(other, rect, share=0.3):
            continue
        if other.x1 <= center:
            left = max(left, other.x1 + PDF_TEXT_GAP)
        else:
            right = min(right, other.x0 - PDF_TEXT_GAP)
    # A word can be cut off by the edge of the page. Its replacement must not be.
    left = max(min(left, rect.x0), bounds.x0)
    right = min(max(right, rect.x1), bounds.x1)
    wanted = style.size if style is not None else min(item.font_size, rect.height * 0.75)
    size = min(wanted, (right - left) / unit_width)
    if size < PDF_MIN_DRAWN_FONT_SIZE:
        return None, 0.0
    width = unit_width * size
    # Left-aligned at the start of the first word (ignoring the margin of the
    # exclusion box); if there isn’t enough room to the right, shift left.
    x0 = min(max(start, left), right - width)
    return fitz.Rect(x0, rect.y0, x0 + width, rect.y1), size


def _baseline(rect: fitz.Rect, size: float) -> float:
    return (rect.y0 + rect.y1) / 2 + size * _BASELINE_SHIFT


# -- Response to the UI -------------------------------------------------


def placement_out(
    *,
    finding_id: str,
    start: int,
    end: int,
    page: int,
    plans: Sequence[tuple[Replaceable, PlannedReplacement]],
    matrix: fitz.Matrix | None,
    rotation: int,
) -> dict[str, Any]:
    """An entry in ``placements`` (``PlacementOut``) for the UI.

    ``plans`` are the rows for a finding on a page; ``matrix`` rotates
    unrotated coordinates into UI space (``page.rotation_matrix``),
    ``None`` for images.
    """

    def turned(rect: fitz.Rect) -> fitz.Rect:
        return rect * matrix if matrix is not None else rect

    covers: list[list[float]] = []
    text: dict[str, Any] | None = None
    fill = "white"
    for item, plan in plans:
        cover = turned(plan.cover)
        covers.append([_round(cover.x0), _round(cover.y0), _round(cover.x1), _round(cover.y1)])
        if plan.blackened or _is_black(getattr(item, "fill", (1.0, 1.0, 1.0))):
            fill = "black"
        origin = plan.origin
        if text is None and origin is not None and plan.text_rect is not None:
            anchor = origin * matrix if matrix is not None else origin
            text = {
                "value": item.replacement,
                "x": _round(anchor.x),
                "baseline": _round(anchor.y),
                "size": _round(plan.size),
                "font": plan.font,
                "bold": plan.bold,
                "color": _hex(plan.color),
                "width": _round(plan.width),
                "rotate": (rotation + plan.turn) % 360,
            }
    return {
        "finding_id": finding_id,
        "start": start,
        "end": end,
        "page": page,
        "cover": covers,
        "fill": fill,
        "text": text,
    }


def _is_black(color: Sequence[float]) -> bool:
    return all(value <= 0.0 for value in color)


def _hex(color: Sequence[float]) -> str:
    return "#" + "".join(f"{round(max(0.0, min(1.0, value)) * 255):02x}" for value in color[:3])


def _round(value: float) -> float:
    return round(float(value), 2)


__all__ = [
    "BASE14_FONTS",
    "PDF_MIN_DRAWN_FONT_SIZE",
    "PDF_REPLACEMENT_FONT",
    "PDF_TEXT_GAP",
    "PlannedReplacement",
    "Replaceable",
    "TextStyle",
    "font_class",
    "has_glyphs",
    "insert_text",
    "page_styles",
    "placement_out",
    "plain_text",
    "plan_replacements",
    "same_line",
    "untouched_words",
]
