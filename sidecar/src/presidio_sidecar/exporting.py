"""Ensure format-faithful document exports.

The module is deliberately independent of FastAPI, jobs, and the detection
pipeline. Extraction must only translate format-related positions into small
replacement data types.

Security invariants:

* The source file is opened read-only.
* The target must be new and must not point to the source, even via symlinks.
* A completed export is published atomically without overwriting.
* PDF redactions are applied via ``Page.apply_redactions()`` and must be
  rendered and checked for extractable remaining text before publication.
"""

from __future__ import annotations

import codecs
import hashlib
import io
import math
import os
import re
import tempfile
import unicodedata
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from enum import IntEnum
from functools import lru_cache, partial
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, Final

import fitz
from docx import Document
from docx.document import Document as DocxDocument
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.packaging.core import DocumentProperties
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.worksheet.formula import ArrayFormula
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

from .busy_files import retry_while_busy
from .detection.pipeline import compact_value, iter_value_occurrences
from .docx_hidden import hidden_docx_texts, keep_only_paragraphs
from .extraction.docx_units import (
    docx_has_notes,
    docx_has_revision_markup,
    docx_paragraph_runs,
    docx_paragraph_text,
    docx_units,
    iter_docx_paragraphs,
    open_docx,
)
from .extraction.ocr import readback_layout_of
from .extraction.reading_order import ocr_turn
from .extraction.xlsx_cells import xlsx_cell_text
from .hidden_text import ReviewedText
from .pdf_content import in_points, place_lines
from .pdf_hidden import (
    has_layers,
    hidden_texts,
    keep_only_pages,
    remove_marks,
    shown_bookmarks,
    write_bookmarks,
)
from .pdf_order import Drawing, missing, neighbours, put_in_order
from .pdf_picture import (
    delete_annotations,
    emptied,
    glyphs_in,
    new_page_like,
    painted_picture,
    shows_only_paint,
)
from .pdf_text import Character, PdfWord, characters_in, page_characters, page_words
from .pdf_unseen import (
    blank_cut_pictures,
    has_unseen_text,
    invisible_characters,
    remove_old_text_layer,
    remove_unseen_content,
)
from .placement import (
    BASE14_FONTS,
    PDF_REPLACEMENT_FONT,
    PlannedReplacement,
    insert_text,
    page_styles,
    pdf_text_width,
    plan_replacements,
    same_line,
    untouched_words,
)
from .redactions import PageArea
from .text_direction import SLANTED, Box, slant, turned, turned_back
from .text_gaps import ocr_text_with_gaps, pdf_text_with_gaps, words_with_gaps
from .value_matching import Repetition, enclosing_word, is_repetition
from .xlsx_hidden import hidden_workbook_texts, keep_only_cells, open_workbook

if TYPE_CHECKING:
    from .extraction.ocr import OcrBackend, OcrWord

SHA256_CHUNK_SIZE: Final = 1024 * 1024
# ``Page.apply_redactions`` writes replacement text via a loop that shrinks
# the font in 0.5 steps and stops at 4 pt. Below that, the box remains silently
# empty — the redaction takes effect, but the caption is missing.
PDF_MIN_REPLACEMENT_FONT_SIZE: Final = 4.0


class ExportError(RuntimeError):
    """Base class for controlled export errors."""

    #: The zero-based PDF pages that failed, if it was not the file as a whole.
    pages: tuple[int, ...] = ()


class ExportValidationError(ExportError, ValueError):
    """Source, target, or replacement position is invalid."""


class PdfVerificationError(ExportError):
    """A mandatory PDF verification check failed."""

    def __init__(self, message: str, *, leftovers: Sequence[PdfLeftover] = ()) -> None:
        super().__init__(message)
        #: Where masked values can still be read.
        self.leftovers = tuple(leftovers)


class OriginalChangedError(ExportError):
    """The source file changed unexpectedly during export."""


class ReadbackError(ExportError):
    """Replacement text drawn in pixels could not be read back.

    Images and scanned PDFs do not reliably carry codes; saving falls back to a
    text file.
    """

    def __init__(self, message: str, *, unread: Sequence[int] = ()) -> None:
        super().__init__(message)
        #: Which of the redactions have the texts that OCR did not read.
        self.unread = tuple(unread)


class PageWay(IntEnum):
    """How a PDF page is written. Each way is safer than the one before, but keeps less."""

    #: MuPDF removes the masked text from the page.
    EDITED = 0
    #: The same, after every line got its own position (:mod:`~presidio_sidecar.pdf_content`).
    PLACED_LINES = 1
    #: The page becomes a picture with a text layer (:mod:`~presidio_sidecar.pdf_picture`).
    PICTURE = 2
    #: The same without a text layer, so the replacements are only part of the picture.
    PICTURE_ONLY = 3


@dataclass(frozen=True, slots=True)
class PdfLeftover:
    """A line in a saved PDF where a masked value can still be read."""

    page_index: int
    rect: tuple[float, float, float, float]
    #: The words that stand there, and the masked value they belong to.
    text: str = field(repr=False)
    value: str = field(repr=False)
    #: Whether the value starts in this line.
    first: bool
    turn: int
    #: Read by OCR in the pixels, not extracted from the file.
    from_ocr: bool = False


@dataclass(frozen=True, slots=True)
class PagePicture:
    """What a page shows that became a picture."""

    digest: bytes
    #: The words that remain on it, in reading order.
    words: tuple[PdfTextLayerWord, ...] = field(repr=False)
    has_text_layer: bool


class _FailedPages:
    """Collects the pages that fail, so that all of them can be repaired at once."""

    def __init__(self) -> None:
        self._first: ExportError | None = None
        self._pages: set[int] = set()

    @contextmanager
    def on_page(self, page_index: int) -> Iterator[None]:
        try:
            yield
        except Exception as error:
            if self._first is None:
                self._first = error if isinstance(error, ExportError) else _page_error(error)
            self._pages.add(page_index)

    def raise_first(self) -> None:
        if self._first is not None:
            self._first.pages = tuple(sorted(self._pages))
            raise self._first


def _page_error(cause: Exception) -> ExportError:
    error = ExportError("Eine PDF-Seite konnte nicht verarbeitet werden.")
    error.__cause__ = cause
    return error


@dataclass(frozen=True, slots=True)
class PdfRedaction:
    """A real PDF redaction on a zero-based page.

    ``removed_text`` is used in memory only for the fail-closed check and is
    intentionally excluded from ``repr`` or export metadata.
    """

    page_index: int
    rect: tuple[float, float, float, float]
    removed_text: str = field(repr=False)
    replacement: str = field(default="", repr=False)
    verify_source_text: bool = True
    fill: tuple[float, float, float] = (0.0, 0.0, 0.0)
    text_color: tuple[float, float, float] = (1.0, 1.0, 1.0)
    font_size: float = 5.0
    finding_text: str | None = field(default=None, repr=False)
    #: Start of the first word of the line: where the replacement text begins;
    #: ``None`` means the start of the box. As seen from the line (``turn``).
    text_x: float | None = None
    #: Position in the source text: reading order of the code in the text layer of
    #: a scan (:class:`PdfTextLayerWord`).
    order: int = 0
    #: Where the check looks for further occurrences of ``finding_text``.
    repetition: Repetition = Repetition.ANYWHERE
    #: Where the text was, once ``rect`` has grown to the size of the replacement.
    removed_rect: tuple[float, float, float, float] | None = None
    #: How far the line is turned clockwise on the unrotated page.
    turn: int = 0

    def __post_init__(self) -> None:
        if isinstance(self.page_index, bool) or self.page_index < 0:
            raise ExportValidationError("PDF-Seitenindex muss nullbasiert und positiv sein.")
        if len(self.rect) != 4 or not all(
            isinstance(value, int | float) and math.isfinite(value) for value in self.rect
        ):
            raise ExportValidationError("PDF-Rechteck braucht vier endliche Koordinaten.")
        x0, y0, x1, y1 = (float(value) for value in self.rect)
        if x1 <= x0 or y1 <= y0:
            raise ExportValidationError("PDF-Rechteck muss eine positive Flaeche haben.")
        if not isinstance(self.removed_text, str) or not self.removed_text.strip():
            raise ExportValidationError("PDF-Redaktion braucht den zu pruefenden entfernten Text.")
        finding_text = self.removed_text if self.finding_text is None else self.finding_text
        if not isinstance(finding_text, str) or not finding_text.strip():
            raise ExportValidationError("PDF-Redaktion braucht den vollstaendigen Findingtext.")
        if not isinstance(self.replacement, str):
            raise ExportValidationError("PDF-Replacement muss Text sein.")
        if not isinstance(self.verify_source_text, bool):
            raise ExportValidationError("verify_source_text muss boolesch sein.")
        if not isinstance(self.repetition, Repetition):
            raise ExportValidationError("PDF-Redaktion braucht eine gueltige Wiederholungsregel.")
        if len(self.fill) != 3 or not all(
            isinstance(value, int | float) and 0.0 <= value <= 1.0 for value in self.fill
        ):
            raise ExportValidationError("PDF-Fuellfarbe braucht drei Werte zwischen 0 und 1.")
        if len(self.text_color) != 3 or not all(
            isinstance(value, int | float) and 0.0 <= value <= 1.0 for value in self.text_color
        ):
            raise ExportValidationError("PDF-Textfarbe braucht drei Werte zwischen 0 und 1.")
        if (
            isinstance(self.font_size, bool)
            or not isinstance(self.font_size, int | float)
            or not math.isfinite(self.font_size)
            or self.font_size <= 0
        ):
            raise ExportValidationError("PDF-Schriftgroesse muss positiv und endlich sein.")
        object.__setattr__(self, "rect", (x0, y0, x1, y1))
        object.__setattr__(self, "fill", tuple(float(value) for value in self.fill))
        object.__setattr__(
            self,
            "text_color",
            tuple(float(value) for value in self.text_color),
        )
        object.__setattr__(self, "font_size", float(self.font_size))
        object.__setattr__(self, "finding_text", finding_text)
        if self.turn not in (0, 90, 180, 270):
            raise ExportValidationError("PDF-Zeilen laufen waagrecht oder senkrecht.")
        if self.text_x is not None:
            start, _top, end, _bottom = turned(self.rect, self.turn)
            if (
                isinstance(self.text_x, bool)
                or not isinstance(self.text_x, int | float)
                or not start <= self.text_x <= end
            ):
                raise ExportValidationError("PDF-Textanfang muss in der Box liegen.")
            object.__setattr__(self, "text_x", float(self.text_x))


@dataclass(frozen=True, slots=True)
class PdfRetainedText:
    """A PDF text region intentionally retained during review.

    The region binds a plain-text exception to exactly the detected finding.
    This allows the verification to permit identical but differently decided values
    without exposing unknown further occurrences of the same value.
    """

    page_index: int
    rect: tuple[float, float, float, float]
    text: str = field(repr=False)
    finding_text: str | None = field(default=None, repr=False)
    verify_source_text: bool = True
    #: The words in the region with NUL characters instead of what is masked there, and the
    #: same without what is kept on purpose. "Huber/Maier" is one word, but two findings.
    words: str = field(default="", repr=False)
    not_kept: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.page_index, bool) or self.page_index < 0:
            raise ExportValidationError("PDF-Seitenindex muss nullbasiert und positiv sein.")
        if len(self.rect) != 4 or not all(
            isinstance(value, int | float) and math.isfinite(value) for value in self.rect
        ):
            raise ExportValidationError("PDF-Rechteck braucht vier endliche Koordinaten.")
        x0, y0, x1, y1 = (float(value) for value in self.rect)
        if x1 <= x0 or y1 <= y0:
            raise ExportValidationError("PDF-Rechteck muss eine positive Flaeche haben.")
        if not isinstance(self.text, str) or not self.text.strip():
            raise ExportValidationError("Beibehaltener PDF-Text darf nicht leer sein.")
        finding_text = self.text if self.finding_text is None else self.finding_text
        if not isinstance(finding_text, str) or not finding_text.strip():
            raise ExportValidationError("Beibehaltener PDF-Findingtext darf nicht leer sein.")
        if not isinstance(self.verify_source_text, bool):
            raise ExportValidationError("verify_source_text muss boolesch sein.")
        if len(self.words) != len(self.not_kept):
            raise ExportValidationError("Beibehaltener PDF-Text passt nicht zu seinen Woertern.")
        object.__setattr__(self, "rect", (x0, y0, x1, y1))
        object.__setattr__(self, "finding_text", finding_text)


@dataclass(frozen=True, slots=True)
class PdfTextLayerWord:
    """A word from the invisible text layer of a scan.

    The box is unrotated in PDF points, just like the OCR segments from extraction;
    ``text`` is a word that remains after masking.
    """

    page_index: int
    rect: tuple[float, float, float, float]
    text: str = field(repr=False)
    #: Position in the source: Words and codes appear in the text layer in
    #: this order – so an AI reads "Tel: <<PHONE_…>>" together.
    order: int = 0
    #: How far the line is turned clockwise on the unrotated page.
    turn: int = 0
    #: Whether OCR read the word in the pixels. Otherwise, it is text in the source.
    from_ocr: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.page_index, bool) or self.page_index < 0:
            raise ExportValidationError("PDF-Seitenindex muss nullbasiert und positiv sein.")
        if len(self.rect) != 4 or not all(
            isinstance(value, int | float) and math.isfinite(value) for value in self.rect
        ):
            raise ExportValidationError("PDF-Rechteck braucht vier endliche Koordinaten.")
        x0, y0, x1, y1 = (float(value) for value in self.rect)
        if x1 <= x0 or y1 <= y0:
            raise ExportValidationError("PDF-Rechteck muss eine positive Flaeche haben.")
        if not isinstance(self.text, str) or not self.text.strip():
            raise ExportValidationError("Ein Wort der Textebene darf nicht leer sein.")
        object.__setattr__(self, "rect", (x0, y0, x1, y1))


@dataclass(frozen=True, slots=True)
class DocxReplacement:
    """Replacement within a DOCX text unit.

    Stable ``target_id`` values are provided by :func:`read_docx_text_units`. Offsets
    refer to the concatenated text of all runs in the paragraph.
    """

    target_id: str
    start: int
    end: int
    replacement: str = field(repr=False)
    expected_text: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        _validate_text_replacement(
            self.target_id,
            self.start,
            self.end,
            self.replacement,
            self.expected_text,
        )


@dataclass(frozen=True, slots=True)
class XlsxReplacement:
    """Replacement inside a string cell of an XLSX workbook."""

    sheet_name: str
    cell: str
    start: int
    end: int
    replacement: str = field(repr=False)
    expected_text: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.sheet_name, str) or not self.sheet_name:
            raise ExportValidationError("XLSX-Replacement braucht einen Blattnamen.")
        try:
            coordinate_to_tuple(self.cell)
        except (TypeError, ValueError) as error:
            raise ExportValidationError("Ungueltige XLSX-Zelladresse.") from error
        _validate_text_replacement(
            f"{self.sheet_name}!{self.cell}",
            self.start,
            self.end,
            self.replacement,
            self.expected_text,
        )
        object.__setattr__(self, "cell", self.cell.upper())


@dataclass(frozen=True, slots=True)
class XlsxSheetReplacement:
    """Replacement inside a zero-based indexed sheet name."""

    sheet_index: int
    start: int
    end: int
    replacement: str = field(repr=False)
    expected_text: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if isinstance(self.sheet_index, bool) or self.sheet_index < 0:
            raise ExportValidationError("XLSX-Blattindex muss nullbasiert und positiv sein.")
        _validate_text_replacement(
            f"sheet:{self.sheet_index}",
            self.start,
            self.end,
            self.replacement,
            self.expected_text,
        )


@dataclass(frozen=True, slots=True)
class ImageText:
    """Replacement text drawn into an image export.

    Position and size come from the placement plan (``x``, ``baseline``,
    ``size`` in pixels, as seen from the line); ``box`` is the text box where the
    reverse-reading check reads, ``font`` is the Base-14 font whose metrics the
    plan calculated.
    """

    value: str = field(repr=False)
    box: tuple[int, int, int, int]
    x: float
    baseline: float
    size: float
    color: tuple[int, int, int] = (0, 0, 0)
    font: str = PDF_REPLACEMENT_FONT
    #: How far the line is turned clockwise in the image.
    turn: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not self.value.strip():
            raise ExportValidationError("Bild-Ersatztext darf nicht leer sein.")
        if self.turn not in (0, 90, 180, 270):
            raise ExportValidationError("Bild-Zeilen laufen waagrecht oder senkrecht.")
        _validate_pixel_rect(self.box, "Bild-Textbox")
        if (
            not all(
                isinstance(value, int | float)
                and not isinstance(value, bool)
                and math.isfinite(value)
                for value in (self.x, self.baseline, self.size)
            )
            or self.size <= 0
        ):
            raise ExportValidationError("Bild-Ersatztext braucht Lage und positive Groesse.")
        if self.font not in BASE14_FONTS.values():
            raise ExportValidationError("Bild-Ersatztext braucht eine Base-14-Schrift.")
        _validate_pixel_color(self.color, "Bild-Textfarbe")


@dataclass(frozen=True, slots=True)
class ImageRedaction:
    """Pixel-level redaction in an EXIF-oriented PNG/JPG.

    Coordinates are half-open (``left, top, right, bottom``) and refer to the
    image normalized by :func:`PIL.ImageOps.exif_transpose`.
    With ``text``, the export additionally draws the replacement text into the area
    and reads it back via OCR afterwards.
    """

    rect: tuple[int, int, int, int]
    fill: tuple[int, int, int] = (0, 0, 0)
    text: ImageText | None = None
    freehand: bool = False

    def __post_init__(self) -> None:
        if len(self.rect) != 4 or not all(
            isinstance(value, int) and not isinstance(value, bool) for value in self.rect
        ):
            raise ExportValidationError("Bild-Rechteck braucht vier Ganzzahlkoordinaten.")
        left, top, right, bottom = self.rect
        if left < 0 or top < 0 or right <= left or bottom <= top:
            raise ExportValidationError("Bild-Rechteck muss eine positive Flaeche haben.")
        _validate_pixel_color(self.fill, "Bild-Fuellfarbe")
        if self.text is not None and not isinstance(self.text, ImageText):
            raise ExportValidationError("Bild-Ersatztext hat einen ungueltigen Typ.")


def _validate_pixel_rect(rect: Sequence[object], label: str) -> None:
    if len(rect) != 4 or not all(
        isinstance(value, int) and not isinstance(value, bool) for value in rect
    ):
        raise ExportValidationError(f"{label} braucht vier Ganzzahlkoordinaten.")
    left, top, right, bottom = rect  # type: ignore[misc]
    if left < 0 or top < 0 or right <= left or bottom <= top:
        raise ExportValidationError(f"{label} muss eine positive Flaeche haben.")


def _validate_pixel_color(color: Sequence[object], label: str) -> None:
    if len(color) != 3 or not all(
        isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 255
        for value in color
    ):
        raise ExportValidationError(f"{label} braucht drei Byte-Werte.")


@dataclass(frozen=True, slots=True)
class DocxTextUnit:
    """Ein adressierbarer Absatz samt flachem Text."""

    target_id: str
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class ExportVerification:
    rendered_pages: int = 0
    text_extraction_checked: bool = False
    verified_targets: int = 0
    #: placeholder texts in pixels that OCR read back (image, scan).
    readback_checked: int = 0
    #: Words from the invisible text layer of a scan.
    text_layer_words: int = 0
    #: Pages that became pictures, because their text could not be edited without damage.
    picture_pages: int = 0
    #: Masked in addition, because the check still found a masked value there.
    further_places: int = 0
    #: Texts in pixels that OCR did not read back, so they became black bars.
    blackened_texts: int = 0


@dataclass(frozen=True, slots=True)
class ExportResult:
    path: Path
    sha256: str
    size_bytes: int
    source_sha256: str
    verification: ExportVerification


def read_docx_text_units(source: Path | str) -> tuple[DocxTextUnit, ...]:
    """Reads the text sections addressable by the DOCX exporter."""

    source_path = Path(source)
    if not source_path.is_file():
        raise ExportValidationError("DOCX-Quelldatei wurde nicht gefunden.")
    document = _open_supported_docx(source_path)
    return tuple(
        DocxTextUnit(target_id, _paragraph_text(paragraph))
        for target_id, paragraph in _iter_docx_paragraphs(document)
    )


def export_redacted_pdf(
    source: Path | str,
    destination: Path | str,
    redactions: Iterable[PdfRedaction],
    *,
    areas: Sequence[PageArea] = (),
    retained_text: Iterable[PdfRetainedText] = (),
    text_layer: Iterable[PdfTextLayerWord] = (),
    ways: Mapping[int, PageWay] | None = None,
    page_words_of: Callable[[int], Sequence[PdfTextLayerWord]] = lambda _page_index: (),
    scans: Collection[int] = (),
    shown: Callable[[str], str | None] = lambda _text: None,
    ocr_backend: OcrBackend | None = None,
    ocr_languages: tuple[str, ...] = ("deu", "eng"),
    ocr_dpi: int = 300,
) -> ExportResult:
    """Creates a new, genuinely redacted and mandatory reviewed PDF.

    ``text_layer`` contains the OCR words that remain for scans: They
    appear as an invisible text layer (Render Mode 3) over the page image,
    as with OCRmyPDF. The codes themselves appear as visible text –
    together an AI reads the text including codes.

    This is a single, strict attempt. An error names the pages it happened on, and
    :func:`~presidio_sidecar.protected_pdf.export_protected_pdf` tries again with
    another of the ``ways`` for them. ``page_words_of`` returns the words that remain
    on a page, for the text layer of a page that becomes a picture.

    The review does not show everything in a file (:mod:`~presidio_sidecar.pdf_hidden`).
    ``scans`` are the pages that it read with OCR, although they can have a text layer.
    ``shown`` returns how the document shows the title of a bookmark after masking.
    """

    source_path, destination_path, source_hash = _prepare_export(
        source,
        destination,
        suffixes={".pdf"},
    )
    requested = tuple(redactions)
    if (not requested and not areas) or not all(
        isinstance(item, PdfRedaction) for item in requested
    ):
        raise ExportValidationError("PDF-Export braucht mindestens eine gueltige Redaktion.")
    retained = tuple(retained_text)
    if not all(isinstance(item, PdfRetainedText) for item in retained):
        raise ExportValidationError("Beibehaltener PDF-Text braucht positionierte Regionen.")
    layer = list(text_layer)
    if not all(isinstance(item, PdfTextLayerWord) for item in layer):
        raise ExportValidationError("Die Textebene braucht positionierte Woerter.")
    ocr_redactions = tuple(item for item in requested if not item.verify_source_text)
    _validate_pdf_ocr_verification(
        ocr_redactions,
        ocr_backend=ocr_backend,
        ocr_languages=ocr_languages,
        ocr_dpi=ocr_dpi,
    )

    with _temporary_file(destination_path) as temporary:
        with fitz.open(source_path) as document:
            if document.page_count < 1:
                raise ExportValidationError("PDF hat keine Seiten.")
            grouped: dict[int, list[PdfRedaction]] = defaultdict(list)
            for item in requested:
                if item.page_index >= document.page_count:
                    raise ExportValidationError("PDF-Redaktion verweist auf keine Seite.")
                grouped[item.page_index].append(item)
            if any(item.page_index >= document.page_count for item in layer):
                raise ExportValidationError("Ein Wort der Textebene verweist auf keine Seite.")

            placed: dict[PdfRedaction, PdfRedaction] = {}
            # Codes on scanned pages set the text layer first, in reading order.
            codes: list[_PendingText] = []
            boxes: dict[int, list[fitz.Rect]] = defaultdict(list)
            for area in areas:
                if not 0 <= area.page < document.page_count:
                    raise ExportValidationError("Ungültige Seite für die Schwärzung.")
                boxes[area.page].append(fitz.Rect(area.rect))
            ways = dict(ways or {})
            pictures: dict[int, PagePicture] = {}
            # Without any page of the old file, a new one cannot carry over its problems.
            only_pictures = all(
                ways.get(page_index, PageWay.EDITED) >= PageWay.PICTURE
                for page_index in range(document.page_count)
            )
            target = fitz.open() if only_pictures else document
            edited = [
                page_index
                for page_index in range(document.page_count)
                if ways.get(page_index, PageWay.EDITED) < PageWay.PICTURE
            ]
            bookmarks = shown_bookmarks(document, shown)
            failed = _FailedPages()
            if has_layers(document):
                remove_marks(document, edited, failed.on_page)
            for page_index in set(edited).intersection(scans):
                with failed.on_page(page_index):
                    remove_old_text_layer(document.load_page(page_index))
            failed.raise_first()
            for page_index in sorted(grouped.keys() | boxes.keys() | ways.keys()):
                with failed.on_page(page_index):
                    page = in_points(document.load_page(page_index))
                    items, page_areas = grouped[page_index], boxes[page_index]
                    way = ways.get(page_index, PageWay.EDITED)
                    if way >= PageWay.PICTURE:
                        words = [word for word in layer if word.page_index == page_index]
                        layer = [word for word in layer if word.page_index != page_index]
                        with_text = way is PageWay.PICTURE
                        changed, picture = _picture_for_pdf_page(
                            page,
                            target,
                            items,
                            areas=page_areas,
                            words=[*words, *page_words_of(page_index)],
                            codes=codes if with_text else None,
                        )
                        placed |= changed
                        pictures[page_index] = picture
                        layer += picture.words if with_text else ()
                        continue
                    if way is PageWay.PLACED_LINES:
                        page = place_lines(page)
                    if items or page_areas:
                        placed |= redact_pdf_page(
                            page,
                            items,
                            areas=page_areas,
                            scan_codes=codes,
                            tolerance=_word_tolerance(way),
                            in_order=True,
                        )
            failed.raise_first()
            requested = tuple(placed.get(item, item) for item in requested)

            _sanitize_pdf_document(target)
            for page_index in edited:
                with failed.on_page(page_index):
                    remove_unseen_content(target.load_page(page_index))
            blank_cut_pictures(target, edited, failed.on_page)
            keep_only_pages(target, failed.on_page)
            failed.raise_first()
            write_bookmarks(target, bookmarks)
            # Only after cleaning, because this text is invisible as well.
            _insert_text_layer(target, layer, codes)
            target.save(
                temporary,
                garbage=4,
                clean=True,
                deflate=True,
            )

        verification = verify_redacted_pdf(
            temporary,
            (item.finding_text for item in requested if item.repetition is not Repetition.NOWHERE),
            source=source_path,
            areas=areas,
            positioned_redactions=requested,
            required_redactions=(item for item in requested if item.replacement),
            retained_text=retained,
            ways=ways,
            pictures=pictures,
            scans=scans,
            text_layer=layer,
            bookmarks=[bookmark.title for bookmark in bookmarks],
            ocr_redactions=ocr_redactions,
            ocr_backend=ocr_backend,
            ocr_languages=ocr_languages,
            ocr_dpi=ocr_dpi,
        )
        return _publish_export(
            source_path,
            destination_path,
            temporary,
            source_hash,
            replace(verification, text_layer_words=len(layer), picture_pages=len(pictures)),
        )


#: Position of the baseline of an invisible word: Proportion of the box height above
#: the bottom edge (space for descenders).
_TEXT_LAYER_DESCENT: Final = 0.2


@dataclass(frozen=True, slots=True)
class _PendingText:
    """A visible code on a scan page, set with the text layer."""

    page_index: int
    order: int
    origin: tuple[float, float]
    text: str = field(repr=False)
    fontname: str
    size: float
    color: tuple[float, float, float]
    turn: int = 0


def _insert_text_layer(
    document: fitz.Document,
    words: Sequence[PdfTextLayerWord],
    codes: Sequence[_PendingText] = (),
) -> None:
    """Places the invisible text layer of a scan over the pages.

    Each word is stretched along its line to the width of its OCR box, so
    that selecting and searching in a viewer lands where the word is in the image.
    The visible codes of the page appear in their place in the source
    in between: Anyone reading the text in content order (copying, an AI)
    gets "Tel: <<PHONE_…>>" instead of all codes first. Set
    unrotated like the replacement texts.
    """

    by_page: dict[int, list[PdfTextLayerWord | _PendingText]] = defaultdict(list)
    for item in (*words, *codes):
        by_page[item.page_index].append(item)
    for page_index, items in sorted(by_page.items()):
        page = document.load_page(page_index)
        rotation = page.rotation
        if rotation:
            page.set_rotation(0)
        try:
            layer = page.new_shape()
            for word in sorted(items, key=lambda item: item.order):
                if isinstance(word, _PendingText):
                    insert_text(
                        layer,
                        word.origin,
                        word.text,
                        fontname=word.fontname,
                        fontsize=word.size,
                        color=word.color,
                        rotate=-word.turn % 360,
                    )
                    continue
                rect = fitz.Rect(turned(word.rect, word.turn))
                size = rect.height
                length = pdf_text_width(word.text, PDF_REPLACEMENT_FONT, size)
                if length <= 0:
                    continue
                start = (rect.x0, rect.y1 - size * _TEXT_LAYER_DESCENT)
                origin = fitz.Point(turned_back(start * 2, word.turn)[:2])
                stretch = (rect.width / length, 1)
                insert_text(
                    layer,
                    origin,
                    word.text,
                    fontname=PDF_REPLACEMENT_FONT,
                    fontsize=size,
                    render_mode=3,
                    # PyMuPDF stretches the page, not the line.
                    morph=(origin, fitz.Matrix(*stretch[:: -1 if word.turn % 180 else 1])),
                    rotate=-word.turn % 360,
                )
            layer.commit()
        finally:
            if rotation:
                page.set_rotation(rotation)


# MuPDF can shift a word's origin by a fraction of a point when rewriting a
# text run. Rounding each coordinate independently can turn that into a full
# point at a rounding boundary.
_PDF_WORD_TOLERANCE_PT: Final = 0.05
#: With :attr:`PageWay.PLACED_LINES`, a word may move by this much. Nobody sees that, and the
#: next way would lose the text of the page.
_PDF_WORD_SHIFT_PT: Final = 1.0


def _word_tolerance(way: PageWay | None) -> float:
    return _PDF_WORD_SHIFT_PT if way is PageWay.PLACED_LINES else _PDF_WORD_TOLERANCE_PT


def redact_pdf_page(
    page: fitz.Page,
    redactions: Sequence[PdfRedaction],
    *,
    scan_codes: list[_PendingText] | None = None,
    areas: Sequence[fitz.Rect] = (),
    tolerance: float = _PDF_WORD_TOLERANCE_PT,
    in_order: bool = False,
) -> dict[PdfRedaction, PdfRedaction]:
    """Edit a page in memory: remove content, then draw areas and replacements.

    The export calls this per page, as does the view's control image
    (:func:`~presidio_sidecar.rendering.render_result_page_png`) – so
    the control image shows exactly what would be saved. Returns
    the redaction versions that the mandatory check validates.

    With ``scan_codes``, OCR location codes are not drawn but
    collected there; the export merges them with the text layer
    (same position, same font). ``tolerance`` is how far another word may move.
    ``in_order`` puts the replacements between the texts in the content of the page.
    It looks the same, so the control image does not need it.
    """

    _validate_pdf_redaction_sources(page, redactions)
    # MuPDF would carry out the marks of another program together with ours.
    for mark in list(page.annots(types=[fitz.PDF_ANNOT_REDACT])):
        page.delete_annot(mark)
    # Read before removal, like the typography of the places in the plan.
    words = page_words(page)
    plans = _plan_pdf_page(page, words, redactions, areas)
    protected, letters = _protected_pdf_text(page, redactions, areas)
    slanted = [fitz.Rect(word.box) for word in words if slant(word.direction) > SLANTED]
    pictures = [fitz.Rect(info["bbox"]) for info in page.get_image_info()]
    characters = page_characters(page, annotations=False, spaces=True) if in_order and plans else []
    # Unlike line-based masks, remove the entire area, including vector art and pixels.
    removal = list(areas)
    crossed: list[fitz.Rect] = []
    pixels: list[fitz.Rect] = []
    for plan in plans:
        item = redactions[plan.index]
        rect = fitz.Rect(item.rect)
        if not item.verify_source_text:
            # OCR text is embedded in image pixels: the whole box must be removed.
            removal.append(rect)
            continue
        if any(plan.removal.intersects(picture) for picture in pictures):
            # Scan pixels may extend below the text layer. Only the image needs
            # that extra space: keep text removal clear of the neighboring line.
            pixels.append(plan.removal)
        # A slanted line, such as a watermark, crosses the middle of other lines as well.
        middle = _middle_of_line(item.rect, item.turn)
        (crossed if any(rect.intersects(box) for box in slanted) else removal).append(middle)
    # Text first: each pass rewrites the page, and MuPDF moves the text after a removed
    # one if an earlier pass has already dropped its start position ("0 0 Td").
    _remove_from_pdf_page(page, removal)
    _remove_remaining_characters(page, [item.rect for item in redactions])
    _remove_from_pdf_page(page, pixels, text=False, line_art=False)
    _remove_from_pdf_page(page, crossed, text=False)
    placed = _draw_pdf_replacements(
        page, redactions, plans, scan_codes=scan_codes, characters=characters
    )
    for area in areas:
        page.draw_rect(area, color=None, fill=(0, 0, 0), width=0, overlay=True)
    _verify_protected_pdf_words(page, protected, letters=letters, tolerance=tolerance)
    return placed


def _plan_pdf_page(
    page: fitz.Page,
    words: Sequence[PdfWord],
    redactions: Sequence[PdfRedaction],
    areas: Sequence[fitz.Rect],
) -> tuple[PlannedReplacement, ...]:
    crop = page.cropbox
    boxes = [fitz.Rect(word.box) for word in words]
    return plan_replacements(
        fitz.Rect(0, 0, crop.width, crop.height),
        [*(boxes[index] for index in _untouched(boxes, redactions, areas)), *areas],
        redactions,
        page_styles(page),
    )


def _picture_for_pdf_page(
    page: fitz.Page,
    target: fitz.Document,
    redactions: Sequence[PdfRedaction],
    *,
    areas: Sequence[fitz.Rect],
    words: Sequence[PdfTextLayerWord],
    codes: list[_PendingText] | None,
) -> tuple[dict[PdfRedaction, PdfRedaction], PagePicture]:
    """Puts a picture of the masked page into ``target``, as if it was a scan.

    ``words`` are those that remain after masking. ``codes`` collects the replacements for the
    text layer; without it, they become part of the picture.
    """

    _validate_pdf_redaction_sources(page, redactions)
    rotation = page.rotation
    page.set_rotation(0)
    plans = _plan_pdf_page(page, page_words(page), redactions, areas)
    places = [redactions[plan.index] for plan in plans]
    glyphs = glyphs_in(page, [(item.rect, item.turn) for item in places])
    paints: list[tuple[Sequence[float], tuple[float, float, float]]] = []
    for plan, item, ink in zip(plans, places, glyphs, strict=True):
        color = (0.0, 0.0, 0.0) if plan.blackened else item.fill
        paints += ((box, color) for box in (plan.cover, item.rect, *ink))
    paints += ((area, (0.0, 0.0, 0.0)) for area in areas)
    picture = painted_picture(page, paints)
    if not shows_only_paint(picture, page, paints):
        raise PdfVerificationError("Eine maskierte Stelle ist im Bild ihrer Seite noch sichtbar.")
    kept = _words_in_picture(page, words, redactions, areas)

    page = emptied(page) if target is page.parent else new_page_like(target, page)
    page.set_rotation(0)
    page.insert_image(page.rect, stream=picture, keep_proportion=False)
    placed = _draw_pdf_replacements(
        page, redactions, plans, scan_codes=codes, all_codes=codes is not None
    )
    for area in areas:
        page.draw_rect(area, color=None, fill=(0, 0, 0), width=0, overlay=True)
    if codes is None:
        picture = painted_picture(page, ())
        page = emptied(page)
        page.insert_image(page.rect, stream=picture, keep_proportion=False)
    page.set_rotation(rotation)
    return placed, PagePicture(
        digest=fitz.Pixmap(picture).digest,
        words=tuple(kept),
        has_text_layer=codes is not None,
    )


def _words_in_picture(
    page: fitz.Page,
    words: Sequence[PdfTextLayerWord],
    redactions: Sequence[PdfRedaction],
    areas: Sequence[fitz.Rect],
) -> list[PdfTextLayerWord]:
    """Those of the ``words`` that no place touches and that the picture shows.

    Form fields and notes are missing in it, because the export deletes them on every page.
    The words of a scan are only in its pixels.
    """

    words = sorted(words, key=lambda word: word.order)
    boxes = [fitz.Rect(word.rect) for word in words]
    kept = [words[index] for index in _untouched(boxes, redactions, areas)]
    shown = characters_in(page_characters(page, annotations=False), [word.rect for word in kept])
    return [word for word, found in zip(kept, shown, strict=True) if found or word.from_ocr]


def _remove_from_pdf_page(
    page: fitz.Page, places: Sequence[fitz.Rect], *, text: bool = True, line_art: bool = True
) -> None:
    """Removes pixels, line art and text of these places from the page.

    A Shape/Rectangle alone would not be a redaction and is not an allowed code path
    here; :func:`_draw_pdf_replacements` draws it only after the removal.
    """

    if not places:
        return
    for place in places:
        page.add_redact_annot(place, fill=False, cross_out=False)
    applied = page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_PIXELS,
        graphics=(
            fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED
            if line_art
            else fitz.PDF_REDACT_LINE_ART_NONE
        ),
        text=fitz.PDF_REDACT_TEXT_REMOVE if text else fitz.PDF_REDACT_TEXT_NONE,
    )
    if not applied:
        raise ExportError("PyMuPDF hat keine PDF-Redaktion angewendet.")


#: Proportion of line height that the removal box leaves free above and below.
#: MuPDF removes every character whose (full) glyph box touches the box;
#: in tightly spaced lines, these boxes protrude into the neighboring line. The center
#: of the line, however, only touches its own characters.
PDF_REMOVAL_INSET: Final = 0.3


def _middle_of_line(rect: Sequence[float], turn: int) -> fitz.Rect:
    x0, y0, x1, y1 = turned(rect, turn)
    inset = (y1 - y0) * PDF_REMOVAL_INSET
    return fitz.Rect(turned_back((x0, y0 + inset, x1, y1 - inset), turn))


def _remove_remaining_characters(
    page: fitz.Page, places: Sequence[tuple[float, float, float, float]]
) -> None:
    """Whatever a place covers must be gone from the file, down to the last character.

    The middle of a line misses small print that overlaps it, and a slanted line has no
    such middle: it crosses its own box and those of its neighbors. In these cases, each
    character is removed on its own. Form fields and notes do not count, because
    :func:`_sanitize_pdf_document` deletes them as a whole.
    """

    def remaining() -> list[list[Character]]:
        characters = page_characters(page, annotations=False)
        return [left for left in characters_in(characters, places) if left]

    spots = [spot for left in remaining() for spot in _removal_spots(left)]
    _remove_from_pdf_page(page, spots)
    if spots and remaining():
        raise PdfVerificationError("Text an einer markierten Stelle ist weiterhin lesbar.")


#: Half the size of the spot that removes a single character.
_REMOVAL_SPOT_PT: Final = 0.05
#: How far the spot moves from the middle of a character towards the other characters of
#: its line, as a share of its box. The box of a slanted character is much larger than the
#: character, so the last one of the word before can reach the middle of the first one.
_REMOVAL_SPOT_SHIFT: Final = 0.3


def _removal_spots(characters: Sequence[Character]) -> Iterator[fitz.Rect]:
    lines: dict[int, list[Character]] = defaultdict(list)
    for char in characters:
        lines[char.line].append(char)
    for line in lines.values():
        boxes = [fitz.Rect(char.box) for char in line]
        middle_x = sum(box.x0 + box.x1 for box in boxes) / 2 / len(boxes)
        middle_y = sum(box.y0 + box.y1 for box in boxes) / 2 / len(boxes)
        for box in boxes:
            x, y = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
            away = max(
                abs(middle_x - x) / max(box.width, _REMOVAL_SPOT_PT),
                abs(middle_y - y) / max(box.height, _REMOVAL_SPOT_PT),
            )
            share = min(1.0, _REMOVAL_SPOT_SHIFT / away) if away else 0.0
            x, y = x + (middle_x - x) * share, y + (middle_y - y) * share
            yield fitz.Rect(
                x - _REMOVAL_SPOT_PT,
                y - _REMOVAL_SPOT_PT,
                x + _REMOVAL_SPOT_PT,
                y + _REMOVAL_SPOT_PT,
            )


def _untouched(
    words: Sequence[fitz.Rect], redactions: Sequence[PdfRedaction], areas: Sequence[fitz.Rect]
) -> list[int]:
    """Indices of the words that neither a redaction nor a drawn area touches."""

    # A saved redaction has grown to the size of its replacement.
    places = [fitz.Rect(item.removed_rect or item.rect) for item in redactions]
    return [
        index
        for index in untouched_words(words, places, [item.turn for item in redactions])
        if not any(words[index].intersects(area) for area in areas)
    ]


#: How far a word may reach out of a place that masks all of it, for rounding.
_COVERED_TOLERANCE_PT: Final = 0.1


def _protected_pdf_text(
    page: fitz.Page, redactions: Sequence[PdfRedaction], areas: Sequence[fitz.Rect]
) -> tuple[tuple[tuple[fitz.Rect, str], ...], tuple[Character, ...]]:
    """Text that is not meant as redactions – it must survive the export.

    First the whole words, and then the remaining letters of words that are only masked in
    part. A ligature only counts once: its other letters have no width. Not included are form
    fields and notes, which are deleted from every page.
    """

    words = page_words(page, annotations=False)
    boxes = [fitz.Rect(word.box) for word in words]
    untouched = _untouched(boxes, redactions, areas)
    places = [*(fitz.Rect(item.removed_rect or item.rect) for item in redactions), *areas]
    margin = _COVERED_TOLERANCE_PT
    covers = [place + (-margin, -margin, margin, margin) for place in places]
    cut = [
        boxes[index]
        for index in sorted(set(range(len(boxes))).difference(untouched))
        if not any(cover.contains(boxes[index]) for cover in covers)
    ]
    letters: tuple[Character, ...] = ()
    if cut:
        found = characters_in(page_characters(page, annotations=False), cut)
        letters = tuple(
            char
            for characters in found
            for char in characters
            if not (fitz.Rect(char.box).is_empty or any(p.intersects(char.box) for p in places))
        )
    return tuple((boxes[index], words[index].text) for index in untouched), letters


def _verify_protected_pdf_words(
    page: fitz.Page,
    protected: Sequence[tuple[fitz.Rect, str]],
    *,
    letters: Sequence[Character] = (),
    tolerance: float = _PDF_WORD_TOLERANCE_PT,
) -> None:
    def in_place(box: Sequence[float], other: Sequence[float]) -> bool:
        return max(abs(box[0] - other[0]), abs(box[1] - other[1])) <= tolerance

    remaining: dict[str, list[Box]] = defaultdict(list)
    for word in page_words(page, annotations=False):
        remaining[word.text].append(word.box)

    found: dict[str, list[Box]] = defaultdict(list)
    missing: list[tuple[Box, str]] = []
    for rect, text in protected:
        box = tuple(rect)
        position = next((other for other in remaining[text] if in_place(box, other)), None)
        if position is None:
            missing.append((box, text))
        else:
            remaining[text].remove(position)
            found[text].append(position)
    if not missing and not letters:
        return
    lost = PdfVerificationError(
        "Die PDF-Redaktion hat Text ausserhalb der markierten Stellen entfernt."
    )
    left = page_characters(page, annotations=False)
    # Without the text between them, two words can read as one. The characters tell.
    places = characters_in(left, [box for box, _text in missing])
    for (box, text), characters in zip(missing, places, strict=True):
        if (
            "".join(char.text for char in characters) != text
            or not in_place(box, [min(char.box[side] for char in characters) for side in (0, 1)])
            # A word that was printed twice, one over the other, has to be there twice.
            or any(in_place(box, other) for other in found[text])
        ):
            raise lost
        found[text].append(box)
    origins: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for char in left if letters else ():
        origins[char.text].append(char.origin)
    if not all(
        any(in_place(char.origin, other) for other in origins[char.text]) for char in letters
    ):
        raise lost


def _draw_pdf_replacements(
    page: fitz.Page,
    redactions: Sequence[PdfRedaction],
    plans: Sequence[PlannedReplacement],
    *,
    scan_codes: list[_PendingText] | None = None,
    all_codes: bool = False,
    characters: Sequence[Character] = (),
) -> dict[PdfRedaction, PdfRedaction]:
    """Draws areas and replacement texts after removal.

    Returns for each redaction the version to be validated: with the
    actually described box, or without replacement text if it found no space.
    ``scan_codes`` gets the codes of OCR places, or ``all_codes`` of the page.
    With the ``characters`` before the removal, the drawings go where the originals were.
    """

    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    try:
        result: dict[PdfRedaction, PdfRedaction] = {}
        drawings: list[tuple[int, Drawing]] = []
        if characters:
            page.wrap_contents()
        before = page.get_contents()
        left = page_characters(page, annotations=False, spaces=True) if characters else []
        removed = missing(characters, left)
        for plan in plans:
            known = len(page.get_contents())
            item = redactions[plan.index]
            cover = plan.cover
            verified = item
            if plan.text_rect is not None or tuple(cover) != item.rect:
                verified = replace(item, rect=tuple(cover), removed_rect=item.rect)
            if plan.blackened:
                verified = replace(verified, replacement="", fill=(0.0, 0.0, 0.0))
            page.draw_rect(
                cover,
                color=None,
                fill=verified.fill,
                width=0,
                overlay=True,
            )
            origin = plan.origin
            if (
                origin is not None
                and scan_codes is not None
                and (all_codes or not item.verify_source_text)
            ):
                scan_codes.append(
                    _PendingText(
                        page_index=page.number,
                        order=item.order,
                        origin=(origin.x, origin.y),
                        text=item.replacement,
                        fontname=plan.fontname,
                        size=plan.size,
                        color=plan.color,
                        turn=plan.turn,
                    )
                )
            elif origin is not None:
                insert_text(
                    page,
                    origin,
                    item.replacement,
                    fontname=plan.fontname,
                    fontsize=plan.size,
                    color=plan.color,
                    rotate=-plan.turn % 360,
                )
            result[item] = verified
            if characters:
                found = neighbours(characters, removed, item.rect)
                start, following = found or ((0.0, 0.0), None)
                streams = tuple(page.get_contents()[known:])
                drawings.append((item.order, Drawing(tuple(cover), streams, start, following)))
        if drawings:
            drawings.sort(key=lambda pair: pair[0])
            put_in_order(page, before, [drawing for _order, drawing in drawings])
        return result
    finally:
        if rotation:
            page.set_rotation(rotation)


def pdf_replacement_fits(
    rect: tuple[float, float, float, float],
    replacement: str,
    font_size: float,
) -> bool:
    """Whether PyMuPDF would really write this replacement text into this box.

    ``apply_redactions`` reports success even if the replacement text does not fit in
    the box: the redaction takes effect, the text is missing. The mandatory check
    will then inevitably fail and abort the entire export. Whoever
    sets a replacement text must ask this question beforehand. The answer
    comes from the same calculation PyMuPDF performs internally — including
    vertical centering and the shrinking loop down to 4 pt.
    """

    if not replacement:
        return False
    width = rect[2] - rect[0]
    height = rect[3] - rect[1]
    if width <= 0 or height <= 0 or font_size < PDF_MIN_REPLACEMENT_FONT_SIZE:
        return False
    try:
        text_width = pdf_text_width(replacement, PDF_REPLACEMENT_FONT, font_size)
    except (ValueError, RuntimeError):
        return False

    target = fitz.Rect(1.0, 1.0, 1.0 + width, 1.0 + height)
    estimated = math.ceil(text_width / target.width) * font_size * 1.2
    if estimated < target.height:
        target.y0 = (target.y0 + target.y1 - estimated) * 0.5

    probe = fitz.open()
    try:
        page = probe.new_page(width=width + 2.0, height=height + 2.0)
        size = font_size
        while size >= PDF_MIN_REPLACEMENT_FONT_SIZE:
            if (
                page.insert_textbox(
                    target,
                    replacement,
                    fontname=PDF_REPLACEMENT_FONT,
                    fontsize=size,
                    align=fitz.TEXT_ALIGN_CENTER,
                )
                >= 0
            ):
                return True
            size -= 0.5
    except (ValueError, RuntimeError):
        return False
    finally:
        probe.close()
    return False


def _pdf_text_variants(page: fitz.Page, clip: fitz.Rect | None = None) -> tuple[str, ...]:
    """Different readings of the same text; the last one joins lines without a space."""

    # Only the character runs are needed here. Extracting the entire scan image
    # for every clipped redaction can dominate verification on large PDFs.
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    lines = groupby(page.get_text("words", clip=clip), key=lambda word: word[5:7])
    return (
        page.get_text("text", clip=clip),
        "\n".join(" ".join(str(word[4]) for word in words) for _line, words in lines),
        _raw_pdf_characters(page.get_text("rawdict", clip=clip, flags=flags)),
    )


def _has_local_residue(text: str, item: PdfRedaction) -> bool:
    # Keep the literal check at the redaction site, even when the global
    # search is for whole words. Only the exact inserted replacement itself may
    # contain a value like "S" or "7". Its presence is checked separately.
    text, removed, inserted = (
        _normalized_text(value.translate(_READBACK_EQUIVALENTS))
        for value in (text, item.removed_text, item.replacement)
    )
    if inserted:
        text = text.replace(inserted, "\0", 1)
    return _contains_sensitive_fragment(text, removed)


def _joined_by_removal(text: str, start: int, end: int) -> bool:
    """Whether a value only seems to stand here because text in between was removed.

    PDF text continues after the gap in a new line. "Café" and "evahof" on both sides
    of a masked name are not the "Café Eva" that was masked elsewhere. Two whole words
    could be an overlooked name in a narrow column, so ``text_gaps`` looks at the source.
    """

    return "\n" in text[start:end] and enclosing_word(text, start, end) != (start, end)


class _ResidualValues:
    """Looks for masked values in extracted text, by the rules of the repetition search."""

    def __init__(self, fragments: Sequence[str], positioned: Sequence[PdfRedaction]) -> None:
        self.fragments = {_normalized_text(fragment): fragment for fragment in fragments}
        self._rules: dict[str, Repetition] = {}
        for item in positioned:
            key = compact_value(item.finding_text or item.removed_text)
            self._rules[key] = max(item.repetition, self._rules.get(key, item.repetition))
        self._codes = {
            item.replacement for item in positioned if _READBACK_CODE.fullmatch(item.replacement)
        }
        self._by_page: defaultdict[int, list[PdfRedaction]] = defaultdict(list)
        for item in positioned:
            self._by_page[item.page_index].append(item)

    def remaining(self, variants: Sequence[str]) -> set[str]:
        """Keys of ``fragments`` that are still there and should have been masked."""

        variants = self._without_codes(variants)
        return {key for key in self.fragments if self._count(variants, key)}

    def without_inserted(
        self,
        found: Iterable[str],
        variants: Sequence[str],
        page_index: int,
        hidden: Sequence[PdfRetainedText],
    ) -> set[str]:
        """Those of the ``found`` keys that this page does not owe to an inserted text.

        An invented name from an earlier document can contain a value of this one, such as
        "Klaus" in "Klaus-Jürgen Lindner". So can a placeholder, such as "[Firma]". The
        ``hidden`` regions can no longer be read in the variants.
        """

        variants = self._without_codes(variants)
        found = {key for key in found if self._count(variants, key)}
        regions = [fitz.Rect(item.rect) for item in hidden]
        inserted = Counter(
            item.replacement
            for item in self._by_page[page_index]
            if not any(region.intersects(item.rect) for region in regions)
        )
        for replacement in sorted(inserted, key=len, reverse=True):
            if any(self._count((replacement,), key) for key in found):
                letters = r"\s*".join(map(re.escape, "".join(replacement.split())))
                count = inserted[replacement]
                variants = [_blank(text, letters, count) for text in variants]
        return {key for key in found if self._count(variants, key)}

    def count(self, variants: Sequence[str], fragment: str) -> int:
        return self._count(self._without_codes(variants), fragment)

    def exceeds(self, item: PdfRetainedText, variants: Sequence[str], fragment: str) -> bool:
        """Whether the region shows the value more often than the review keeps it there."""

        found = self.count(variants, fragment)
        if found <= self.count((item.finding_text or item.text,), fragment):
            return False
        rule = self._rules.get(compact_value(fragment), Repetition.ANYWHERE)
        kept = sum(
            is_repetition(item.words, start, end, rule)
            and (
                item.not_kept[start:end].replace("\0", " ").isspace()
                # The repetition search sees the text without findings. It did not ask about
                # this place, which only looks like part of an address next to a kept one.
                or not is_repetition(item.not_kept, start, end, rule)
            )
            for start, end, _key in iter_value_occurrences(item.words, (fragment,))
        )
        return found > kept

    def leftovers(
        self,
        found: Iterable[str],
        text: str,
        words: Sequence[tuple[str, Sequence[float], int]],
        page_index: int,
        *,
        from_ocr: bool = False,
    ) -> list[PdfLeftover]:
        """The lines where the ``found`` values can be read.

        ``text`` consists of the ``words``, each with its box and the ``turn`` of its line.
        """

        # Offsets in the text only match the words without counting spaces and gaps.
        owner = [
            index for index, (word, _box, _turn) in enumerate(words) for _ in "".join(word.split())
        ]
        letters = [0]
        for char in text:
            letters.append(letters[-1] + (not char.isspace() and char != "\0"))
        inserted = [fitz.Rect(item.rect) for item in self._by_page[page_index] if item.replacement]
        taken: set[int] = set()
        result: list[PdfLeftover] = []
        for key in sorted(found, key=len, reverse=True):
            fragment = self.fragments[key]
            for start, end in self._places(text, fragment):
                indices = sorted({owner[number] for number in range(letters[start], letters[end])})
                if taken.intersection(indices) or any(
                    rect.contains(_middle(words[index][1]))
                    for rect in inserted
                    for index in indices
                ):
                    continue
                taken.update(indices)
                for position, line in enumerate(_lines([words[index] for index in indices])):
                    boxes = [fitz.Rect(box) for _text, box, _turn in line]
                    result.append(
                        PdfLeftover(
                            page_index=page_index,
                            rect=(
                                min(box.x0 for box in boxes),
                                min(box.y0 for box in boxes),
                                max(box.x1 for box in boxes),
                                max(box.y1 for box in boxes),
                            ),
                            text=" ".join(word for word, _box, _turn in line),
                            value=fragment,
                            first=position == 0,
                            turn=line[0][2],
                            from_ocr=from_ocr,
                        )
                    )
        return result

    def _places(self, text: str, fragment: str) -> Iterator[tuple[int, int]]:
        rule = self._rules.get(compact_value(fragment), Repetition.ANYWHERE)
        for start, end, _key in iter_value_occurrences(text, (fragment,)):
            if rule is Repetition.ANYWHERE or (
                is_repetition(text, start, end, rule) and not _joined_by_removal(text, start, end)
            ):
                yield start, end

    def _count(self, variants: Sequence[str], fragment: str) -> int:
        found = max(_count_sensitive_fragments(text, fragment) for text in variants)
        rule = self._rules.get(compact_value(fragment), Repetition.ANYWHERE)
        if not found or rule is Repetition.ANYWHERE:
            return found
        # Text without spaces between the lines has no reliable word boundaries.
        return max(sum(1 for _ in self._places(text, fragment)) for text in variants[:2])

    def _without_codes(self, variants: Sequence[str]) -> list[str]:
        # The "S" in an inserted <<PERSON_…>> is not left over from the source.
        def replaced(match: re.Match[str]) -> str:
            return "\0" if match.group() in self._codes else match.group()

        return [_READBACK_CODE.sub(replaced, text) for text in variants]


def _middle(box: Sequence[float]) -> fitz.Point:
    return fitz.Point((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _lines(
    words: Sequence[tuple[str, Sequence[float], int]],
) -> list[list[tuple[str, Sequence[float], int]]]:
    """Words that follow each other, split where the next one stands in another line."""

    lines: list[list[tuple[str, Sequence[float], int]]] = []
    for word in words:
        _text, box, turn = word
        if lines:
            _last, last_box, last_turn = lines[-1][-1]
            seen, last_seen = (fitz.Rect(turned(item, turn)) for item in (box, last_box))
            if turn == last_turn and same_line(seen, last_seen) and seen.x0 >= last_seen.x0:
                lines[-1].append(word)
                continue
        lines.append([word])
    return lines


def _blank(text: str, pattern: str, count: int) -> str:
    """Blanks the pattern ``count`` times: one more is left over from the source."""

    # "Jan" was inserted, not "Januar". Two texts next to each other can still be joined.
    for whole in (rf"(?<!\w){pattern}(?!\w)", pattern):
        if count:
            text, blanked = re.subn(whole, "\0", text, count=count)
            count -= blanked
    return text


def verify_redacted_pdf(
    pdf_path: Path | str,
    removed_fragments: Iterable[str],
    *,
    source: Path | str | None = None,
    positioned_redactions: Iterable[PdfRedaction] = (),
    required_redactions: Iterable[PdfRedaction] = (),
    areas: Sequence[PageArea] = (),
    retained_text: Iterable[PdfRetainedText] = (),
    ways: Mapping[int, PageWay] | None = None,
    pictures: Mapping[int, PagePicture] | None = None,
    scans: Collection[int] = (),
    text_layer: Iterable[PdfTextLayerWord] = (),
    bookmarks: Collection[str] = (),
    ocr_redactions: Iterable[PdfRedaction] = (),
    ocr_backend: OcrBackend | None = None,
    ocr_languages: tuple[str, ...] = ("deu", "eng"),
    ocr_dpi: int = 300,
) -> ExportVerification:
    """Renders a PDF and checks multiple extraction paths for residual text.

    The function is public so that integrations can use the mandatory check for
    intermediate states already generated in a private job folder.
    ``export_redacted_pdf`` calls it itself.

    With the ``source`` file, words are told apart that only follow each other because
    the text between them was masked. All other words have to be where they were, on every
    page: the clean-up alone can already move them. ``ways`` tells how the pages were
    written, and ``pictures`` what those show that became one.

    Nothing may be left that only a program can read: ``scans`` have no other invisible text
    than the ``text_layer``, and apart from the ``bookmarks`` that were written on purpose,
    no string of the file has a masked value.
    """

    pictures = pictures or {}
    ways = ways or {}
    fragments = tuple(removed_fragments)
    positioned = tuple(positioned_redactions)
    supplied_required = tuple(required_redactions)
    retained = tuple(retained_text)
    supplied_ocr = tuple(ocr_redactions)
    if (not fragments and not areas and not positioned) or not all(
        isinstance(fragment, str) and fragment.strip() for fragment in fragments
    ):
        raise ExportValidationError("PDF-Pruefung braucht nicht-leere Resttextfragmente.")
    if not all(isinstance(item, PdfRedaction) for item in positioned):
        raise ExportValidationError("PDF-Positionspruefung braucht gueltige Redaktionen.")
    if not all(isinstance(item, PdfRedaction) and item.replacement for item in supplied_required):
        raise ExportValidationError("PDF-Replacement-Pruefung braucht positionierte Redaktionen.")
    if not all(isinstance(item, PdfRedaction) for item in supplied_ocr):
        raise ExportValidationError("PDF-OCR-Pruefung braucht positionierte Redaktionen.")
    if not all(isinstance(item, PdfRetainedText) for item in retained):
        raise ExportValidationError("Beibehaltener PDF-Text braucht positionierte Regionen.")
    if retained and not positioned and not areas:
        raise ExportValidationError(
            "PDF-Klartextausnahmen brauchen lokal pruefbare Redaktionsboxen."
        )
    if retained and _normalized_fragment_counts(
        item.finding_text or item.removed_text
        for item in positioned
        if item.repetition is not Repetition.NOWHERE
    ) != (_normalized_fragment_counts(fragments)):
        raise ExportValidationError(
            "PDF-Klartextausnahmen muessen alle entfernten Texte positioniert pruefen."
        )
    required = tuple(
        dict.fromkeys((*supplied_required, *(item for item in positioned if item.replacement)))
    )
    ocr_required = tuple(
        dict.fromkeys(
            (*supplied_ocr, *(item for item in positioned if not item.verify_source_text))
        )
    )
    # Codes present on a scan: The OCR must read them in the image, and the
    # text layer must carry each exactly as often as it was set
    # The set versions
    # (``positioned``) are decisive, whose box encloses the text box.
    readback = tuple(
        dict.fromkeys(
            item for item in positioned if not item.verify_source_text and item.replacement
        )
    )
    _validate_pdf_ocr_verification(
        ocr_required,
        ocr_backend=ocr_backend,
        ocr_languages=ocr_languages,
        ocr_dpi=ocr_dpi,
    )
    values = _ResidualValues(fragments, positioned)
    retained = tuple(
        item for item in retained if values.remaining((item.finding_text or item.text,))
    )
    retained_ocr = tuple(item for item in retained if not item.verify_source_text)
    if ocr_backend is not None:
        _validate_pdf_ocr_settings(
            ocr_backend=ocr_backend,
            ocr_languages=ocr_languages,
            ocr_dpi=ocr_dpi,
        )

    layer_characters: Counter[int] = Counter()
    for word in text_layer:
        layer_characters[word.page_index] += len("".join(word.text.split()))

    rendered_pages = 0
    failed = _FailedPages()
    try:
        with (
            fitz.open(pdf_path) as document,
            nullcontext() if source is None else fitz.open(source) as original,
        ):
            if document.page_count < 1:
                raise PdfVerificationError("Exportierte PDF hat keine Seiten.")
            if document.embfile_names():
                raise PdfVerificationError(
                    "Exportierte PDF enthaelt weiterhin eingebettete Dateien."
                )
            if document.get_xml_metadata().strip() or any(
                document.metadata.get(field)
                for field in (
                    "title",
                    "author",
                    "subject",
                    "keywords",
                    "creator",
                    "producer",
                    "creationDate",
                    "modDate",
                )
            ):
                raise PdfVerificationError("Exportierte PDF enthaelt weiterhin Dokumentmetadaten.")
            hidden = "\n".join(text for text in hidden_texts(document) if text not in bookmarks)
            if document.get_ocgs() or values.remaining((hidden,)):
                raise PdfVerificationError("Exportierte PDF enthaelt weiterhin versteckten Text.")
            for page in document:
                with failed.on_page(page.number):
                    _verify_saved_pdf_page(page, areas)
                    rendered_pages += 1
                    if picture := pictures.get(page.number):
                        _verify_pdf_picture(page, picture)
                        continue
                    if has_unseen_text(page) or (
                        page.number in scans
                        and invisible_characters(page) > layer_characters[page.number]
                    ):
                        raise PdfVerificationError(
                            "Exportierte PDF enthaelt Text, der auf der Seite nicht zu sehen ist."
                        )
                    if original is not None:
                        before = original[page.number]
                        if page.number in scans:
                            remove_old_text_layer(before)
                        protected, letters = _protected_pdf_text(
                            before,
                            [item for item in positioned if item.page_index == page.number],
                            [fitz.Rect(area.rect) for area in areas if area.page == page.number],
                        )
                        _verify_protected_pdf_words(
                            page,
                            protected,
                            letters=letters,
                            tolerance=_word_tolerance(ways.get(page.number)),
                        )
            failed.raise_first()

            for item in retained:
                if item.page_index >= document.page_count:
                    raise PdfVerificationError(
                        "Beibehaltener PDF-Text verweist auf keine exportierte Seite."
                    )
                if not item.verify_source_text:
                    continue
                with failed.on_page(item.page_index):
                    page = document.load_page(item.page_index)
                    _validate_retained_pdf_region(
                        item,
                        _pdf_text_variants(page, fitz.Rect(item.rect)),
                        values,
                        picture=item.page_index in pictures,
                    )

            local_variants_by_redaction: dict[PdfRedaction, tuple[str, ...]] = {}
            for item in positioned:
                if item.page_index >= document.page_count:
                    raise PdfVerificationError(
                        "PDF-Redaktion verweist auf keine exportierte Seite."
                    )
                with failed.on_page(item.page_index):
                    page = document.load_page(item.page_index)
                    rect = fitz.Rect(item.rect)
                    local_variants = _pdf_text_variants(page, rect)
                    local_variants_by_redaction[item] = local_variants
                    if any(_has_local_residue(text, item) for text in local_variants) and (
                        item.removed_rect is None
                        or any(
                            _has_local_residue(text, item)
                            for text in _pdf_text_variants(page, fitz.Rect(item.removed_rect))
                        )
                    ):
                        raise PdfVerificationError(
                            "Entfernter Text ist in einer PDF-Redaktionsbox weiterhin extrahierbar."
                        )

            # The replacements of a page without a text layer are only in its picture.
            without_text = {index for index, item in pictures.items() if not item.has_text_layer}
            for item in required:
                if item.page_index >= document.page_count:
                    raise PdfVerificationError(
                        "PDF-Replacement verweist auf keine exportierte Seite."
                    )
                if item.page_index in without_text:
                    continue
                with failed.on_page(item.page_index):
                    local_variants = local_variants_by_redaction.get(item)
                    if local_variants is None:
                        page = document.load_page(item.page_index)
                        rect = fitz.Rect(item.rect)
                        local_variants = _pdf_text_variants(page, rect)
                    if not any(
                        _contains_sensitive_fragment(text, item.replacement)
                        for text in local_variants
                    ):
                        raise PdfVerificationError(
                            "Ein PDF-Replacement ist nicht in seiner Redaktionsbox extrahierbar."
                        )
            failed.raise_first()

            if readback:
                planned = Counter(
                    item.replacement for item in required if item.page_index not in without_text
                )
                page_texts = [page.get_text("text") for page in document]
                for code in dict.fromkeys(item.replacement for item in readback):
                    found = sum(
                        _normalized_text(text).count(_normalized_text(code)) for text in page_texts
                    )
                    if found != planned[code]:
                        raise PdfVerificationError(
                            "Ein Ersatztext steht nicht so oft in der Textebene wie gesetzt."
                        )

            readback_by_page: dict[int, list[PdfRedaction]] = defaultdict(list)
            for item in readback:
                readback_by_page[item.page_index].append(item)
            unread: list[PdfRedaction] = []
            ocr_by_page: dict[int, list[PdfRedaction]] = defaultdict(list)
            for item in ocr_required:
                if item.page_index >= document.page_count:
                    raise PdfVerificationError("OCR-Pruefung verweist auf keine exportierte Seite.")
                ocr_by_page[item.page_index].append(item)
            retained_ocr_by_page: dict[int, list[PdfRetainedText]] = defaultdict(list)
            for item in retained_ocr:
                retained_ocr_by_page[item.page_index].append(item)

            # The local OCR checks run on the real export before
            # the allowed regions below are only hidden for the global
            # residual text search.
            #: OCR per page; the overall check below takes them for each page
            #: again, which remains unchanged up to that point (Phase U: one
            #: detection per page less).
            page_ocr: dict[int, tuple[OcrWord, ...]] = {}
            for page_index in sorted(ocr_by_page.keys() | retained_ocr_by_page.keys()):
                assert ocr_backend is not None
                with failed.on_page(page_index):
                    page = document.load_page(page_index)
                    page_ocr[page_index] = _verify_ocr_on_pdf_page(
                        page,
                        ocr_by_page[page_index],
                        retained_ocr_by_page[page_index],
                        values,
                        picture=page_index in pictures,
                        backend=ocr_backend,
                        languages=ocr_languages,
                        dpi=ocr_dpi,
                    )
                    unread += _unread_pdf_codes(
                        page,
                        readback_by_page[page_index],
                        backend=ocr_backend,
                        languages=ocr_languages,
                        dpi=ocr_dpi,
                    )
            failed.raise_first()
            if unread:
                raise ReadbackError(
                    "Ein Ersatztext auf einer Scan-Seite liess sich nicht zuruecklesen.",
                    unread=[index for index, item in enumerate(positioned) if item in unread],
                )

            # For the global check, only the explicitly detected and intentionally
            # retained boxes in this private in-memory view are blacked out. After that,
            # the strict null-hit rule applies again. Overlapping findings, multi-line
            # values, and unknown duplicates cannot exploit counting exceptions.
            retained_by_page: dict[int, list[PdfRetainedText]] = defaultdict(list)
            for item in retained:
                retained_by_page[item.page_index].append(item)
            for page_index, page_regions in retained_by_page.items():
                page = document.load_page(page_index)
                if page_index not in pictures:
                    # Otherwise, MuPDF can move the text around the hidden place.
                    page = place_lines(page)
                for item in page_regions:
                    page.add_redact_annot(
                        fitz.Rect(item.rect),
                        fill=(1.0, 1.0, 1.0),
                        cross_out=False,
                    )
                applied = page.apply_redactions(
                    images=fitz.PDF_REDACT_IMAGE_PIXELS,
                    graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                    text=fitz.PDF_REDACT_TEXT_REMOVE,
                )
                if not applied:
                    raise PdfVerificationError(
                        "Beibehaltener PDF-Text konnte nicht sicher ausgeblendet werden."
                    )

            removed_by_page: dict[int, list[fitz.Rect]] = defaultdict(list)
            for item in positioned:
                removed_by_page[item.page_index].append(fitz.Rect(item.removed_rect or item.rect))
            for area in areas:
                removed_by_page[area.page].append(fitz.Rect(area.rect))
            for item in retained:
                removed_by_page[item.page_index].append(fitz.Rect(item.rect))

            affected_pages: set[int] = set()
            affected_keys: set[str] = set()
            leftovers: list[PdfLeftover] = []
            for page in document:
                found, places = _leftovers_on_pdf_page(
                    page,
                    None if original is None else original[page.number],
                    pictures.get(page.number),
                    values,
                    removed=removed_by_page[page.number],
                    hidden=retained_by_page.get(page.number, ()),
                    tolerance=_word_tolerance(ways.get(page.number)),
                )
                if found:
                    affected_keys |= found
                    affected_pages.add(page.number + 1)
                    leftovers += places

            if affected_keys:
                rendered_pages_list = ", ".join(str(number) for number in sorted(affected_pages))
                raise PdfVerificationError(
                    "Entfernter Text ist in der exportierten PDF weiterhin extrahierbar: "
                    f"{len(affected_keys)} von {len(values.fragments)} geprueften Stellen, "
                    f"auf Seite {rendered_pages_list}. Meist steht derselbe Wert noch an "
                    "einer weiteren Stelle, die im Review nicht bestaetigt wurde.",
                    leftovers=leftovers,
                )

            # If at least one OCR-based target or exception box exists, the masked view
            # is fully OCR-checked, not just on the target pages. This ensures that an
            # unknown duplicate on another scanned page is not missed.
            if ocr_backend is not None:
                assert ocr_backend is not None
                for page in document:
                    if page.number in page_ocr and page.number not in retained_by_page:
                        words = page_ocr[page.number]
                    else:
                        words, _width, _height = _ocr_pdf_page(
                            page,
                            backend=ocr_backend,
                            languages=ocr_languages,
                            dpi=ocr_dpi,
                        )
                    ocr_text = " ".join(word.text for word in words)
                    if not (found := values.remaining((ocr_text,))):
                        continue
                    pixels = page.rotation_matrix * fitz.Matrix(ocr_dpi / 72, ocr_dpi / 72)
                    places = [place * pixels for place in removed_by_page[page.number]]
                    ocr_text = ocr_text_with_gaps(words, places)
                    hidden = retained_by_page.get(page.number, ())
                    if found := values.without_inserted(found, (ocr_text,), page.number, hidden):
                        turn = (ocr_turn(words, page.rotation) - page.rotation) % 360
                        readable = [(word.text, _ocr_box(word) * ~pixels, turn) for word in words]
                        leftovers += values.leftovers(
                            found, ocr_text, readable, page.number, from_ocr=True
                        )
                        affected_keys |= found
                if affected_keys:
                    raise PdfVerificationError(
                        "Entfernter OCR-Text ist im gerenderten PDF weiterhin sichtbar.",
                        leftovers=leftovers,
                    )
    except ExportError:
        raise
    except Exception as error:
        raise PdfVerificationError(
            "Exportierte PDF konnte nicht vollstaendig nachgeprueft werden."
        ) from error

    return ExportVerification(
        rendered_pages=rendered_pages,
        text_extraction_checked=True,
        verified_targets=max(len(fragments), len(positioned)) + len(areas),
        readback_checked=len(readback),
    )


def _verify_saved_pdf_page(page: fitz.Page, areas: Sequence[PageArea]) -> None:
    if page.first_annot is not None or page.first_widget is not None:
        raise PdfVerificationError(
            "Exportierte PDF enthaelt weiterhin Annotationen oder Formularwerte."
        )
    # Rendering is a safety check, not a preview: every page must be able to be
    # successfully converted by MuPDF into real pixel data.
    pixmap = page.get_pixmap(matrix=fitz.Matrix(1, 1), alpha=False, annots=True)
    if pixmap.width < 1 or pixmap.height < 1 or not pixmap.samples:
        raise PdfVerificationError("Eine PDF-Seite konnte nicht gerendert werden.")
    for area in areas:
        if area.page != page.number:
            continue
        rect = fitz.Rect(area.rect)
        if page.get_text("text", clip=rect).strip():
            raise PdfVerificationError("Text in einer Schwärzung ist weiterhin lesbar.")
        # Inspect the interior, excluding antialiased boundary pixels.
        shown = rect * page.rotation_matrix
        x, y = int((shown.x0 + shown.x1) / 2), int((shown.y0 + shown.y1) / 2)
        if min(shown.width, shown.height) >= 3 and any(pixmap.pixel(x, y)):
            raise PdfVerificationError("Die Schwärzung fehlt in der gespeicherten PDF.")


def _verify_pdf_picture(page: fitz.Page, picture: PagePicture) -> None:
    """The page consists of exactly the picture in which the places were painted over."""

    images = page.get_images(full=True)
    if len(images) != 1 or fitz.Pixmap(page.parent, images[0][0]).digest != picture.digest:
        raise PdfVerificationError("Eine Seite zeigt nicht ihr geschuetztes Bild.")
    if not picture.has_text_layer and page.get_text().strip():
        raise PdfVerificationError("Eine Seite ohne Textebene enthaelt weiterhin Text.")


def _leftovers_on_pdf_page(
    page: fitz.Page,
    source: fitz.Page | None,
    picture: PagePicture | None,
    values: _ResidualValues,
    *,
    removed: Sequence[fitz.Rect],
    hidden: Sequence[PdfRetainedText],
    tolerance: float,
) -> tuple[set[str], list[PdfLeftover]]:
    """The masked values that can still be read, and where.

    ``removed`` is where the page lost text, including the ``hidden`` regions, which are
    kept on purpose and only left out for this search.
    """

    if picture is not None:
        # Everybody can read what the picture shows, even without a text layer.
        regions = [fitz.Rect(item.rect) for item in hidden]
        readable = [
            (word.text, word.rect, word.turn)
            for word in picture.words
            if not any(region.contains(_middle(word.rect)) for region in regions)
        ]
        text = words_with_gaps(readable, removed)
        if found := values.remaining((text,)):
            return found, values.leftovers(found, text, readable, page.number)
        if not picture.has_text_layer:
            return set(), []

    variants: Sequence[str] = _pdf_text_variants(page)
    if not (found := values.remaining(variants)):
        return set(), []
    if source is not None:
        variants = pdf_text_with_gaps(variants, page, source, removed, tolerance=tolerance)
    if not (found := values.without_inserted(found, variants, page.number, hidden)):
        return set(), []
    readable = [(word.text, word.box, word.turn) for word in page_words(page)]
    places = values.leftovers(found, variants[1], readable, page.number)
    if source is not None and places:
        # Text that a file gives to its glyphs (``ActualText``) moves on to the next glyphs when
        # MuPDF removes the first ones. To mask those as well would not get rid of it.
        there = _has_letters_at(source, [(place.rect, place.text) for place in places])
        places = [place for place, is_there in zip(places, there, strict=True) if is_there]
    return found, places


def _verify_ocr_on_pdf_page(
    page: fitz.Page,
    redactions: Sequence[PdfRedaction],
    retained: Sequence[PdfRetainedText],
    values: _ResidualValues,
    *,
    picture: bool,
    backend: OcrBackend,
    languages: tuple[str, ...],
    dpi: int,
) -> tuple[OcrWord, ...]:
    """Reads a scanned page once more; returns its words."""

    words, pixmap_width, pixmap_height = _ocr_pdf_page(
        page, backend=backend, languages=languages, dpi=dpi
    )

    def read(rect: Sequence[float]) -> str:
        return _ocr_text_in_pdf_rect(
            words,
            page=page,
            pixmap_width=pixmap_width,
            pixmap_height=pixmap_height,
            rect=fitz.Rect(rect),
        )

    for item in redactions:
        if all(
            _has_local_residue(read(rect), item)
            for rect in (item.rect, item.removed_rect or item.rect)
        ):
            raise PdfVerificationError(
                "Entfernter OCR-Text ist in seiner Redaktionsbox weiterhin sichtbar."
            )

    for item in retained:
        variants = (read(item.rect),)
        if not _contains_sensitive_fragment(variants[0], item.text):
            # Small type can disappear in whole-page OCR. Retry the
            # exact region and check both readings for extra matches.
            clip = fitz.Rect(item.rect) * page.rotation_matrix
            pixmap = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
            crop = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            variants += tuple(_read_code_sheet([crop], backend=backend, languages=languages))
        _validate_retained_pdf_region(item, variants, values, ocr=True, picture=picture)
    return words


#: What an OCR reads for the double angle brackets of a code. The core and type must
#: match exactly; the brackets are recognized tolerantly by the restore step
#: (``restore.candidates``).
_READBACK_EQUIVALENTS: Final = str.maketrans({"«": "<<", "»": ">>", "‹": "<", "›": ">"})
_READBACK_CODE: Final = re.compile(r"<<([A-Z][A-Z0-9_]*)_([0-9a-f]{4,16})>>")
#: Cyrillic lookalikes of Latin characters. Apple Vision occasionally reads them in
#: codes (OCR-Gate); a code only knows ASCII.
_READBACK_HOMOGLYPHS: Final = str.maketrans(
    {
        "а": "a",
        "с": "c",
        "е": "e",
        "о": "o",
        "р": "p",
        "х": "x",
        "б": "6",
        "З": "3",
        "А": "A",
        "В": "B",
        "С": "C",
        "Е": "E",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "Т": "T",
        "Х": "X",
    }
)


def _readback_compact(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).translate(_READBACK_EQUIVALENTS)
    return "".join(normalized.split())


def readback_matches(read: str, expected: str) -> bool:
    """Whether the OCR read the exact text used (whitespace irrelevant)."""

    wanted = _readback_compact(expected)
    return bool(wanted) and wanted in _readback_compact(read)


def _scan_readback_matches(read: str, expected: str) -> bool:
    """``readback_matches`` for codes on a scanned page.

    In the checksum, a read ``O`` is treated as ``0``: The OCR regularly confuses the
    two in the replacement script, and a hexadecimal checksum knows no ``O``. Unlike in
    the image, the text layer carries the code exactly here, and ``verify_redacted_pdf``
    checks this separately and strictly.

    Since Phase U (Apple Vision), the following are also considered read: underscores in
    the type and before the checksum, which the OCR reads as whitespace; case in the
    hexadecimal checksum; a single instead of double angle bracket; Cyrillic lookalikes.
    The type and checksum must match completely.
    """

    if readback_matches(read, expected):
        return True
    code = _READBACK_CODE.fullmatch(_readback_compact(expected))
    if code is None:
        return False
    digest = "".join(
        "[0Oo]" if char == "0" else f"[{char}{char.upper()}]" if char.isalpha() else char
        for char in code[2]
    )
    kind = "_*".join(re.escape(part) for part in code[1].split("_"))
    pattern = "<{1,2}" + kind + "_*" + digest + ">{1,2}"
    return re.search(pattern, _readback_compact(read).translate(_READBACK_HOMOGLYPHS)) is not None


def _validate_pdf_ocr_verification(
    redactions: tuple[PdfRedaction, ...],
    *,
    ocr_backend: OcrBackend | None,
    ocr_languages: tuple[str, ...],
    ocr_dpi: int,
) -> None:
    if not all(isinstance(item, PdfRedaction) for item in redactions):
        raise ExportValidationError("PDF-OCR-Pruefung braucht positionierte Redaktionen.")
    if not redactions:
        return
    _validate_pdf_ocr_settings(
        ocr_backend=ocr_backend,
        ocr_languages=ocr_languages,
        ocr_dpi=ocr_dpi,
    )


def _validate_pdf_ocr_settings(
    *,
    ocr_backend: OcrBackend | None,
    ocr_languages: tuple[str, ...],
    ocr_dpi: int,
) -> None:
    if ocr_backend is None:
        raise ExportValidationError(
            "OCR-basierte PDF-Redaktionen brauchen eine erneute OCR-Pruefung."
        )
    if (
        not isinstance(ocr_languages, tuple)
        or not ocr_languages
        or any(not isinstance(language, str) or not language.strip() for language in ocr_languages)
    ):
        raise ExportValidationError("PDF-OCR-Pruefung braucht mindestens eine Sprache.")
    if isinstance(ocr_dpi, bool) or not isinstance(ocr_dpi, int) or not 72 <= ocr_dpi <= 600:
        raise ExportValidationError("PDF-OCR-Pruefung braucht 72 bis 600 DPI.")


def _sanitize_pdf_document(document: fitz.Document) -> None:
    """Remove alternative PDF paths that may carry clear text."""

    # Redaction annotations are already removed after ``apply_redactions``. All other
    # comments, file attachments, and form values must be removed before ``scrub``,
    # because scrub invalidates the annotation proxies.
    for page_index in range(document.page_count):
        delete_annotations(document.load_page(page_index))

    # Among other things, this removes JavaScript, attachments, preview images and both kinds
    # of metadata. Invisible text stays, because the review shows it. Only a scan can have an
    # old text layer that it does not show.
    document.scrub(
        attached_files=True,
        clean_pages=True,
        embedded_files=True,
        hidden_text=False,
        javascript=True,
        metadata=True,
        redactions=True,
        remove_links=True,
        reset_fields=True,
        reset_responses=True,
        thumbnails=True,
        xml_metadata=True,
    )
    for name in tuple(document.embfile_names()):
        document.embfile_del(name)
    document.set_metadata({})
    document.del_xml_metadata()


def export_docx(
    source: Path | str,
    destination: Path | str,
    replacements: Iterable[DocxReplacement],
    *,
    reviewed: ReviewedText | None = None,
    units: Sequence[str] | None = None,
) -> ExportResult:
    """Replaces text in DOCX runs while preserving paragraph/table structure.

    ``reviewed`` tells which texts outside of the paragraphs can stay, such as the label of a
    list. Without it, only the usual words of a document do. ``units`` are the texts of the
    paragraphs in the review.
    """

    source_path, destination_path, source_hash = _prepare_export(
        source,
        destination,
        suffixes={".docx"},
    )
    requested = tuple(replacements)
    if not requested:
        raise ExportValidationError("DOCX-Export braucht mindestens ein gueltiges Replacement.")
    with _temporary_file(destination_path) as temporary:
        temporary.write_bytes(docx_preview_bytes(source_path, requested, reviewed, units))
        return _publish_export(
            source_path,
            destination_path,
            temporary,
            source_hash,
            ExportVerification(verified_targets=len({item.target_id for item in requested})),
        )


def docx_preview_bytes(
    source: Path | str,
    replacements: Iterable[DocxReplacement] = (),
    reviewed: ReviewedText | None = None,
    units: Sequence[str] | None = None,
) -> bytes:
    """The DOCX that saving writes – only in memory.

    The page-faithful view shows it as well. Without replacements, it is the cleaned copy of
    the original.
    """

    requested = tuple(replacements)
    if not all(isinstance(item, DocxReplacement) for item in requested):
        raise ExportValidationError("Ungueltiges DOCX-Replacement.")
    reviewed = reviewed or ReviewedText()
    try:
        return _docx_copy(source, requested, reviewed, units)
    except ExportValidationError:
        raise
    except Exception:
        # Styles, lists or shapes are damaged. The text and its format do not depend on them.
        return _docx_copy(source, requested, reviewed, units, with_look=False)


def _docx_copy(
    source: Path | str,
    requested: tuple[DocxReplacement, ...],
    reviewed: ReviewedText,
    units: Sequence[str] | None,
    *,
    with_look: bool = True,
) -> bytes:
    document = _open_supported_docx(Path(source), units)
    _apply_docx_replacements(document, requested)
    expected = [unit.text for unit in docx_units(document)]
    keep_only_paragraphs(document, reviewed, with_look=with_look)
    buffer = io.BytesIO()
    document.save(buffer)
    _verify_docx_copy(buffer, expected, reviewed)
    return buffer.getvalue()


def _open_supported_docx(source: Path, units: Sequence[str] | None = None) -> DocxDocument:
    """Opens the file with the text of the review, whose paragraphs are ``units``."""

    document = open_docx(source)
    if units is not None and not _has_docx_units(document, units):
        # The review may come from an earlier version of the app.
        document = open_docx(source, as_before=True)
        if not _has_docx_units(document, units):
            raise ExportValidationError("Die DOCX-Datei passt nicht zur Pruefung.")
    _validate_supported_docx_content(document)
    if docx_has_revision_markup(document):
        raise ExportValidationError(
            "DOCX-Aenderungsverfolgung wird aus Sicherheitsgruenden nicht unterstuetzt."
        )
    return document


def _has_docx_units(document: DocxDocument, units: Sequence[str]) -> bool:
    return [unit.text for unit in docx_units(document)] == list(units)


def _apply_docx_replacements(
    document: DocxDocument,
    requested: tuple[DocxReplacement, ...],
) -> dict[str, str]:
    """Ersetzt in den Runs; Rueckgabe: erwarteter Text je geaendertem Absatz."""

    paragraphs = dict(_iter_docx_paragraphs(document))
    expected_outputs: dict[str, str] = {}
    for target_id, target_replacements in _group_docx_replacements(requested).items():
        try:
            paragraph = paragraphs[target_id]
        except KeyError as error:
            raise ExportValidationError(f"DOCX-Ziel {target_id!r} wurde nicht gefunden.") from error
        original_text = _paragraph_text(paragraph)
        _validate_replacement_spans(original_text, target_replacements)
        expected_outputs[target_id] = _replace_text(original_text, target_replacements)
        for item in reversed(target_replacements):
            _replace_docx_runs(paragraph, item.start, item.end, item.replacement)
        if _paragraph_text(paragraph) != expected_outputs[target_id]:
            raise ExportError("DOCX-Replacement konnte nicht verlustfrei angewendet werden.")
    return expected_outputs


def export_xlsx(
    source: Path | str,
    destination: Path | str,
    replacements: Iterable[XlsxReplacement | XlsxSheetReplacement],
    *,
    reviewed: ReviewedText | None = None,
) -> ExportResult:
    """Replaces string spans in XLSX cells without rebuilding tables/styles.

    ``reviewed`` tells which texts outside of the cells can stay, such as in a filter. Without
    it, none of them does.
    """

    source_path, destination_path, source_hash = _prepare_export(
        source,
        destination,
        suffixes={".xlsx"},
    )
    requested = tuple(replacements)
    if not requested or not all(
        isinstance(item, XlsxReplacement | XlsxSheetReplacement) for item in requested
    ):
        raise ExportValidationError("XLSX-Export braucht mindestens ein gueltiges Replacement.")
    cell_replacements = tuple(item for item in requested if isinstance(item, XlsxReplacement))
    sheet_replacements = tuple(item for item in requested if isinstance(item, XlsxSheetReplacement))
    grouped = _group_xlsx_replacements(cell_replacements)
    grouped_sheets = _group_xlsx_sheet_replacements(sheet_replacements)
    with _temporary_file(destination_path) as temporary:
        _validate_supported_xlsx_archive(source_path)
        write = partial(
            _write_xlsx, source_path, temporary, grouped, grouped_sheets, reviewed or ReviewedText()
        )
        try:
            verified_targets = write()
        except ExportValidationError:
            raise
        except Exception:
            # Something around the cells cannot be saved, such as a filter or a table.
            verified_targets = write(only_cells=True)
        return _publish_export(
            source_path,
            destination_path,
            temporary,
            source_hash,
            ExportVerification(verified_targets=verified_targets),
        )


def _write_xlsx(
    source: Path,
    target: Path,
    replacements: Mapping[tuple[str, str], Sequence[XlsxReplacement]],
    sheet_replacements: Mapping[int, Sequence[XlsxSheetReplacement]],
    reviewed: ReviewedText,
    *,
    only_cells: bool = False,
) -> int:
    """Writes and checks a copy. Returns how many cells and sheet names it replaced."""

    workbook = open_workbook(source, only_cells=only_cells)
    expected_outputs: dict[tuple[int, str], str] = {}
    for (sheet_name, coordinate), target_replacements in replacements.items():
        if sheet_name not in workbook.sheetnames:
            raise ExportValidationError(f"XLSX-Blatt {sheet_name!r} wurde nicht gefunden.")
        worksheet = workbook[sheet_name]
        sheet_index = workbook.worksheets.index(worksheet)
        cell = worksheet[coordinate]
        if isinstance(cell, MergedCell):
            # A merged cell covers this one. openpyxl does not keep what is below it.
            expected_outputs[(sheet_index, coordinate)] = ""
            continue
        original_text = xlsx_cell_text(cell.value)
        if not original_text:
            raise ExportValidationError("XLSX-Replacement ist nur fuer nicht-leere Zellen erlaubt.")
        _validate_replacement_spans(original_text, target_replacements)
        result_text = _replace_text(original_text, target_replacements)
        cell.value = _xlsx_value(cell.value, result_text)
        cell.hyperlink = None
        cell.comment = None
        expected_outputs[(sheet_index, coordinate)] = result_text

    expected_sheet_titles: dict[int, str] = {}
    for sheet_index, target_replacements in sheet_replacements.items():
        if sheet_index >= len(workbook.worksheets):
            raise ExportValidationError("XLSX-Blattreplacement verweist auf kein Blatt.")
        worksheet = workbook.worksheets[sheet_index]
        original_title = worksheet.title
        _validate_replacement_spans(original_title, target_replacements)
        result_title = _replace_text(original_title, target_replacements)
        worksheet.title = _safe_xlsx_sheet_title(result_title, sheet_index)
        expected_sheet_titles[sheet_index] = worksheet.title

    _sanitize_xlsx_workbook(workbook)
    keep_only_cells(workbook, reviewed)
    # If openpyxl fails, it leaves its file open and still writes to it when Python closes it.
    # That must not end up in the file of the next attempt.
    content = io.BytesIO()
    workbook.save(content)
    workbook.close()
    target.write_bytes(content.getvalue())
    _verify_xlsx_targets(
        target,
        expected_outputs,
        expected_sheet_titles,
        reviewed,
    )
    return len(expected_outputs) + len(expected_sheet_titles)


def export_redacted_image(
    source: Path | str,
    destination: Path | str,
    redactions: Iterable[ImageRedaction],
    *,
    ocr_backend: OcrBackend | None = None,
    ocr_languages: tuple[str, ...] = ("deu", "eng"),
) -> ExportResult:
    """Permanently fills mapped OCR boxes with new PNG/JPG pixels.

    Redactions with ``text`` have the replacement text drawn into the area (codes,
    invented names, placeholders). The OCR then reads each of these boxes back from the
    saved file; if the exact text used is not obtained, the export aborts with
    ``ReadbackError`` – saving then falls back to text.

    Metadata and embedded thumbnails are intentionally not copied: EXIF/GPS or a JPEG
    thumbnail could otherwise carry unredacted content.
    """

    source_path, destination_path, source_hash = _prepare_export(
        source,
        destination,
        suffixes={".png", ".jpg", ".jpeg"},
    )
    if _normalized_image_suffix(source_path) != _normalized_image_suffix(destination_path):
        raise ExportValidationError("Bildexport muss das Quellformat beibehalten.")
    requested = tuple(redactions)
    if not requested or not all(isinstance(item, ImageRedaction) for item in requested):
        raise ExportValidationError("Bildexport braucht mindestens eine gueltige Redaktion.")
    texts = {index: item.text for index, item in enumerate(requested) if item.text is not None}
    if texts:
        if ocr_backend is None:
            # Without OCR, the drawn text cannot be read back for verification.
            raise ReadbackError("Ersatztext im Bild braucht eine OCR zum Zuruecklesen.")
        _validate_pdf_ocr_settings(ocr_backend=ocr_backend, ocr_languages=ocr_languages, ocr_dpi=72)

    with _temporary_file(destination_path) as temporary:
        with Image.open(source_path) as source_image:
            image = ImageOps.exif_transpose(source_image).convert("RGB")
        # Pillow would copy this note of a JPEG by itself.
        image.info.pop("comment", None)
        draw_image_redactions(image, requested)

        if _normalized_image_suffix(destination_path) == ".png":
            image.save(temporary, format="PNG", optimize=True)
            _verify_image_redactions(temporary, expected=image, redactions=requested, tolerance=0)
        else:
            # JPEG is lossy. Small DCT deviations from black must not falsely block
            # pixel verification. The hard edges next to an area can still smear too far
            # into it, but not in the best quality.
            for quality in (95, 100):
                # Without ``optimize``: it fails if a picture with much detail gets too large.
                image.save(temporary, format="JPEG", quality=quality, subsampling=0)
                try:
                    _verify_image_redactions(
                        temporary, expected=image, redactions=requested, tolerance=24
                    )
                    break
                except ExportError:
                    if quality == 100:
                        raise
        if texts:
            assert ocr_backend is not None
            unread = _unread_image_texts(
                temporary, texts, backend=ocr_backend, languages=ocr_languages
            )
            if unread:
                raise ReadbackError(
                    "Ein Ersatztext im Bild liess sich nicht zuruecklesen.", unread=unread
                )
        return _publish_export(
            source_path,
            destination_path,
            temporary,
            source_hash,
            ExportVerification(verified_targets=len(requested), readback_checked=len(texts)),
        )


def draw_image_redactions(image: Image.Image, redactions: Sequence[ImageRedaction]) -> None:
    """Fills the areas and draws the replacement texts in memory.

    The export calls this before writing, as does the control image of the view
    (:func:`~presidio_sidecar.rendering.render_result_image_png`).
    """

    _validate_image_rectangles(image.size, redactions)
    draw = ImageDraw.Draw(image)
    for item in redactions:
        if item.freehand:
            continue
        left, top, right, bottom = item.rect
        draw.rectangle((left, top, right - 1, bottom - 1), fill=item.fill)
    # Texts after all areas: No area may cut into a code.
    # Drawn as a mask, cropped to its own area – a protruding glyph pixel would
    # otherwise alter the image outside the plan. The mask is drawn upright and
    # then turned into the line (PIL rotates counter-clockwise).
    for item in redactions:
        text = item.text
        if text is None:
            continue
        left, top, right, bottom = (round(value) for value in turned(item.rect, text.turn))
        mask = Image.new("L", (right - left, bottom - top), 0)
        ImageDraw.Draw(mask).text(
            (text.x - left, text.baseline - top),
            text.value,
            font=_image_font(text.font, text.size),
            fill=255,
            anchor="ls",
        )
        image.paste(text.color, item.rect, mask.rotate(-text.turn, expand=True))
    # A user-drawn box always takes precedence, even over a neighbouring code.
    # OCR verification will block the export if this makes a code unreadable.
    for item in redactions:
        if item.freehand:
            image.paste((0, 0, 0), item.rect)


def export_plain_text(
    source: Path | str,
    destination: Path | str,
    result_text: str,
    *,
    encoding: str = "utf-8",
) -> ExportResult:
    """Safely writes TXT/Markdown/JSON/CSV content to a new file."""

    if not isinstance(result_text, str):
        raise ExportValidationError("Text-Export braucht einen String.")
    source_path, destination_path, source_hash = _prepare_export(
        source,
        destination,
        suffixes=None,
    )
    with _temporary_file(destination_path) as temporary:
        encoded = result_text.encode(encoding)
        if encoding == "utf-8" and _needs_utf8_mark(source_path):
            encoded = codecs.BOM_UTF8 + encoded
        temporary.write_bytes(encoded)
        if temporary.read_bytes() != encoded:
            raise ExportError("Text-Export konnte nicht nachgeprueft werden.")
        return _publish_export(
            source_path,
            destination_path,
            temporary,
            source_hash,
            ExportVerification(verified_targets=1),
        )


def _needs_utf8_mark(source: Path) -> bool:
    """Whether the copy has to say that it is UTF-8.

    Without the mark, Excel reads a CSV file as Windows text and breaks its umlauts. So a
    copy keeps the mark, and gets one if the original was in another encoding.
    """

    if source.suffix.lower() not in {".csv", ".txt", ".text"}:
        return False
    content = source.read_bytes()
    marks = (codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE, codecs.BOM_UTF32_BE)
    if content.startswith(marks):
        return True
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def sha256_file(path: Path | str) -> str:
    """Calculates a SHA-256 hash without saving file contents."""

    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(SHA256_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_text_replacement(
    target: str,
    start: int,
    end: int,
    replacement: str,
    expected_text: str | None,
) -> None:
    if not isinstance(target, str) or not target:
        raise ExportValidationError("Replacement braucht ein strukturelles Ziel.")
    if isinstance(start, bool) or isinstance(end, bool) or start < 0 or end <= start:
        raise ExportValidationError("Replacement braucht einen nicht-leeren positiven Span.")
    if not isinstance(replacement, str):
        raise ExportValidationError("Replacement-Wert muss Text sein.")
    if expected_text is not None and (
        not isinstance(expected_text, str) or len(expected_text) != end - start
    ):
        raise ExportValidationError(
            "expected_text muss, falls gesetzt, exakt der Spanlaenge entsprechen."
        )


def _prepare_export(
    source: Path | str,
    destination: Path | str,
    *,
    suffixes: set[str] | None,
) -> tuple[Path, Path, str]:
    source_path = Path(source)
    destination_path = Path(destination)
    if not source_path.is_file():
        raise ExportValidationError("Quelldatei wurde nicht gefunden.")
    if not destination_path.parent.is_dir():
        raise ExportValidationError("Exportordner wurde nicht gefunden.")
    try:
        source_resolved = source_path.resolve(strict=True)
        destination_resolved = destination_path.resolve(strict=False)
    except OSError as error:
        raise ExportValidationError(
            "Exportpfade konnten nicht sicher aufgeloest werden."
        ) from error
    if source_resolved == destination_resolved:
        raise ExportValidationError("Originaldatei darf niemals als Exportziel dienen.")
    if os.path.lexists(destination_path):
        raise FileExistsError(f"Exportziel existiert bereits: {destination_path}")
    if suffixes is not None and (
        source_path.suffix.lower() not in suffixes
        or destination_path.suffix.lower() not in suffixes
    ):
        allowed = ", ".join(sorted(suffixes))
        raise ExportValidationError(f"Quelle und Ziel brauchen eines dieser Formate: {allowed}.")
    return source_path, destination_path, sha256_file(source_path)


@contextmanager
def _temporary_file(destination: Path) -> Iterator[Path]:
    """A new file in the folder of ``destination``. It is deleted at the end."""

    descriptor, raw_path = tempfile.mkstemp(
        prefix=f".{destination.stem}-",
        suffix=destination.suffix,
        dir=destination.parent,
    )
    os.close(descriptor)
    temporary = Path(raw_path)
    try:
        yield temporary
    finally:
        retry_while_busy(lambda: temporary.unlink(missing_ok=True))


def _publish_export(
    source: Path,
    destination: Path,
    temporary: Path,
    source_hash: str,
    verification: ExportVerification,
) -> ExportResult:
    if sha256_file(source) != source_hash:
        raise OriginalChangedError(
            "Originaldatei hat sich waehrend des Exports veraendert; Export abgebrochen."
        )
    if not temporary.is_file() or temporary.stat().st_size < 1:
        raise ExportError("Exportergebnis ist leer.")
    # The hardlink is atomic within the same target folder and fails if a target has
    # already been created, rather than overwriting it.
    os.link(temporary, destination)
    try:
        output_hash = sha256_file(destination)
        size_bytes = destination.stat().st_size
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return ExportResult(
        path=destination,
        sha256=output_hash,
        size_bytes=size_bytes,
        source_sha256=source_hash,
        verification=verification,
    )


def _validate_pdf_redaction_sources(
    page: fitz.Page,
    redactions: Sequence[PdfRedaction],
) -> None:
    # PyMuPDF always provides text and word coordinates in the unrotated page space.
    # ``page.rect``, however, is already rotated according to ``page.rotation`` and
    # would truncate valid boxes on 90/270-degree pages.
    unrotated_page_rect = fitz.Rect(page.rect) * page.derotation_matrix
    doubtful: list[tuple[fitz.Rect, str]] = []
    for item in redactions:
        rect = fitz.Rect(item.rect) & unrotated_page_rect
        if rect.is_empty or rect.is_infinite:
            raise ExportValidationError("PDF-Redaktion liegt ausserhalb der Seite.")
        if not item.verify_source_text:
            continue
        clipped_text = page.get_text("text", clip=rect)
        clipped_words = " ".join(str(word[4]) for word in page.get_text("words", clip=rect))
        if not (
            _contains_sensitive_fragment(clipped_text, item.removed_text)
            or _contains_sensitive_fragment(clipped_words, item.removed_text)
        ):
            doubtful.append((rect, item.removed_text))
    # The words of a line can be stored in another order, as in Hebrew. And a file can give
    # glyphs another text (``ActualText``), which MuPDF spreads differently when it reads
    # only a part of the page.
    if doubtful and not all(_has_letters_at(page, doubtful)):
        raise ExportValidationError("PDF-Redaktionsrechteck enthaelt nicht den erwarteten Text.")


def _has_letters_at(
    page: fitz.Page, places: Sequence[tuple[Sequence[float], str]]
) -> Iterator[bool]:
    """For each place, whether the letters of its text stand there, in any order."""

    found = characters_in(page_characters(page), [rect for rect, _text in places])
    for characters, (_rect, text) in zip(found, places, strict=True):
        yield _letters(text) <= _letters("".join(char.text for char in characters))


def _letters(text: str) -> Counter[str]:
    return Counter(_normalized_text(text).replace(" ", ""))


def _contains_sensitive_fragment(extracted: str, fragment: str) -> bool:
    return _count_sensitive_fragments(extracted, fragment) > 0


def _count_sensitive_fragments(extracted: str, fragment: str) -> int:
    haystack = _normalized_text(extracted)
    needle = _normalized_text(fragment)
    if not needle:
        return 0
    direct_count = haystack.count(needle)
    # PDF text layers separate words differently depending on font/line breaks. A
    # second, whitespace-tolerant check prevents exactly this bypass.
    return max(direct_count, _count_matches_across_whitespace(haystack, needle))


def _normalized_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _normalized_fragment_counts(fragments: Iterable[str]) -> Counter[str]:
    return Counter(_normalized_text(fragment) for fragment in fragments)


def _validate_retained_pdf_region(
    item: PdfRetainedText,
    local_variants: Sequence[str],
    values: _ResidualValues,
    *,
    ocr: bool = False,
    picture: bool = False,
) -> None:
    label = "OCR-Text" if ocr else "PDF-Text"
    # A picture shows whatever was not painted over, even if it has no text for it.
    if not picture and not any(
        _contains_sensitive_fragment(text, item.text) for text in local_variants
    ):
        raise PdfVerificationError(
            f"Bewusst beibehaltener {label} fehlt in seiner erkannten Region."
        )

    checked = {_normalized_text(item.text): item.text, **values.fragments}
    for fragment in checked.values():
        if values.exceeds(item, local_variants, fragment):
            raise PdfVerificationError(
                "Eine beibehaltene PDF-Region umfasst mehr sensiblen Text als das Review-Finding."
            )


def _ocr_pdf_page(
    page: fitz.Page,
    *,
    backend: OcrBackend,
    languages: tuple[str, ...],
    dpi: int,
) -> tuple[tuple[OcrWord, ...], int, int]:
    scale = dpi / 72
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(scale, scale),
        colorspace=fitz.csRGB,
        alpha=False,
        annots=True,
    )
    image = Image.frombytes(
        "RGB",
        (pixmap.width, pixmap.height),
        pixmap.samples,
    )
    words = tuple(backend.recognize(image, languages=languages))
    return words, pixmap.width, pixmap.height


def _ocr_text_in_pdf_rect(
    words: Sequence[OcrWord],
    *,
    page: fitz.Page,
    pixmap_width: int,
    pixmap_height: int,
    rect: fitz.Rect,
) -> str:
    """OCR words within an unrotated PDF redaction box.

    Tesseract provides pixel coordinates of the rendered, already rotated page image.
    The redaction box, however, comes from the unrotated PDF text space. This mapping
    allows local mandatory verification without treating a consciously maintained
    identical occurrence elsewhere on the page as a redaction leak.
    """

    page_rect = fitz.Rect(page.rect)
    if page_rect.width <= 0 or page_rect.height <= 0:
        raise PdfVerificationError("OCR-Pruefung hat ungueltige Seitenabmessungen.")
    rotated = fitz.Rect(rect) * page.rotation_matrix
    scale_x = pixmap_width / page_rect.width
    scale_y = pixmap_height / page_rect.height
    pixel_rect = fitz.Rect(
        (rotated.x0 - page_rect.x0) * scale_x,
        (rotated.y0 - page_rect.y0) * scale_y,
        (rotated.x1 - page_rect.x0) * scale_x,
        (rotated.y1 - page_rect.y0) * scale_y,
    )
    selected: list[str] = []
    for word in words:
        if not (_ocr_box(word) & pixel_rect).is_empty:
            selected.append(word.text)
    return " ".join(selected)


def _ocr_box(word: OcrWord) -> fitz.Rect:
    return fitz.Rect(word.left, word.top, word.left + word.width, word.top + word.height)


#: Maximum zoom for reading back a code (600 dpi).
_READBACK_MAX_SCALE: Final = 600 / 72


def _unread_pdf_codes(
    page: fitz.Page,
    items: Sequence[PdfRedaction],
    *,
    backend: OcrBackend,
    languages: tuple[str, ...],
    dpi: int,
) -> list[PdfRedaction]:
    """Reads back the set codes of a scan page and returns those that OCR misreads.

    The page is read where everything is white except for the code boxes: With scan
    remnants beside them, the OCR reads small codes as a word with their neighbors and
    misreads them. What does not come out exactly at the usual resolution is read again
    at 600 dpi – the OCR's confusions are random, an exact hit is not.

    With the code sheet (Vision), the line height also changes: Vision misreads a code
    with the same geometry always the same, with different geometry mostly not (OCR
    gate: from 300 codes, 0–1 remain after two passes).
    """

    pending = list(items)
    page_rect = fitz.Rect(page.rect)
    base = dpi / 72
    for scale in dict.fromkeys((base, max(base, _READBACK_MAX_SCALE))):
        if not pending:
            break
        pixmap = page.get_pixmap(
            matrix=fitz.Matrix(scale, scale),
            colorspace=fitz.csRGB,
            alpha=False,
            annots=True,
        )
        rendered = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        scale_x = pixmap.width / page_rect.width
        scale_y = pixmap.height / page_rect.height
        boxes: list[tuple[int, int, int, int]] = []
        for item in pending:
            # The box is in the unrotated text space, the image in the rotated one.
            shown = fitz.Rect(item.rect) * page.rotation_matrix
            boxes.append(
                (
                    max(0, math.floor((shown.x0 - page_rect.x0) * scale_x)),
                    max(0, math.floor((shown.y0 - page_rect.y0) * scale_y)),
                    min(pixmap.width, math.ceil((shown.x1 - page_rect.x0) * scale_x)),
                    min(pixmap.height, math.ceil((shown.y1 - page_rect.y0) * scale_y)),
                )
            )
        if readback_layout_of(backend) == "sheet":
            # Vision rarely reads small text on a large page (6 pt: 12 of 72; on the
            # code sheet 142 of 144, OCR gate).
            # On the sheet, every code stands upright, whatever its direction on the
            # displayed page (PIL rotates counter-clockwise).
            crops = [
                rendered.crop(box).rotate((page.rotation + item.turn) % 360, expand=True)
                if box[0] < box[2] and box[1] < box[3]
                else None
                for item, box in zip(pending, boxes, strict=True)
            ]
            if scale != base:
                heights = _SHEET_PASSES[1:]
            elif base < _READBACK_MAX_SCALE:
                heights = _SHEET_PASSES[:1]
            else:
                # The review already runs at 600 dpi: all heights here.
                heights = _SHEET_PASSES
            for line_height in heights:
                read = _read_code_sheet(
                    crops, backend=backend, languages=languages, line_height=line_height
                )
                left = [
                    (item, crop)
                    for item, crop, text in zip(pending, crops, read, strict=True)
                    if not _scan_readback_matches(text, item.replacement)
                ]
                pending = [item for item, _crop in left]
                crops = [crop for _item, crop in left]
                if not pending:
                    break
            continue
        else:
            codes_only = Image.new("RGB", rendered.size, (255, 255, 255))
            for box in boxes:
                if box[0] < box[2] and box[1] < box[3]:
                    codes_only.paste(rendered.crop(box), box[:2])
            words = tuple(backend.recognize(codes_only, languages=languages))
            read = [
                _ocr_text_in_pdf_rect(
                    words,
                    page=page,
                    pixmap_width=pixmap.width,
                    pixmap_height=pixmap.height,
                    rect=fitz.Rect(item.rect),
                )
                for item in pending
            ]
        pending = [
            item
            for item, text in zip(pending, read, strict=True)
            if not _scan_readback_matches(text, item.replacement)
        ]
    return pending


#: Line height of a code on the code sheet. Measured in the OCR gate (Phase U, 144 codes
#: in 6–12 pt, 300 dpi, one pass): 32 and 40 px 142, 48 px 140, 64 px 117 – the larger,
#: the more often Vision fails to read the underscore.
_SHEET_LINE_HEIGHT: Final = 40
#: White margin around and spacing between the lines of the code sheet.
_SHEET_MARGIN: Final = 32
_SHEET_GAP: Final = 24
#: At most this many codes fit on one sheet; more go onto further sheets so that Vision
#: does not shrink the lines.
_SHEET_MAX_CODES: Final = 30
#: line heights of the passes: first in the resolution of the review, the
#: remaining codes afterwards at 600 dpi with different geometry (see above).
_SHEET_PASSES: Final = (_SHEET_LINE_HEIGHT, 32, 48)


def _read_code_sheet(
    crops: Sequence[Image.Image | None],
    *,
    backend: OcrBackend,
    languages: tuple[str, ...],
    line_height: int = _SHEET_LINE_HEIGHT,
) -> list[str]:
    """Reads crops as a code sheet: one per line, at 40 px line height.

    One call per sheet instead of per code; assignment happens via the line. What
    the OCR reads between two lines belongs to no code.
    """

    read = ["" for _ in crops]
    present = [index for index, crop in enumerate(crops) if crop is not None]
    for start in range(0, len(present), _SHEET_MAX_CODES):
        chunk = present[start : start + _SHEET_MAX_CODES]
        scaled: list[Image.Image] = []
        for index in chunk:
            crop = crops[index]
            assert crop is not None
            factor = line_height / max(1, crop.height)
            scaled.append(
                crop.resize(
                    (max(1, round(crop.width * factor)), line_height),
                    Image.Resampling.LANCZOS,
                )
            )
        width = max(image.width for image in scaled) + 2 * _SHEET_MARGIN
        height = 2 * _SHEET_MARGIN + len(scaled) * line_height + (len(scaled) - 1) * _SHEET_GAP
        sheet = Image.new("RGB", (width, height), (255, 255, 255))
        rows: list[tuple[int, int]] = []
        top = _SHEET_MARGIN
        for image in scaled:
            sheet.paste(image, (_SHEET_MARGIN, top))
            rows.append((top, top + line_height))
            top += line_height + _SHEET_GAP
        words = backend.recognize(sheet, languages=languages)
        texts: list[list[tuple[int, str]]] = [[] for _ in chunk]
        for word in words:
            middle = word.top + word.height / 2
            for row, (row_top, row_bottom) in enumerate(rows):
                if row_top <= middle < row_bottom:
                    texts[row].append((word.left, word.text))
                    break
        # Within a line from left to right: Vision sometimes splits a code into two
        # observations with slightly offset top edges.
        for index, words_in_row in zip(chunk, texts, strict=True):
            read[index] = " ".join(text for _left, text in sorted(words_in_row))
    return read


def _count_matches_across_whitespace(haystack: str, needle: str) -> int:
    """Counts ``needle`` across whitespace, but not across word boundaries.

    Removing all whitespace from both sides and then checking with ``in``
    sticks unrelated neighbors together: "Erika Musterfrau" reports a match in
    "erikamusterfrau97@example.org" and blocks a
    fully correctly edited export. The boundary check at both ends keeps the bypass
    detection without generating this false positive.
    """

    characters = [character for character in needle if not character.isspace()]
    if not characters:
        return 0
    if len(characters) > 512:
        # Such a long fragment does not collide by chance; the favorable
        # direct comparison is sufficient and keeps the search pattern small.
        return "".join(haystack.split()).count("".join(characters))
    pattern = r"\s*".join(re.escape(character) for character in characters)
    if characters[0].isalnum():
        pattern = r"(?<![^\W_])" + pattern
    if characters[-1].isalnum():
        pattern = pattern + r"(?![^\W_])"
    return sum(1 for _match in re.finditer(pattern, haystack))


def _raw_pdf_characters(raw: dict[str, object]) -> str:
    characters: list[str] = []
    for block in raw.get("blocks", []):  # type: ignore[union-attr]
        if not isinstance(block, dict):
            continue
        for line in block.get("lines", []):
            if not isinstance(line, dict):
                continue
            for span in line.get("spans", []):
                if not isinstance(span, dict):
                    continue
                chars = span.get("chars", [])
                if isinstance(chars, list):
                    characters.extend(
                        str(char.get("c", "")) for char in chars if isinstance(char, dict)
                    )
    return "".join(characters)


def _iter_docx_paragraphs(document: DocxDocument) -> Iterator[tuple[str, Paragraph]]:
    """All paragraphs with their ``target_id`` – the same pass as the extraction."""

    return iter_docx_paragraphs(document)


_paragraph_text = docx_paragraph_text
_paragraph_runs = docx_paragraph_runs


def _validate_supported_docx_content(document: DocxDocument) -> None:
    part_names = {str(part.partname).casefold().lstrip("/") for part in document.part.package.parts}
    unsupported_prefixes = (
        "word/embeddings/",
        "word/charts/",
        "word/diagrams/",
        "word/activex/",
    )
    if any(name.startswith(unsupported_prefixes) for name in part_names):
        raise ExportValidationError(
            "DOCX-eingebettete oder benutzerdefinierte Inhalte werden aus "
            "Sicherheitsgruenden nicht unterstuetzt."
        )
    if docx_has_notes(document):
        raise ExportValidationError(
            "DOCX-Fussnoten und -Endnoten werden aus Sicherheitsgruenden nicht unterstuetzt."
        )
    for part in document.part.package.parts:
        root = getattr(part, "element", None)
        if root is None:
            continue
        if any(
            isinstance(getattr(element, "tag", ""), str) and element.tag.rpartition("}")[2] == "sdt"
            for element in root.iter()
        ):
            raise ExportValidationError(
                "DOCX-Inhaltssteuerelemente werden aus Sicherheitsgruenden nicht unterstuetzt."
            )


def _group_docx_replacements(
    replacements: Sequence[DocxReplacement],
) -> dict[str, tuple[DocxReplacement, ...]]:
    grouped: dict[str, list[DocxReplacement]] = defaultdict(list)
    for item in replacements:
        grouped[item.target_id].append(item)
    return {
        target: tuple(sorted(items, key=lambda item: (item.start, item.end)))
        for target, items in grouped.items()
    }


def _group_xlsx_replacements(
    replacements: Sequence[XlsxReplacement],
) -> dict[tuple[str, str], tuple[XlsxReplacement, ...]]:
    grouped: dict[tuple[str, str], list[XlsxReplacement]] = defaultdict(list)
    for item in replacements:
        grouped[(item.sheet_name, item.cell)].append(item)
    return {
        target: tuple(sorted(items, key=lambda item: (item.start, item.end)))
        for target, items in grouped.items()
    }


def _group_xlsx_sheet_replacements(
    replacements: Sequence[XlsxSheetReplacement],
) -> dict[int, tuple[XlsxSheetReplacement, ...]]:
    grouped: dict[int, list[XlsxSheetReplacement]] = defaultdict(list)
    for item in replacements:
        grouped[item.sheet_index].append(item)
    return {
        sheet_index: tuple(sorted(items, key=lambda item: (item.start, item.end)))
        for sheet_index, items in grouped.items()
    }


def _validate_replacement_spans(
    original: str,
    replacements: Sequence[DocxReplacement | XlsxReplacement | XlsxSheetReplacement],
) -> None:
    previous_end = -1
    for item in replacements:
        if item.end > len(original):
            raise ExportValidationError("Replacement-Span liegt ausserhalb des Zieltexts.")
        if item.start < previous_end:
            raise ExportValidationError("Replacement-Spans duerfen sich nicht ueberlappen.")
        if item.expected_text is not None and original[item.start : item.end] != item.expected_text:
            raise ExportValidationError(
                "Replacement-Span stimmt nicht mehr mit dem erwarteten Text ueberein."
            )
        previous_end = item.end


def _replace_text(
    original: str,
    replacements: Sequence[DocxReplacement | XlsxReplacement | XlsxSheetReplacement],
) -> str:
    result = original
    for item in reversed(replacements):
        result = result[: item.start] + item.replacement + result[item.end :]
    return result


def _replace_docx_runs(paragraph: Paragraph, start: int, end: int, value: str) -> None:
    positions: list[tuple[object, int, int]] = []
    cursor = 0
    for run in _paragraph_runs(paragraph):
        run_end = cursor + len(run.text)
        if start < run_end and end > cursor:
            positions.append((run, cursor, run_end))
        cursor = run_end
    if not positions:
        raise ExportValidationError("DOCX-Replacement trifft keinen Text-Run.")

    first_run, first_start, _ = positions[0]
    last_run, last_start, _ = positions[-1]
    if not hasattr(first_run, "text") or not hasattr(last_run, "text"):
        raise ExportError("DOCX-Run konnte nicht bearbeitet werden.")
    first_offset = start - first_start
    last_offset = end - last_start
    if first_run is last_run:
        first_run.text = first_run.text[:first_offset] + value + first_run.text[last_offset:]
        return

    first_run.text = first_run.text[:first_offset] + value
    for run, _, _ in positions[1:-1]:
        run.text = ""
    last_run.text = last_run.text[last_offset:]


def _verify_docx_copy(copy: BinaryIO, expected: Sequence[str], reviewed: ReviewedText) -> None:
    try:
        document = Document(copy)
        has_text = _has_docx_units(document, expected)
        hidden = "\0".join(hidden_docx_texts(document))
    except Exception as error:
        raise ExportError("DOCX-Export konnte nicht wieder geoeffnet werden.") from error
    if not has_text:
        raise ExportError("DOCX-Export enthaelt nicht den geprueften Zieltext.")
    if reviewed.has_masked_value(hidden):
        raise ExportError("DOCX-Export enthaelt weiterhin versteckten Text.")


def _verify_xlsx_targets(
    path: Path,
    expected_outputs: dict[tuple[int, str], str],
    expected_sheet_titles: dict[int, str],
    reviewed: ReviewedText,
) -> None:
    try:
        workbook = load_workbook(path, data_only=False, keep_links=False)
        for (sheet_index, coordinate), expected in expected_outputs.items():
            if sheet_index >= len(workbook.worksheets):
                raise ExportError("XLSX-Export hat ein Zielblatt verloren.")
            cell = workbook.worksheets[sheet_index][coordinate]
            if xlsx_cell_text(cell.value) != expected:
                raise ExportError("XLSX-Export enthaelt nicht den geprueften Zelltext.")
            if cell.hyperlink is not None or cell.comment is not None:
                raise ExportError(
                    "XLSX-Export enthaelt am ersetzten Ziel weiterhin versteckte Daten."
                )
        for sheet_index, expected in expected_sheet_titles.items():
            if (
                sheet_index >= len(workbook.worksheets)
                or workbook.worksheets[sheet_index].title != expected
            ):
                raise ExportError("XLSX-Export enthaelt nicht den geprueften Blattnamen.")
        if any(worksheet.data_validations.dataValidation for worksheet in workbook.worksheets):
            raise ExportError(
                "XLSX-Export enthaelt weiterhin nicht analysierte Datenvalidierungen."
            )
        if reviewed.has_masked_value("\0".join(hidden_workbook_texts(workbook))):
            raise ExportError("XLSX-Export enthaelt weiterhin versteckten Text.")
        workbook.close()
    except ExportError:
        raise
    except Exception as error:
        raise ExportError("XLSX-Export konnte nicht wieder geoeffnet werden.") from error


def _sanitize_xlsx_workbook(workbook: object) -> None:
    """Remove unanalyzed OOXML metadata and link targets."""

    workbook.properties = DocumentProperties()
    workbook.custom_doc_props.props.clear()
    workbook._external_links = []  # noqa: SLF001 – openpyxl has no public setter.
    for worksheet in workbook.worksheets:
        worksheet.data_validations.dataValidation.clear()
        for row in worksheet.iter_rows():
            for cell in row:
                # Covered parts of merged cells carry neither link nor comment.
                if isinstance(cell, MergedCell):
                    continue
                cell.hyperlink = None
                cell.comment = None
        for header_footer in (
            worksheet.oddHeader,
            worksheet.oddFooter,
            worksheet.evenHeader,
            worksheet.evenFooter,
            worksheet.firstHeader,
            worksheet.firstFooter,
        ):
            for part in (
                header_footer.left,
                header_footer.center,
                header_footer.right,
            ):
                part.text = None
                part.font = None
                part.size = None
                part.color = None


def _validate_supported_xlsx_archive(source: Path) -> None:
    try:
        with zipfile.ZipFile(source) as archive:
            if any(
                member.filename.casefold().startswith(("xl/charts/", "xl/media/"))
                for member in archive.infolist()
            ):
                raise ExportValidationError(
                    "XLSX-Diagramme und eingebettete Bilder werden aus "
                    "Sicherheitsgruenden nicht unterstuetzt."
                )
    except ExportValidationError:
        raise
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile) as error:
        raise ExportValidationError("Die XLSX-Datei ist ungueltig oder beschaedigt.") from error


def _safe_xlsx_sheet_title(value: str, sheet_index: int) -> str:
    """Translate processing markers into a valid Excel sheet name."""

    translated = value.translate(
        str.maketrans(
            {
                "[": "(",
                "]": ")",
                ":": "-",
                "*": "-",
                "?": "-",
                "/": "-",
                "\\": "-",
            }
        )
    )
    translated = re.sub(r"\s+", " ", translated).strip(" '")[:31]
    return translated or f"Redigiert {sheet_index + 1}"


def _normalized_image_suffix(path: Path) -> str:
    suffix = path.suffix.lower()
    return ".jpg" if suffix == ".jpeg" else suffix


def _xlsx_value(old: object, text: str) -> object:
    """The value for a cell with this new text."""

    if isinstance(old, ArrayFormula) and text.startswith("="):
        return ArrayFormula(ref=old.ref, text=text)
    # openpyxl round-trips an empty string as ``None``. A completely removed PII
    # cell is still a valid and frequent export result.
    return text or None


def _validate_image_rectangles(
    size: tuple[int, int],
    redactions: Sequence[ImageRedaction],
) -> None:
    width, height = size
    for item in redactions:
        _, _, right, bottom = item.rect
        if right > width or bottom > height:
            raise ExportValidationError("Bild-Redaktion liegt ausserhalb der Pixelflaeche.")


#: JPEG smears the edges of drawn text. In an area with text, this pixel share may
#: deviate more strongly from the drawing's tolerance than the original pixels under the
#: area would.
_JPEG_TEXT_EDGE_SHARE: Final = 0.05


def _verify_image_redactions(
    path: Path,
    *,
    expected: Image.Image,
    redactions: Sequence[ImageRedaction],
    tolerance: int,
) -> None:
    """Each area shows exactly what was drawn, nothing from the original.

    What was drawn is in memory (``expected``) – the file must be pixel-perfect for
    PNG, up to font edges for JPEG. Without text, only fill colors can be there: the
    own one, and those of areas that overlap this one.
    """

    try:
        with Image.open(path) as saved:
            image = saved.convert("RGB")
            if image.size != expected.size:
                raise ExportError("Bildexport hat unerwartete Abmessungen.")
            texts = [item.text.box for item in redactions if item.text is not None]
            for item in redactions:
                crop, drawn = image.crop(item.rect), expected.crop(item.rect)
                if any(_boxes_touch(item.rect, box) for box in texts):
                    _verify_drawn_region(crop, drawn, tolerance)
                    continue
                fills = {other.fill for other in redactions if _boxes_touch(item.rect, other.rect)}
                colors = drawn.getcolors(len(fills)) or ()
                extrema = ImageChops.difference(crop, drawn).getextrema()
                if (
                    not colors
                    or not {color for _count, color in colors} <= fills
                    or any(maximum > tolerance for _minimum, maximum in extrema)
                ):
                    raise ExportError("Bild-Redaktion enthaelt weiterhin abweichende Pixel.")
    except ExportError:
        raise
    except Exception as error:
        raise ExportError("Bildexport konnte nicht nachgeprueft werden.") from error


def _boxes_touch(a: Sequence[int], b: Sequence[int]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _verify_drawn_region(saved: Image.Image, drawn: Image.Image, tolerance: int) -> None:
    difference = ImageChops.difference(saved, drawn).convert("L")
    histogram = difference.histogram()
    off = sum(histogram[tolerance + 1 :])
    allowed = 0 if tolerance == 0 else _JPEG_TEXT_EDGE_SHARE * saved.width * saved.height
    if off > allowed:
        raise ExportError("Bild-Redaktion enthaelt weiterhin abweichende Pixel.")


@lru_cache(maxsize=8)
def _font_program(fontname: str) -> bytes:
    # The Base-14 fonts of MuPDF (Nimbus): the same metrics used by the placement plan
    # to calculate width, without a separate font file.
    return bytes(fitz.Font(fontname).buffer)


def _image_font(fontname: str, size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(io.BytesIO(_font_program(fontname)), size)


#: OCR reads small text poorly; the text box is scaled up to at least this pixel font
#: size before reading.
_READBACK_MIN_SIZE: Final = 32.0
_READBACK_BORDER: Final = 16


def _upright_crop(image: Image.Image, text: ImageText) -> Image.Image:
    return image.crop(text.box).rotate(text.turn, expand=True)


def _unread_image_texts(
    path: Path,
    texts: Mapping[int, ImageText],
    *,
    backend: OcrBackend,
    languages: tuple[str, ...],
) -> list[int]:
    """Read every drawn text from the saved file; returns the keys of those that fail."""

    try:
        with Image.open(path) as saved:
            image = saved.convert("RGB")
        if readback_layout_of(backend) == "sheet":
            pending = list(texts)
            for line_height in _SHEET_PASSES:
                read = _read_code_sheet(
                    [_upright_crop(image, texts[key]) for key in pending],
                    backend=backend,
                    languages=languages,
                    line_height=line_height,
                )
                pending = [
                    key
                    for value, key in zip(read, pending, strict=True)
                    if not readback_matches(value, texts[key].value)
                ]
                if not pending:
                    break
            return pending
        unread: list[int] = []
        for key, text in texts.items():
            crop = _upright_crop(image, text)
            factor = max(1.0, _READBACK_MIN_SIZE / text.size)
            if factor > 1.0:
                crop = crop.resize(
                    (round(crop.width * factor), round(crop.height * factor)),
                    Image.Resampling.LANCZOS,
                )
            crop = ImageOps.expand(crop, border=_READBACK_BORDER, fill=(255, 255, 255))
            read = " ".join(word.text for word in backend.recognize(crop, languages=languages))
            if not readback_matches(read, text.value):
                unread.append(key)
        return unread
    except Exception as error:
        raise ReadbackError("Ersatztext im Bild konnte nicht zurueckgelesen werden.") from error
