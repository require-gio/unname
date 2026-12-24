"""Turn a PDF page into a picture, for pages that cannot be edited without damage.

The page is rendered and the masked places are painted over in the pixels, as if it had been
printed, masked by hand and scanned. Nothing else of the old page stays in the file. The export
then writes the replacements and an invisible text layer on top, as it does for a scan.
"""

from __future__ import annotations

import io
import math
import re
from collections.abc import Iterable, Iterator, Sequence
from typing import Final

import fitz
from PIL import Image, ImageChops, ImageDraw

from .text_direction import Box, turned, turned_back

_DPI: Final = 300
#: A large plan gets fewer dots per inch, so that it still fits into memory.
_MAX_PIXELS: Final = 40_000_000
#: Text compresses well without loss. A larger picture has photos in it, which need JPEG.
_MAX_LOSSLESS_BYTES: Final = 2_000_000
_JPEG_QUALITY: Final = 90
#: JPEG changes the colors next to a hard edge. This many pixels of a place may differ by more
#: than the tolerance. Letters would cover more.
_JPEG_TOLERANCE: Final = 24
_JPEG_EDGE_SHARE: Final = 0.02
#: What describes the page itself and not its content.
_PAGE_KEYS: Final = frozenset({"Type", "Parent", "MediaBox", "CropBox", "Rotate"})
#: Only this output has the outline of each glyph. All other boxes follow the metrics of the
#: font, and the ink of some fonts goes beyond them.
_GLYPH: Final = re.compile(r'quad="([^"]+)" x="([^"]+)" y="([^"]+)"')
#: Space around a glyph for smoothed edges and bold text: along its line as a share of the
#: line height, and across it in points.
_GLYPH_MARGIN: Final = 0.1
_GLYPH_MARGIN_PT: Final = 0.5

Color = tuple[float, float, float]


def painted_picture(page: fitz.Page, paints: Iterable[tuple[Sequence[float], Color]]) -> bytes:
    """The unrotated page as PNG or JPEG, with these places painted over.

    Form fields and notes are missing, because the export deletes them on every page.
    """

    width, height = page.rect.width, page.rect.height
    scale = min(_DPI / 72, math.sqrt(_MAX_PIXELS / (width * height)))
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, annots=False)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    draw = ImageDraw.Draw(image)
    for (x0, y0, x1, y1), color in paints:
        box = (
            max(0, math.floor(x0 * scale)),
            max(0, math.floor(y0 * scale)),
            min(image.width, math.ceil(x1 * scale)) - 1,
            min(image.height, math.ceil(y1 * scale)) - 1,
        )
        if box[0] <= box[2] and box[1] <= box[3]:
            draw.rectangle(box, fill=_rgb(color))
    lossless = io.BytesIO()
    image.save(lossless, format="PNG")
    if lossless.tell() <= _MAX_LOSSLESS_BYTES:
        return lossless.getvalue()
    smaller = io.BytesIO()
    image.save(smaller, format="JPEG", quality=_JPEG_QUALITY, subsampling=0)
    return min(lossless.getvalue(), smaller.getvalue(), key=len)


def shows_only_paint(
    picture: bytes, page: fitz.Page, places: Sequence[tuple[Sequence[float], Color]]
) -> bool:
    """Whether the finished picture has nothing but the given colors at the masked places.

    Where two places overlap, both colors are fine.
    """

    with Image.open(io.BytesIO(picture)) as file:
        lossless = file.format == "PNG"
        image = file.convert("RGB")
    tolerance, share = (0, 0) if lossless else (_JPEG_TOLERANCE, _JPEG_EDGE_SHARE)
    scale_x, scale_y = image.width / page.rect.width, image.height / page.rect.height
    # Only whole pixels, while the paint also covers those that a place just touches.
    boxes = [
        (
            max(0, math.ceil(x0 * scale_x)),
            max(0, math.ceil(y0 * scale_y)),
            min(image.width, math.floor(x1 * scale_x)),
            min(image.height, math.floor(y1 * scale_y)),
        )
        for (x0, y0, x1, y1), _color in places
    ]
    for left, top, right, bottom in boxes:
        if left >= right or top >= bottom:
            continue
        near = {
            color
            for (x0, y0, x1, y1), (_place, color) in zip(boxes, places, strict=True)
            if x0 - 2 < right and left < x1 + 2 and y0 - 2 < bottom and top < y1 + 2
        }
        crop = image.crop((left, top, right, bottom))
        distance = Image.new("L", crop.size, 255)
        for color in near:
            plain = Image.new("RGB", crop.size, _rgb(color))
            red, green, blue = ImageChops.difference(crop, plain).split()
            channels = ImageChops.lighter(ImageChops.lighter(red, green), blue)
            distance = ImageChops.darker(distance, channels)
        if sum(distance.histogram()[tolerance + 1 :]) > share * crop.width * crop.height:
            return False
    return True


def _rgb(color: Color) -> tuple[int, int, int]:
    red, green, blue = (round(value * 255) for value in color)
    return red, green, blue


def glyphs_in(page: fitz.Page, places: Sequence[tuple[Box, int]]) -> Iterator[list[Box]]:
    """For each place and the ``turn`` of its line, boxes around the ink of its characters."""

    flags = fitz.TEXTFLAGS_TEXT | fitz.TEXT_ACCURATE_BBOXES
    glyphs: list[tuple[Box, tuple[float, float]]] = []
    for quad, x, y in _GLYPH.findall(page.get_textpage(flags=flags).extractXML()):
        corners = [float(value) for value in quad.split()]
        xs, ys = corners[::2], corners[1::2]
        glyphs.append(((min(xs), min(ys), max(xs), max(ys)), (float(x), float(y))))
    for place, turn in places:
        left, top, right, bottom = turned(place, turn)
        margin, margin_pt = (bottom - top) * _GLYPH_MARGIN, _GLYPH_MARGIN_PT
        found: list[Box] = []
        for box, origin in glyphs:
            x0, y0, x1, y1 = turned(box, turn)
            baseline = turned(origin * 2, turn)[1]
            if top <= baseline <= bottom and left <= (x0 + x1) / 2 <= right:
                box = (x0 - margin, y0 - margin_pt, x1 + margin, y1 + margin_pt)
                found.append(turned_back(box, turn))
        yield found


def emptied(page: fitz.Page) -> fitz.Page:
    """The page without anything that was on it. Bookmarks still lead to it."""

    document, xref, number = page.parent, page.xref, page.number
    delete_annotations(page)
    for key in document.xref_get_keys(xref):
        if key not in _PAGE_KEYS:
            document.xref_set_key(xref, key, "null")
    document.xref_set_key(xref, "Resources", "<<>>")
    return document.load_page(number)


def new_page_like(document: fitz.Document, page: fitz.Page) -> fitz.Page:
    """An empty page in another document, with the size and rotation of this one."""

    added = document.new_page(width=page.cropbox.width, height=page.cropbox.height)
    added.set_rotation(page.rotation)
    return added


def delete_annotations(page: fitz.Page) -> None:
    """Deletes the form fields and notes of a page."""

    while page.first_annot is not None:
        page.delete_annot(page.first_annot)
    while page.first_widget is not None:
        page.delete_widget(page.first_widget)


def forget_old_content(document: fitz.Document) -> None:
    """Removes what still leads to the old content of pages that are now pictures.

    Tags for screen readers repeat the text of a page. Fonts and forms can be shared by all
    pages through the page tree, but after the clean-up, every page has its own list of them.
    """

    catalog = document.pdf_catalog()
    for key in ("StructTreeRoot", "MarkInfo"):
        document.xref_set_key(catalog, key, "null")
    pages = [document.page_xref(number) for number in range(document.page_count)]
    if any(document.xref_get_key(xref, "Resources")[0] == "null" for xref in pages):
        return
    nodes = set(pages)
    while nodes:
        parents = {document.xref_get_key(xref, "Parent") for xref in nodes}
        nodes = {int(value.split()[0]) for kind, value in parents if kind == "xref"}
        for xref in nodes:
            document.xref_set_key(xref, "Resources", "null")


__all__ = [
    "delete_annotations",
    "emptied",
    "forget_old_content",
    "glyphs_in",
    "new_page_like",
    "painted_picture",
    "shows_only_paint",
]
