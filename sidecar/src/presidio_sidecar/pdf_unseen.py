"""Remove what is on the pages of a PDF, but cannot be seen.

Text can be outside of a page, cut off at the edge of a table cell, or be the old text layer
below a scan. A picture that was cropped in a text document is often in the PDF as a whole.
The review shows none of this, so nobody could check it for names.
"""

from __future__ import annotations

import io
import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Final, NamedTuple

import fitz
from PIL import Image, ImageChops, JpegImagePlugin

from .pdf_jpeg import read_jpeg, write_jpeg

mupdf = fitz.mupdf

#: Positions are compared with this many steps per point.
_STEPS: Final = 50
#: MuPDF reports text that was printed several times in the same place only once.
_ROUNDS: Final = 5
#: Pages are compared with one pixel per point. That is enough for A0, and a larger page gets
#: fewer, so that it still fits into memory.
_MAX_PIXELS: Final = 16_000_000
#: Changed pages may differ by this much of 255, because of smoothed edges.
_SAME_LOOK: Final = 32
#: Nobody can see text on a scan if it changes hardly any pixel of its place by more than this.
#: White text always changes the paper of a scan a little.
_NO_TRACE: Final = 16
_NO_TRACE_SHARE: Final = 0.01
#: Printers want pictures to go 3 mm beyond the edge of the page. Such a strip stays.
_BLEED_PT: Final = 9.0
#: The pixels next to the visible ones stay, because viewers mix them at the edge.
_EDGE_PT: Final = 4.0
#: JPEG compresses blocks of this many pixels together.
_BLOCK: Final = 16
_WHOLE: Final = fitz.Rect(0, 0, 1, 1)
_READ: Final = fitz.TEXTFLAGS_TEXT
_READ_ALL: Final = {"clip": fitz.INFINITE_RECT(), "flags": _READ & ~fitz.TEXT_CLIP}
_TEXTS: Final = ("fill-text", "stroke-text", "ignore-text")
_INVISIBLE: Final = 3

Place = tuple[float, float]
OnPage = Callable[[int], AbstractContextManager[object]]


# -- Text and drawings ------------------------------------------------------


def remove_unseen_content(page: fitz.Page) -> None:
    """Removes text that is outside of the page or cut off, and drawings outside of it."""

    with _unrotated(page):
        cut = _cut_text(page)
        if not cut.unseen and not any(
            kind not in _TEXTS and _is_outside(box, page.rect)
            for kind, box, *_layer in page.get_bboxlog()
        ):
            return
        before = _look(page)
        for _round in range(_ROUNDS):
            _filter(page, _Removal(page, cut.unseen, cut.seen))
            cut = _cut_text(page)
            if not cut.unseen:
                break
        else:
            raise ValueError("Unsichtbarer PDF-Text laesst sich nicht entfernen.")
        # The text of a pattern can be cut off in one place and visible in all others.
        if _differs(before, _look(page)):
            raise ValueError("Ohne ihren unsichtbaren Text saehe die PDF-Seite anders aus.")


def remove_old_text_layer(page: fitz.Page) -> None:
    """Removes the text layer that a scan already had, and other text that nobody can see.

    The review reads a scan from its picture. The old layer can say something else.
    """

    with _unrotated(page):
        before = None
        for find in (_covered_characters, _traceless_characters):
            # MuPDF rewrites the page each time, so only do this if there is something to remove.
            if unwanted := find(page):
                before = before or _look(page)
                _filter(page, _Removal(page, unwanted))
        # A picture can have transparent parts.
        if before is not None and _differs(before, _look(page)):
            raise ValueError("Unter dem Scan der PDF-Seite ist sichtbarer Text.")


def has_unseen_text(page: fitz.Page) -> bool:
    return bool(_cut_text(page).unseen)


def invisible_characters(page: fitz.Page) -> int:
    """How many characters of the page are only there for searching and copying."""

    return sum(
        not chr(code).isspace()
        for span in page.get_texttrace()
        if _is_invisible(span)
        for code, *_place in span["chars"]
    )


@contextmanager
def _unrotated(page: fitz.Page) -> Iterator[None]:
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    try:
        yield
    finally:
        if rotation:
            page.set_rotation(rotation)


def _look(page: fitz.Page, *, colored: bool = False) -> Image.Image:
    # MuPDF remembers how a pattern looks, even if its text is gone.
    fitz.TOOLS.store_shrink(100)
    colors, mode = (fitz.csRGB, "RGB") if colored else (fitz.csGRAY, "L")
    scale = fitz.Matrix(_scale(page), _scale(page))
    pixmap = page.get_pixmap(matrix=scale, colorspace=colors, alpha=False, annots=False)
    return Image.frombytes(mode, (pixmap.width, pixmap.height), pixmap.samples)


def _scale(page: fitz.Page) -> float:
    return min(1.0, math.sqrt(_MAX_PIXELS / (page.rect.width * page.rect.height)))


def _coarse_look(page: fitz.Page) -> Image.Image:
    """MuPDF makes pictures smaller in another way if their format changes."""

    return _look(page).reduce(4)


def _differs(before: Image.Image, after: Image.Image) -> bool:
    return ImageChops.difference(before, after).getextrema()[1] > _SAME_LOOK


def _is_outside(box: Sequence[float], shown: fitz.Rect) -> bool:
    """Whether a box is completely outside. It can also be a line without any width."""

    return (
        box[2] < shown.x0 - 1
        or box[0] > shown.x1 + 1
        or box[3] < shown.y0 - 1
        or box[1] > shown.y1 + 1
    )


def _is_invisible(span: dict[str, Any]) -> bool:
    return span["type"] == _INVISIBLE or span["opacity"] == 0


class _CutText(NamedTuple):
    unseen: set[Place]
    seen: set[Place]


def _cut_text(page: fitz.Page) -> _CutText:
    """Where the characters are that only a reading without limits finds, and all others."""

    if _words(page, flags=_READ) == _words(page, **_READ_ALL):
        return _CutText(set(), set())
    seen, everything = _characters(page, flags=_READ), _characters(page, **_READ_ALL)
    unseen = everything - seen
    if all(char.isspace() for char, _x, _y in unseen):
        return _CutText(set(), set())
    # MuPDF reports a space for a character that is cut off if others of its line are visible.
    letters = {(x, y) for char, x, y in seen if not char.isspace()}
    return _CutText({(x, y) for _char, x, y in unseen}, letters)


def _words(page: fitz.Page, **options: Any) -> list[str]:
    """All words of the page. This is much faster than :meth:`fitz.Page.get_text`."""

    text = mupdf.fz_new_buffer_from_stext_page(page.get_textpage(**options).this)
    # A font can say that a letter means nothing, and MuPDF has its own bytes for that.
    return text.fz_buffer_extract_copy().decode(errors="replace").split()


def _characters(page: fitz.Page, **options: Any) -> set[tuple[str, float, float]]:
    return {
        (char["c"], *char["origin"])
        for block in page.get_text("rawdict", **options)["blocks"]
        for line in block["lines"]
        for span in line["spans"]
        for char in span["chars"]
    }


def _covered_characters(page: fitz.Page) -> set[Place]:
    """Where a scan has text that is invisible or below a picture."""

    pictures = [
        (number, fitz.Rect(entry[1]))
        for number, entry in enumerate(page.get_bboxlog())
        if entry[0] == "fill-image"
    ]
    covered: set[Place] = set()
    for span in page.get_texttrace():
        above = [box for number, box in pictures if number > span["seqno"]]
        for _code, _glyph, origin, box in span["chars"]:
            middle = fitz.Point((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
            if _is_invisible(span) or any(picture.contains(middle) for picture in above):
                covered.add(tuple(origin))
    return covered


def _traceless_characters(page: fitz.Page) -> set[Place]:
    """Where a page has text without which it looks the same, such as white on white.

    MuPDF does not tell this about text, so this looks at a copy of the page without any.
    """

    spans = [
        (span["bbox"], {char["origin"] for char in span["chars"]})
        for block in page.get_text("rawdict", **_READ_ALL)["blocks"]
        for line in block["lines"]
        for span in line["spans"]
        if not all(char["c"].isspace() for char in span["chars"])
    ]
    if not spans:
        return set()
    with fitz.open() as document:
        document.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
        copy = document[0]
        _filter(copy, _Removal(copy, set().union(*(places for _box, places in spans))))
        change = ImageChops.difference(_look(page, colored=True), _look(copy, colored=True))
    red, green, blue = change.split()
    change = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    unseen: set[Place] = set()
    for box, places in spans:
        x0, y0, x1, y1 = (value * _scale(page) for value in box)
        shown = change.crop((math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1)))
        if sum(shown.histogram()[_NO_TRACE + 1 :]) <= _NO_TRACE_SHARE * shown.width * shown.height:
            unseen |= places
    return unseen


class _Removal(mupdf.PdfSanitizeFilterOptions2):
    """Leaves out the characters at these places, and drawings outside of the page."""

    #: Not the paths that also cut off what follows: MuPDF would then show it again.
    _DRAWINGS: Final = frozenset(
        {
            mupdf.FZ_CULL_PATH_FILL,
            mupdf.FZ_CULL_PATH_STROKE,
            mupdf.FZ_CULL_PATH_FILL_STROKE,
            mupdf.FZ_CULL_SHADING,
            mupdf.FZ_CULL_IMAGE,
        }
    )

    def __init__(
        self, page: fitz.Page, unwanted: Iterable[Place] = (), wanted: Iterable[Place] = ()
    ) -> None:
        super().__init__()
        self.use_virtual_text_filter()
        self.use_virtual_culler()
        self._unwanted = _steps_around(unwanted) - _steps_around(wanted)
        self._to_page = page.transformation_matrix
        self._shown = page.rect

    def text_filter(
        self, _context: Any, _codes: Any, _count: int, glyph: Any, matrix: Any, *_details: Any
    ) -> int:
        x = glyph.e * matrix.a + glyph.f * matrix.c + matrix.e
        y = glyph.e * matrix.b + glyph.f * matrix.d + matrix.f
        a, b, c, d, e, f = self._to_page
        place = (x * a + y * c + e, x * b + y * d + f)
        return int((round(place[0] * _STEPS), round(place[1] * _STEPS)) in self._unwanted)

    def culler(self, _context: Any, box: Any, kind: int) -> int:
        if kind not in self._DRAWINGS:
            return 0
        place = fitz.Rect(box.x0, box.y0, box.x1, box.y1) * self._to_page
        return int(_is_outside(place, self._shown))


class _Filter(mupdf.PdfFilterFactory2):
    def __init__(self, removal: _Removal) -> None:
        super().__init__()
        self.use_virtual_filter()
        self._removal = removal

    def filter(self, _context: Any, *arguments: Any) -> Any:
        return mupdf.ll_pdf_new_sanitize_filter(*arguments, self._removal.internal())


def _filter(page: fitz.Page, removal: _Removal) -> None:
    content = mupdf.pdf_page_from_fz_page(page.this)
    # It has to exist until the page is finished.
    factory = _Filter(removal)
    options = mupdf.PdfFilterOptions()
    # MuPDF leaves this one unset. A leftover value from memory makes it keep the page as it
    # is, without an error.
    options.no_update = 0
    options.recurse = 1
    # A form can be cut off in one place and visible in another.
    options.instance_forms = 1
    options.add_factory(factory.internal())
    mupdf.pdf_filter_page_contents(content.doc(), content, options)


def _steps_around(places: Iterable[Place]) -> set[tuple[int, int]]:
    """The steps next to each place count as well, because of rounding."""

    return {
        (round(x * _STEPS) + right, round(y * _STEPS) + down)
        for x, y in places
        for right in (-1, 0, 1)
        for down in (-1, 0, 1)
    }


# -- Pictures ---------------------------------------------------------------


def blank_cut_pictures(document: fitz.Document, pages: Iterable[int], on_page: OnPage) -> None:
    """Empties the parts of pictures that are cut off or outside of the page.

    The document can show the same picture in several places. A part is only emptied if none of
    them shows it. ``on_page`` surrounds everything that can fail because of a page.
    """

    parts: defaultdict[int, list[fitz.Rect]] = defaultdict(list)
    users: defaultdict[int, set[int]] = defaultdict(set)
    for number in pages:
        with on_page(number):
            for xref, part in _shown_parts(document.load_page(number)):
                parts[xref].append(part)
                users[xref].add(number)
    cut = [xref for xref, shown in parts.items() if _WHOLE not in shown]
    looks: dict[int, Image.Image] = {}
    for number in {number for xref in cut for number in users[xref]}:
        with on_page(number):
            looks[number] = _coarse_look(document.load_page(number))
    for xref in cut:
        with on_page(min(users[xref])):
            _keep_parts(document, xref, parts[xref])
    for number, look in looks.items():
        with on_page(number):
            if _differs(look, _coarse_look(document.load_page(number))):
                raise ValueError("Ein Bild der PDF-Seite hat sich sichtbar veraendert.")


class _PictureDevice(mupdf.FzDevice2):
    """Notes which pictures a page shows, and where they are cut off."""

    def __init__(self) -> None:
        super().__init__()
        self.use_virtual_fill_image()
        self.use_virtual_fill_image_mask()
        self.use_virtual_begin_tile()
        self.use_virtual_end_tile()
        self._tiles = 0
        self.pictures: list[tuple[int, fitz.Matrix, fitz.Rect | None]] = []

    def fill_image(self, _context: Any, image: Any, matrix: Any, *_details: Any) -> None:
        limit = mupdf.fz_device_current_scissor(self)
        self.pictures.append(
            (
                int(image.this),
                fitz.Matrix(matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f),
                # A pattern repeats its picture in many places.
                None if self._tiles else fitz.Rect(limit.x0, limit.y0, limit.x1, limit.y1),
            )
        )

    def fill_image_mask(self, *details: Any) -> None:
        self.fill_image(*details)

    def begin_tile(self, *_details: Any) -> int:
        self._tiles += 1
        return 0

    def end_tile(self, _context: Any) -> None:
        self._tiles -= 1


def _shown_parts(page: fitz.Page) -> Iterator[tuple[int, fitz.Rect]]:
    """The pictures of a page with the part of each one that can be seen.

    The part is relative to the picture, so that the whole picture goes from 0 to 1.
    """

    pdf = mupdf.PdfDocument(page.parent.this)
    # MuPDF gives the device the same object as long as it exists here.
    known = {}
    for xref, *_details in page.get_images(full=True):
        item = pdf.pdf_new_indirect(xref, 0)
        # This fails for a picture that the review cannot show, but maybe another program.
        image = mupdf.pdf_load_image(pdf, item)
        known[image.m_internal_value()] = image, item
    if not known:
        return
    device = _PictureDevice()
    mupdf.fz_run_page_contents(page.this, device, mupdf.FzMatrix(), mupdf.FzCookie())
    mupdf.fz_close_device(device)
    for address, matrix, limit in device.pictures:
        if address in known:
            _image, item = known[address]
            part = _WHOLE if limit is None else _shown_part(matrix, limit & page.rect)
            yield item.pdf_to_num(), part
            for key in ("SMask", "Mask"):
                if (mask := item.pdf_dict_gets(key)).pdf_is_stream():
                    yield mask.pdf_to_num(), part


def _shown_part(matrix: fitz.Matrix, shown: fitz.Rect) -> fitz.Rect:
    back = ~matrix
    if not any(back):
        # The picture has no area.
        return _WHOLE
    if shown.is_empty:
        return fitz.Rect()
    part = (shown * back) & _WHOLE
    width, height = math.hypot(matrix.a, matrix.b), math.hypot(matrix.c, matrix.d)
    hidden = max(part.x0 * width, (1 - part.x1) * width, part.y0 * height, (1 - part.y1) * height)
    if hidden <= _BLEED_PT:
        return _WHOLE
    return ((shown + (-_EDGE_PT, -_EDGE_PT, _EDGE_PT, _EDGE_PT)) * back) & _WHOLE


def _keep_parts(document: fitz.Document, xref: int, parts: Iterable[fitz.Rect]) -> None:
    """Empties a picture except for these parts."""

    pdf = mupdf.PdfDocument(document.this)
    image = mupdf.pdf_load_image(pdf, pdf.pdf_new_indirect(xref, 0))
    if data := read_jpeg(document, xref):
        picture = Image.open(io.BytesIO(data))
        kept = Image.new(picture.mode, picture.size)
        for box in _pixels(parts, *picture.size):
            kept.paste(picture.crop(box), box)
        output = io.BytesIO()
        # With the same tables, the pixels that stay do not lose any quality.
        kept.save(
            output,
            "JPEG",
            qtables=picture.quantization,
            subsampling=JpegImagePlugin.get_sampling(picture),
        )
        write_jpeg(document, xref, output.getvalue())
        return
    width, height, bits = image.w(), image.h(), image.n() * image.bpc()
    if document.xref_get_key(xref, "Filter")[1] in ("/JPXDecode", "[/JPXDecode]"):
        # The colors are in the picture itself. MuPDF cannot write this format.
        pixmap = fitz.Pixmap(document, xref)
        pixmap = fitz.Pixmap(pixmap, 0) if pixmap.alpha else pixmap
        samples, bits = pixmap.samples, pixmap.n * 8
        colors = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}[pixmap.n]
        for key, value in (("ColorSpace", colors), ("BitsPerComponent", "8")):
            document.xref_set_key(xref, key, value)
        for key in ("SMaskInData", "Decode"):
            document.xref_set_key(xref, key, "null")
    else:
        samples = document.xref_stream(xref)
    stride = (width * bits + 7) // 8
    rows = bytearray(stride * height)
    for x0, y0, x1, y1 in _pixels(parts, width, height):
        # A block has a whole number of bytes, no matter how many bits a pixel has.
        first, last = x0 * bits // 8, (x1 * bits + 7) // 8
        for row in range(y0 * stride, y1 * stride, stride):
            rows[row + first : row + last] = samples[row + first : row + last]
    document.update_stream(xref, bytes(rows))


def _pixels(
    parts: Iterable[fitz.Rect], width: int, height: int
) -> Iterator[tuple[int, int, int, int]]:
    """These parts of a picture in pixels, rounded up to whole blocks."""

    for part in parts:
        if not part.is_empty:
            yield (
                int(part.x0 * width) // _BLOCK * _BLOCK,
                int(part.y0 * height) // _BLOCK * _BLOCK,
                min(-(-math.ceil(part.x1 * width) // _BLOCK) * _BLOCK, width),
                min(-(-math.ceil(part.y1 * height) // _BLOCK) * _BLOCK, height),
            )


__all__ = [
    "OnPage",
    "blank_cut_pictures",
    "has_unseen_text",
    "invisible_characters",
    "remove_old_text_layer",
    "remove_unseen_content",
]
