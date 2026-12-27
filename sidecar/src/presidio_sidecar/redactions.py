"""Freehand rectangles in display coordinates and their source document geometry."""

from __future__ import annotations

import math
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, model_validator

if TYPE_CHECKING:
    import fitz

    from .extraction import ExtractedDocument


class RedactionArea(BaseModel):
    """Fractions of the displayed (rotated) page, independent of viewer zoom."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    page: int = Field(ge=0)
    x0: float = Field(ge=0, lt=1)
    y0: float = Field(ge=0, lt=1)
    x1: float = Field(gt=0, le=1)
    y1: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def positive_area(self) -> RedactionArea:
        if self.x0 >= self.x1 or self.y0 >= self.y1:
            raise ValueError("Die Schwärzung muss eine Fläche haben.")
        return self


@dataclass(frozen=True, slots=True)
class PageArea:
    """An unrotated PDF rectangle in points, or an oriented image rectangle in pixels."""

    page: int
    rect: tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class RedactionPlan:
    areas: tuple[PageArea, ...] = ()
    # Source words touched by a rectangle, in source order. Never generate a
    # reversible mapping or restore an invisible OCR word for these locations.
    spans: tuple[tuple[int, int], ...] = ()
    #: Pictures that nobody read and no rectangle covers.
    open_pictures: int = 0
    #: Pictures that the copy of a Word file does not have.
    removed_pictures: int = 0

    def covers(self, start: int, end: int) -> bool:
        index = bisect_left(self.spans, (end,))
        return index > 0 and self.spans[index - 1][1] > start

    def masked_text(self, text: str) -> str:
        if not self.spans:
            return text
        chars = list(text)
        for start, end in self.spans:
            chars[start:end] = "•" * (end - start)
        return "".join(chars)


NO_REDACTIONS = RedactionPlan()
#: Drawn by hand, a rectangle rarely hits the edge of a logo exactly.
_PICTURE_COVERED = 0.9


def plan_redactions(
    areas: Sequence[RedactionArea], document: ExtractedDocument | None, source: Path
) -> RedactionPlan:
    if not areas:
        if document is None or not (document.pictures or document.removed_pictures):
            return NO_REDACTIONS
        return RedactionPlan(
            open_pictures=len(document.pictures), removed_pictures=document.removed_pictures
        )

    import fitz

    from .extraction import DocumentFormat

    native: list[PageArea] = []
    if document and document.format is DocumentFormat.PDF:
        with fitz.open(source) as pdf:
            for area in areas:
                if area.page >= pdf.page_count:
                    raise ValueError("Diese Seite gibt es nicht.")
                page = pdf[area.page]
                w, h = page.rect.width, page.rect.height
                rect = (
                    fitz.Rect(area.x0 * w, area.y0 * h, area.x1 * w, area.y1 * h)
                    * page.derotation_matrix
                )
                if rect.is_empty or rect.is_infinite:
                    raise ValueError("Ungültige Schwärzung.")
                native.append(PageArea(area.page, tuple(rect)))
    elif (
        document
        and document.format in {DocumentFormat.PNG, DocumentFormat.JPEG}
        and document.image_size
    ):
        w, h = document.image_size
        for area in areas:
            if area.page != 0:
                raise ValueError("Ein Bild hat nur eine Seite.")
            native.append(
                PageArea(
                    0,
                    (
                        math.floor(area.x0 * w),
                        math.floor(area.y0 * h),
                        math.ceil(area.x1 * w),
                        math.ceil(area.y1 * h),
                    ),
                )
            )
    else:
        raise ValueError("Schwärzungen sind nur auf PDF-Seiten und Bildern möglich.")

    by_page: dict[int, list[fitz.Rect]] = defaultdict(list)
    for item in native:
        by_page[item.page].append(fitz.Rect(item.rect))
    spans = sorted(
        (segment.start, segment.end)
        for segment in document.segments
        if (box := segment.bbox) is not None
        and any(
            rect.intersects((box.x0, box.y0, box.x1, box.y1))
            for rect in by_page.get(box.page_index, ())
        )
    )
    open_pictures = sum(
        not any(
            _share_covered(rect, (box.x0, box.y0, box.x1, box.y1)) >= _PICTURE_COVERED
            for rect in by_page.get(box.page_index, ())
        )
        for box in document.pictures
    )
    return RedactionPlan(tuple(native), tuple(spans), open_pictures)


def _share_covered(rect: fitz.Rect, picture: tuple[float, float, float, float]) -> float:
    common = rect & picture
    size = (picture[2] - picture[0]) * (picture[3] - picture[1])
    return 0.0 if common.is_empty else common.width * common.height / size
