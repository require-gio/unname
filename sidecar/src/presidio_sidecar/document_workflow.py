"""Adapter between text-based processing and format-accurate export."""

from __future__ import annotations

import math
import re
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from typing import Final

from .api_common import Utf16Offsets
from .detection import DetectionResult, DuplicateReviewCapacityError
from .detection.pipeline import compact_value, iter_value_occurrences
from .exporting import (
    DocxReplacement,
    ExportResult,
    ExportValidationError,
    ImageRedaction,
    ImageText,
    PdfRedaction,
    PdfRetainedText,
    PdfTextLayerWord,
    ReadbackError,
    XlsxReplacement,
    XlsxSheetReplacement,
    docx_preview_bytes,
    export_docx,
    export_plain_text,
    export_redacted_image,
    export_xlsx,
)
from .extraction import (
    BoundingBox,
    CoordinateSpace,
    DocumentFormat,
    ExtractedDocument,
    OcrBackend,
    SegmentKind,
    TextSegment,
)
from .hidden_text import MaskedPlace, ReviewedText
from .layout import docx_unit_texts
from .pdf_content import in_points
from .pdf_text import Character, characters_in, page_characters, page_words
from .placement import TextStyle, plain_text
from .processing import AppliedFinding, DocumentEdits, ProcessingMode
from .protected_pdf import export_protected_pdf
from .redactions import PageArea
from .text_direction import turned, turned_back
from .value_matching import Repetition, is_repetition


class DocumentWorkflowError(ExportValidationError):
    """A text span cannot be reliably mapped to the source document."""


@dataclass(frozen=True, slots=True)
class _Change:
    finding: AppliedFinding
    start: int
    end: int
    replacement: str


def export_processed_document(
    source: Path,
    destination: Path,
    *,
    document: ExtractedDocument | None,
    source_text: str,
    processing: DocumentEdits,
    pdf_retained_spans: tuple[tuple[int, int], ...] = (),
    ocr_backend: OcrBackend | None = None,
    ocr_languages: tuple[str, ...] = ("deu", "eng"),
    pdf_ocr_dpi: int = 300,
) -> ExportResult:
    """Export exactly the last applied review state.

    For Office and image formats, every applied finding span must point to
    structural units or bounding boxes. A span without any blocks the export
    with a fail-closed error.
    """

    changes = _changes(source_text, processing)
    if document is None or document.format in {
        DocumentFormat.TXT,
        DocumentFormat.MARKDOWN,
        DocumentFormat.JSON,
        DocumentFormat.CSV,
    }:
        return export_plain_text(source, destination, processing.text)
    if not changes and not processing.redactions.areas:
        raise DocumentWorkflowError(
            "Ein formatgetreuer Export ohne angewendete Ersetzung ist nicht erforderlich."
        )
    if document.format is DocumentFormat.PDF:
        redactions = _pdf_redactions(document, source_text, changes, source) if changes else ()
        kept = (*pdf_retained_spans, *_kept_in_parts(source_text, pdf_retained_spans, changes))
        masked = ((change.start, change.end) for change in changes)
        drawn = processing.redactions.spans

        @cache
        def words_by_page() -> dict[int, list[PdfTextLayerWord]]:
            words = _pdf_text_layer(
                document, source_text, changes, drawn, kind=SegmentKind.PDF_WORD
            )
            pages: dict[int, list[PdfTextLayerWord]] = defaultdict(list)
            for word in words:
                pages[word.page_index].append(word)
            return pages

        return export_protected_pdf(
            source,
            destination,
            redactions,
            areas=processing.redactions.areas,
            retained_text=_pdf_retained_text(document, _without_spans(source_text, masked), kept),
            text_layer=_pdf_text_layer(document, source_text, changes, drawn),
            page_words_of=lambda page_index: words_by_page()[page_index],
            scans=document.ocr_pages,
            shown=_reviewed_text(source_text, changes, drawn).shown,
            ocr_backend=ocr_backend,
            ocr_languages=ocr_languages,
            ocr_dpi=pdf_ocr_dpi,
        )
    if document.format is DocumentFormat.DOCX:
        return export_docx(
            source,
            destination,
            _docx_replacements(document, source_text, changes),
            reviewed=_reviewed_text(source_text, changes),
            units=docx_unit_texts(document),
        )
    if document.format is DocumentFormat.XLSX:
        return export_xlsx(
            source,
            destination,
            _xlsx_replacements(document, source_text, changes),
            reviewed=_reviewed_text(source_text, changes),
        )
    if document.format in {DocumentFormat.PNG, DocumentFormat.JPEG}:
        return _export_image(
            source,
            destination,
            _image_redactions(document, source_text, changes, processing.redactions.areas),
            keep_picture=bool(processing.redactions.areas),
            ocr_backend=ocr_backend,
            ocr_languages=ocr_languages,
        )
    raise DocumentWorkflowError("Das Dokumentformat hat keinen sicheren Exportpfad.")


def _reviewed_text(
    source_text: str, changes: Iterable[_Change], drawn: Iterable[tuple[int, int]] = ()
) -> ReviewedText:
    return ReviewedText(
        source_text,
        (
            *(
                MaskedPlace(item.start, item.end, item.replacement, item.finding.repetition)
                for item in changes
            ),
            *(MaskedPlace(start, end) for start, end in drawn),
        ),
    )


def _export_image(
    source: Path,
    destination: Path,
    redactions: Iterable[ImageRedaction],
    *,
    keep_picture: bool,
    ocr_backend: OcrBackend | None,
    ocr_languages: tuple[str, ...],
) -> ExportResult:
    """Saves the picture; an unreadable text becomes a black bar with ``keep_picture``.

    Without it, the caller saves the text instead. But only a picture can show what the
    user drew on it.
    """

    items = list(redactions)
    blackened = 0
    while True:
        try:
            result = export_redacted_image(
                source, destination, items, ocr_backend=ocr_backend, ocr_languages=ocr_languages
            )
        except ReadbackError as error:
            if not keep_picture:
                raise
            # OCR can also fail as a whole. Then nobody knows which texts are readable.
            unread = error.unread or [
                index for index, item in enumerate(items) if item.text is not None
            ]
            for index in unread:
                items[index] = replace(items[index], fill=(0, 0, 0), text=None)
            blackened += len(unread)
        else:
            verification = replace(result.verification, blackened_texts=blackened)
            return replace(result, verification=verification)


def docx_result_bytes(
    source: Path,
    *,
    document: ExtractedDocument,
    source_text: str,
    processing: DocumentEdits | None,
) -> bytes:
    """In-memory result DOCX of the apply state.

    The same path as saving: same replacements in same runs, same cleanup.
    Without an apply state, it is the cleaned copy of the original.
    """

    if document.format is not DocumentFormat.DOCX:
        raise DocumentWorkflowError("Eine Ergebnis-DOCX gibt es nur fuer Word-Dateien.")
    changes = _changes(source_text, processing) if processing is not None else ()
    return docx_preview_bytes(
        source,
        _docx_replacements(document, source_text, changes),
        _reviewed_text(source_text, changes),
        docx_unit_texts(document),
    )


def replacement_spans(
    document: ExtractedDocument,
    source_text: str,
    processing: DocumentEdits,
) -> tuple[tuple[int, int, str], ...]:
    """Source range (Python offsets) and replacement text per applied location.

    A location that covers several paragraphs or cells has a range in each of them.
    """

    return tuple(
        (part.start, part.end, part.replacement)
        for change in _changes(source_text, processing)
        for part in _change_parts(document, change)
    )


#: What is left of a finding between masked places, without spaces around it.
_KEPT_PART: Final = re.compile(r"[^\0\s](?:[^\0]*[^\0\s])?")


def pdf_retained_spans(
    source_text: str,
    detection: DetectionResult,
    processing: DocumentEdits,
) -> tuple[tuple[int, int], ...]:
    """Detected text intentionally kept in the current review state.

    The document level binds these spans to concrete PDF boxes later. A mark or a
    drawn area can cover part of a kept finding. The rest of it is still kept.
    """

    offsets = Utf16Offsets(source_text)
    applied_spans = (
        (
            _python_offset(offsets, item.original_start),
            _python_offset(offsets, item.original_end),
        )
        for item in processing.applied_findings
    )
    readable = _without_spans(source_text, (*applied_spans, *processing.redactions.spans))
    retained: set[tuple[int, int]] = set()
    for finding in (*detection.confirmed, *detection.suspicious):
        if finding.end > len(source_text):
            raise DocumentWorkflowError(
                "Beibehaltenes Review-Finding liegt ausserhalb des Quelltexts."
            )
        retained.update(
            part.span() for part in _KEPT_PART.finditer(readable, finding.start, finding.end)
        )
    return tuple(sorted(retained))


def _without_spans(text: str, spans: Iterable[tuple[int, int]]) -> str:
    """The text with NUL characters instead of the spans, so that offsets stay valid."""

    characters = list(text)
    for start, end in spans:
        characters[start:end] = "\0" * (end - start)
    return "".join(characters)


def _kept_in_parts(
    source_text: str, kept: tuple[tuple[int, int], ...], changes: tuple[_Change, ...]
) -> tuple[tuple[int, int], ...]:
    """Places of a masked value that consist of several kept findings.

    "Kronkraft" and "S" can be two questions in the review. If both are kept, the check
    must not take "Kronkraft S" for a repetition that was overlooked.
    """

    if len(kept) < 2:
        return ()
    rules: dict[str, Repetition] = {}
    for change in changes:
        key = compact_value(source_text[change.start : change.end])
        rules[key] = max(change.finding.repetition, rules.get(key, Repetition.NOWHERE))
    not_kept = _without_spans(source_text, kept)
    try:
        occurrences = tuple(
            iter_value_occurrences(
                source_text, (source_text[change.start : change.end] for change in changes)
            )
        )
    except DuplicateReviewCapacityError:
        return ()
    return tuple(
        (start, end)
        for start, end, key in occurrences
        if not_kept[start:end].replace("\0", " ").isspace()
        and is_repetition(source_text, start, end, rules[key])
        and not any(left <= start and end <= right for left, right in kept)
    )


def _changes(source_text: str, processing: DocumentEdits) -> tuple[_Change, ...]:
    changes: list[_Change] = []
    source_offsets = Utf16Offsets(source_text)
    output_offsets = Utf16Offsets(processing.text)
    for finding in processing.applied_findings:
        start = _python_offset(source_offsets, finding.original_start)
        end = _python_offset(source_offsets, finding.original_end)
        output_start = _python_offset(output_offsets, finding.output_start)
        output_end = _python_offset(output_offsets, finding.output_end)
        if end <= start or output_end < output_start:
            raise DocumentWorkflowError("Apply-Ergebnis enthaelt einen ungueltigen Span.")
        changes.append(
            _Change(
                finding=finding,
                start=start,
                end=end,
                replacement=processing.text[output_start:output_end],
            )
        )
    return tuple(changes)


def _docx_replacements(
    document: ExtractedDocument,
    source_text: str,
    changes: tuple[_Change, ...],
) -> tuple[DocxReplacement, ...]:
    replacements: list[DocxReplacement] = []
    for part in (part for change in changes for part in _change_parts(document, change)):
        segment = part.segment
        if segment.kind not in {
            SegmentKind.DOCX_PARAGRAPH,
            SegmentKind.DOCX_TABLE_CELL,
        }:
            raise DocumentWorkflowError("DOCX-Finding verweist auf keinen Absatz.")
        replacements.append(
            DocxReplacement(
                target_id=segment.source_ref,
                start=part.start - segment.start,
                end=part.end - segment.start,
                replacement=part.replacement,
                expected_text=source_text[part.start : part.end],
            )
        )
    return tuple(replacements)


def _xlsx_replacements(
    document: ExtractedDocument,
    source_text: str,
    changes: tuple[_Change, ...],
) -> tuple[XlsxReplacement | XlsxSheetReplacement, ...]:
    replacements: list[XlsxReplacement | XlsxSheetReplacement] = []
    for part in (part for change in changes for part in _change_parts(document, change)):
        segment = part.segment
        if segment.kind is SegmentKind.XLSX_SHEET_TITLE:
            prefix, separator, raw_index = segment.source_ref.partition(":")
            if prefix != "sheet" or not separator or not raw_index.isdigit():
                raise DocumentWorkflowError("XLSX-Blattreferenz ist ungueltig.")
            replacements.append(
                XlsxSheetReplacement(
                    sheet_index=int(raw_index),
                    start=part.start - segment.start,
                    end=part.end - segment.start,
                    replacement=part.replacement,
                    expected_text=source_text[part.start : part.end],
                )
            )
            continue
        if segment.kind not in {
            SegmentKind.XLSX_CELL,
            SegmentKind.XLSX_FORMULA,
        }:
            raise DocumentWorkflowError("XLSX-Finding verweist auf keine Zelle.")
        sheet_name, separator, coordinate = segment.source_ref.rpartition("!")
        if not separator or not sheet_name or not coordinate:
            raise DocumentWorkflowError("XLSX-Zellreferenz ist ungueltig.")
        replacements.append(
            XlsxReplacement(
                sheet_name=sheet_name,
                cell=coordinate,
                start=part.start - segment.start,
                end=part.end - segment.start,
                replacement=part.replacement,
                expected_text=source_text[part.start : part.end],
            )
        )
    return tuple(replacements)


def _pdf_redactions(
    document: ExtractedDocument,
    source_text: str,
    changes: tuple[_Change, ...],
    source: Path,
) -> tuple[PdfRedaction, ...]:
    chars = _PdfCharBoxes(source)
    redactions = [
        redaction
        for change in changes
        for redaction in _pdf_change_redactions(document, source_text, change, chars)
    ]
    if not redactions:
        raise DocumentWorkflowError("PDF-Export hat keine Redaktionsboxen.")
    return tuple(redactions)


def _pdf_change_redactions(
    document: ExtractedDocument,
    source_text: str,
    change: _Change,
    chars: _PdfCharBoxes,
) -> list[PdfRedaction]:
    """The redactions for a location: one per line, replacement text in the first."""

    segments = _boxed_segments(document, change.start, change.end)
    by_page: dict[int, list[TextSegment]] = defaultdict(list)
    for segment in segments:
        assert segment.bbox is not None
        if segment.bbox.coordinate_space is not CoordinateSpace.PDF_POINTS:
            raise DocumentWorkflowError("PDF-Finding hat kein PDF-Koordinatensystem.")
        by_page[segment.bbox.page_index].append(segment)

    redactions: list[PdfRedaction] = []
    replacement_written = False
    for page_index in sorted(by_page):
        for line_segments in _line_groups(by_page[page_index]):
            removed = _covered_text(
                source_text,
                change.start,
                change.end,
                line_segments,
            )
            if not removed.strip():
                # Nothing is visible there, like a word that only consists of a wide space.
                continue
            # Only pad along the line: lines often touch edge-to-edge;
            # padding across it would let the box spill into the next line.
            rect = _partial_word_rect(
                _union_rect(line_segments, padding=0.75, vertical_padding=0.0),
                line_segments,
                change.start,
                change.end,
                lambda segment, index: chars.edges(segment, source_text, index),
            )
            turn = _box(line_segments[0]).turn
            # The replacement text belongs in the first line of the value;
            # the export will find space for it (fallback next to the box).
            # Masking uses the "Schwaerzen" style only; otherwise a black bar
            # would appear beside code in the same document.
            masked = change.finding.mode is ProcessingMode.MASK
            replacement = ""
            if not replacement_written and not masked and change.replacement.strip():
                replacement = plain_text(change.replacement)
            replacement_written = replacement_written or bool(replacement)
            redactions.append(
                PdfRedaction(
                    page_index=page_index,
                    rect=rect,
                    removed_text=removed,
                    replacement=replacement,
                    verify_source_text=all(
                        segment.kind is SegmentKind.PDF_WORD for segment in line_segments
                    ),
                    fill=((0.0, 0.0, 0.0) if masked else (1.0, 1.0, 1.0)),
                    text_color=(0.0, 0.0, 0.0),
                    font_size=_pdf_font_size(turned(rect, turn), replacement),
                    finding_text=source_text[change.start : change.end],
                    text_x=_text_start(line_segments, rect),
                    order=change.start,
                    repetition=change.finding.repetition,
                    turn=turn,
                )
            )
    return redactions


# -- Placement plan for the view (layout spec) ---------------------


@dataclass(frozen=True, slots=True)
class PageGeometry:
    """What the placement search needs from a page, unrotated.

    ``words`` are all word boxes of the text layer (``pdf_text.page_words``),
    ``styles`` their text spans with baseline, size, color and font
    (empty for images), ``matrix`` rotates into the display space (``None`` for
    images).
    """

    width: float
    height: float
    rotation: int
    matrix: tuple[float, float, float, float, float, float] | None
    words: tuple[tuple[float, float, float, float], ...]
    styles: tuple[TextStyle, ...] = ()


def pdf_page_geometry(source: Path, page_index: int) -> PageGeometry:
    """Reads size, rotation, word boxes and text spans of a PDF page."""

    import fitz

    from .placement import page_styles

    with fitz.open(source) as pdf:
        if not 0 <= page_index < pdf.page_count:
            raise DocumentWorkflowError("PDF-Seite gibt es nicht.")
        page = in_points(pdf.load_page(page_index))
        crop = page.cropbox
        matrix = page.rotation_matrix
        return PageGeometry(
            width=float(crop.width),
            height=float(crop.height),
            rotation=int(page.rotation),
            matrix=(matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f),
            words=tuple(word.box for word in page_words(page)),
            styles=page_styles(page),
        )


def plan_placements(
    document: ExtractedDocument | None,
    source_text: str,
    processing: DocumentEdits,
    page_geometry: Callable[[int], PageGeometry],
    source: Path | None = None,
) -> list[dict[str, object]]:
    """Placement plan of the apply result in display space (``PlacementOut``).

    ``source`` is the source PDF; without it, a location hitting only part
    of a word gets the whole word box (unlike when saving).

    Works with :func:`~presidio_sidecar.placement.plan_replacements` – the
    function that also draws the export – without modifying the file.
    A location that cannot be mapped to word boxes is missing from the plan;
    the view then shows it only marked. Such a file is saved as text.
    """

    if document is None or document.format not in {
        DocumentFormat.PDF,
        DocumentFormat.PNG,
        DocumentFormat.JPEG,
    }:
        return []
    image = document.format is not DocumentFormat.PDF
    chars = _PdfCharBoxes(source)
    entries: list[tuple[_Change, PdfRedaction]] = []
    for change in _changes(source_text, processing):
        try:
            if image:
                redactions = _image_change_redactions(document, source_text, change)
            else:
                redactions = _pdf_change_redactions(document, source_text, change, chars)
        except ExportValidationError:
            continue
        entries.extend((change, redaction) for redaction in redactions)

    by_page: dict[int, list[tuple[_Change, PdfRedaction]]] = defaultdict(list)
    for change, redaction in entries:
        by_page[redaction.page_index].append((change, redaction))

    import fitz

    from .placement import placement_out, plan_replacements, untouched_words

    placements: list[dict[str, object]] = []
    for page_index in sorted(by_page):
        page_entries = by_page[page_index]
        geometry = page_geometry(page_index)
        redactions = [redaction for _, redaction in page_entries]
        words = [fitz.Rect(word) for word in geometry.words]
        keep = untouched_words(
            words, [fitz.Rect(item.rect) for item in redactions], [item.turn for item in redactions]
        )
        areas = [
            fitz.Rect(item.rect) for item in processing.redactions.areas if item.page == page_index
        ]
        plans = plan_replacements(
            fitz.Rect(0, 0, geometry.width, geometry.height),
            [
                words[index]
                for index in keep
                if not any(words[index].intersects(area) for area in areas)
            ]
            + areas,
            redactions,
            geometry.styles,
        )
        planned = {plan.index: plan for plan in plans}
        grouped: dict[str, list[int]] = {}
        for index, (change, _) in enumerate(page_entries):
            grouped.setdefault(change.finding.finding_id, []).append(index)
        matrix = fitz.Matrix(*geometry.matrix) if geometry.matrix is not None else None
        for indices in grouped.values():
            change = page_entries[indices[0]][0]
            placements.append(
                placement_out(
                    finding_id=change.finding.finding_id,
                    start=change.finding.original_start,
                    end=change.finding.original_end,
                    page=page_index,
                    plans=[(redactions[index], planned[index]) for index in indices],
                    matrix=matrix,
                    rotation=geometry.rotation,
                )
            )
    return placements


def pdf_result_redactions(
    document: ExtractedDocument | None,
    source_text: str,
    processing: DocumentEdits,
    source: Path,
) -> tuple[PdfRedaction, ...]:
    """The redactions that saving would set for this state.

    Control image (``/pages/{n}/result``). Like
    :func:`plan_placements`, a location that cannot be mapped to word
    boxes is missing.
    """

    if document is None or document.format is not DocumentFormat.PDF:
        raise DocumentWorkflowError("Ein Kontrollbild gibt es nur fuer PDF-Dateien.")
    chars = _PdfCharBoxes(source)
    redactions: list[PdfRedaction] = []
    for change in _changes(source_text, processing):
        try:
            redactions.extend(_pdf_change_redactions(document, source_text, change, chars))
        except ExportValidationError:
            continue
    return tuple(redactions)


def image_result_redactions(
    document: ExtractedDocument | None,
    source_text: str,
    processing: DocumentEdits,
) -> tuple[ImageRedaction, ...]:
    """The pixel redactions that saving would draw for this state.

    Control image for images; like :func:`pdf_result_redactions`, a
    location that cannot be mapped to OCR boxes is missing.
    """

    if document is None or document.format not in {DocumentFormat.PNG, DocumentFormat.JPEG}:
        raise DocumentWorkflowError("Ein Bild-Kontrollbild gibt es nur fuer PNG und JPG.")
    mappable: list[_Change] = []
    for change in _changes(source_text, processing):
        try:
            _image_change_redactions(document, source_text, change)
        except ExportValidationError:
            continue
        mappable.append(change)
    if not mappable and not processing.redactions.areas:
        return ()
    return _image_redactions(document, source_text, tuple(mappable), processing.redactions.areas)


def image_page_geometry(document: ExtractedDocument) -> PageGeometry:
    """An image is a page in pixels; obstacles are the OCR words."""

    if document.image_size is None:
        raise DocumentWorkflowError("Bildabmessungen fehlen fuer die Redaktion.")
    width, height = document.image_size
    return PageGeometry(
        width=float(width),
        height=float(height),
        rotation=0,
        matrix=None,
        words=tuple(
            (segment.bbox.x0, segment.bbox.y0, segment.bbox.x1, segment.bbox.y1)
            for segment in document.segments
            if segment.bbox is not None and segment.kind is SegmentKind.OCR_WORD
        ),
    )


def _image_change_redactions(
    document: ExtractedDocument,
    source_text: str,
    change: _Change,
) -> list[PdfRedaction]:
    """Like :func:`_pdf_change_redactions`, in pixels.

    Basis for the view (:func:`plan_placements`) and image export
    (:func:`_image_redactions`). The font size is determined by the line height.
    """

    segments = _boxed_segments(document, change.start, change.end)
    if any(
        segment.bbox is None or segment.bbox.coordinate_space is not CoordinateSpace.PIXELS
        for segment in segments
    ):
        raise DocumentWorkflowError("Bild-Finding hat kein Pixel-Koordinatensystem.")
    masked = change.finding.mode is ProcessingMode.MASK
    redactions: list[PdfRedaction] = []
    replacement_written = False
    for line_segments in _line_groups(list(segments)):
        rect = _partial_word_rect(
            _union_rect(line_segments, padding=1.0),
            line_segments,
            change.start,
            change.end,
            _proportional_edges,
        )
        replacement = ""
        if not replacement_written and not masked and change.replacement.strip():
            replacement = plain_text(change.replacement)
        replacement_written = replacement_written or bool(replacement)
        turn = _box(line_segments[0]).turn
        _x0, top, _x1, bottom = turned(rect, turn)
        redactions.append(
            PdfRedaction(
                page_index=0,
                rect=rect,
                removed_text=_covered_text(source_text, change.start, change.end, line_segments)
                or source_text[change.start : change.end],
                replacement=replacement,
                verify_source_text=False,
                fill=((0.0, 0.0, 0.0) if masked else (1.0, 1.0, 1.0)),
                text_color=(0.0, 0.0, 0.0),
                font_size=max(1.0, (bottom - top) * 0.75),
                finding_text=source_text[change.start : change.end],
                text_x=_text_start(line_segments, rect),
                turn=turn,
            )
        )
    return redactions


def _partial_word_rect(
    rect: tuple[float, float, float, float],
    segments: list[TextSegment],
    start: int,
    end: int,
    edges: Callable[[TextSegment, int], tuple[float, float] | None],
) -> tuple[float, float, float, float]:
    """Trims the box to the affected part of the first and last word.

    Strings without spaces are a single word (MRZ of an ID card:
    ``MUELLER<<ANDREA<<<…``). Without trimming, every character in it would
    get the whole word box – the areas would overlap exactly, and the rest
    of the word would disappear. ``edges`` returns the left and right edge
    of the n-th character of a word as seen from its line, ``None`` if the
    position is unreliable.
    """

    ordered = sorted(segments, key=lambda segment: _box(segment).seen_from_line()[0])
    first, last = ordered[0], ordered[-1]
    turn = _box(first).turn
    x0, y0, x1, y1 = turned(rect, turn)
    if start > first.start and (edge := edges(first, start - first.start)) is not None:
        x0 = max(x0, edge[0])
    if end < last.end and (edge := edges(last, end - 1 - last.start)) is not None:
        x1 = min(x1, edge[1])
    if x1 <= x0:
        return rect
    return turned_back((x0, y0, x1, y1), turn)


def _proportional_edges(segment: TextSegment, index: int) -> tuple[float, float] | None:
    # OCR knows no character positions; the proportion of characters is the best
    # estimate.
    x0, _y0, x1, _y1 = _box(segment).seen_from_line()
    width = (x1 - x0) / (segment.end - segment.start)
    return (x0 + width * index, x0 + width * (index + 1))


#: This proportion (of character width) keeps the box within a character at a
#: cut edge: The neighboring glyph must not touch it, otherwise MuPDF removes it.
_PDF_CHAR_INSET: Final = 0.1


class _PdfCharBoxes:
    """Character edges of a PDF word for :func:`_partial_word_rect`.

    Text level: the character boxes of the source PDF, read per page only on
    demand – only needed if a character splits a word, otherwise the PDF is
    never opened. OCR words of a scanned page: proportional as with images.
    """

    def __init__(self, source: Path | None) -> None:
        self._source = source
        self._pages: dict[int, list[Character]] = {}

    def edges(
        self, segment: TextSegment, source_text: str, index: int
    ) -> tuple[float, float] | None:
        if segment.kind is SegmentKind.OCR_WORD and segment.bbox is not None:
            # Scanned page: The text is in pixels, just like in an image.
            return _proportional_edges(segment, index)
        boxes = self._word(segment, source_text[segment.start : segment.end])
        if boxes is None:
            return None
        x0, x1 = boxes[index]
        inset = (x1 - x0) * _PDF_CHAR_INSET
        return (x0 + inset, x1 - inset)

    def _word(self, segment: TextSegment, text: str) -> list[tuple[float, float]] | None:
        bbox = segment.bbox
        if self._source is None or bbox is None or segment.kind is not SegmentKind.PDF_WORD:
            return None
        tolerance = 0.5
        place = (
            *(bbox.x0 - tolerance, bbox.y0 - tolerance),
            *(bbox.x1 + tolerance, bbox.y1 + tolerance),
        )
        (hits,) = characters_in(self._page(bbox.page_index), [place])
        # The index is correct only if the characters exactly form the word.
        if "".join(char.text for char in hits) != text:
            return None
        return [turned(char.box, bbox.turn)[::2] for char in hits]

    def _page(self, page_index: int) -> list[Character]:
        if page_index not in self._pages:
            import fitz

            assert self._source is not None
            with fitz.open(self._source) as pdf:
                self._pages[page_index] = page_characters(pdf.load_page(page_index))
        return self._pages[page_index]


def _pdf_retained_text(
    document: ExtractedDocument,
    source_text: str,
    spans: tuple[tuple[int, int], ...],
) -> tuple[PdfRetainedText, ...]:
    """The PDF regions of kept text; ``source_text`` has NUL characters for masked text."""

    retained: list[PdfRetainedText] = []
    not_kept = _without_spans(source_text, spans)
    for start, end in spans:
        if start < 0 or end <= start or end > len(source_text):
            raise DocumentWorkflowError("Beibehaltener PDF-Span ist ungueltig.")
        segments = _boxed_segments(document, start, end)
        by_page: dict[int, list[TextSegment]] = defaultdict(list)
        for segment in segments:
            assert segment.bbox is not None
            if segment.bbox.coordinate_space is not CoordinateSpace.PDF_POINTS:
                raise DocumentWorkflowError(
                    "Beibehaltener PDF-Text hat kein PDF-Koordinatensystem."
                )
            by_page[segment.bbox.page_index].append(segment)
        for page_index in sorted(by_page):
            for line_segments in _line_groups(by_page[page_index]):
                text = _covered_text(source_text, start, end, line_segments)
                if not text.strip():
                    continue
                retained.append(
                    PdfRetainedText(
                        page_index=page_index,
                        rect=_union_rect(line_segments, padding=0.75),
                        text=text,
                        finding_text=source_text[start:end],
                        verify_source_text=all(
                            segment.kind is SegmentKind.PDF_WORD for segment in line_segments
                        ),
                        words=_covered_text(source_text, 0, len(source_text), line_segments),
                        not_kept=_covered_text(not_kept, 0, len(source_text), line_segments),
                    )
                )
    return tuple(dict.fromkeys(retained))


def _image_redactions(
    document: ExtractedDocument,
    source_text: str,
    changes: tuple[_Change, ...],
    areas: tuple[PageArea, ...] = (),
) -> tuple[ImageRedaction, ...]:
    """Pixel redactions according to the placement plan – the same as in the view.

    Area and replacement text are calculated by
    :func:`~presidio_sidecar.placement.plan_replacements` with the same
    inputs as :func:`plan_placements`; what the view overlays on the image,
    the export draws into the pixels.
    """

    import fitz

    from .placement import plan_replacements, untouched_words

    if document.image_size is None:
        raise DocumentWorkflowError("Bildabmessungen fehlen fuer die Redaktion.")
    image_width, image_height = document.image_size
    redactions = [
        redaction
        for change in changes
        for redaction in _image_change_redactions(document, source_text, change)
    ]
    if not redactions and not areas:
        raise DocumentWorkflowError("Bildexport hat keine Redaktionsboxen.")
    geometry = image_page_geometry(document)
    words = [fitz.Rect(word) for word in geometry.words]
    keep = untouched_words(
        words, [fitz.Rect(item.rect) for item in redactions], [item.turn for item in redactions]
    )
    boxes = [fitz.Rect(item.rect) for item in areas]
    plans = plan_replacements(
        fitz.Rect(0, 0, geometry.width, geometry.height),
        [words[index] for index in keep if not any(words[index].intersects(box) for box in boxes)]
        + boxes,
        redactions,
    )

    def pixels(rect: fitz.Rect) -> tuple[int, int, int, int]:
        return (
            max(0, math.floor(rect.x0)),
            max(0, math.floor(rect.y0)),
            min(image_width, math.ceil(rect.x1)),
            min(image_height, math.ceil(rect.y1)),
        )

    result: list[ImageRedaction] = []
    for plan in plans:
        item = redactions[plan.index]
        black = plan.blackened or all(value <= 0.0 for value in item.fill)
        text: ImageText | None = None
        if plan.text_rect is not None and not black:
            text = ImageText(
                value=item.replacement,
                box=pixels(plan.text_rect),
                x=turned(plan.text_rect, plan.turn)[0],
                baseline=plan.baseline,
                size=plan.size,
                color=tuple(round(value * 255) for value in plan.color),  # type: ignore[arg-type]
                font=plan.fontname,
                turn=plan.turn,
            )
        result.append(
            ImageRedaction(
                rect=pixels(plan.cover),
                fill=(0, 0, 0) if black else (255, 255, 255),
                text=text,
            )
        )
    result.extend(ImageRedaction(rect=pixels(box), freehand=True) for box in boxes)
    return tuple(result)


def _pdf_text_layer(
    document: ExtractedDocument,
    source_text: str,
    changes: tuple[_Change, ...],
    redacted_spans: tuple[tuple[int, int], ...] = (),
    *,
    kind: SegmentKind = SegmentKind.OCR_WORD,
) -> tuple[PdfTextLayerWord, ...]:
    """The OCR words that remain after masking.

    A word that is touched even partially by a replacement is missing: Its
    pixels are removed, and the code appears as visible text in its place.
    Pages with a text layer have no OCR words and remain untouched. Their own words
    (``PDF_WORD``) are only needed if such a page has to be saved as a picture.
    """

    spans = sorted([*redacted_spans, *((change.start, change.end) for change in changes)])
    starts = [start for start, _ in spans]
    reach: list[int] = []
    for _, end in spans:
        reach.append(max(end, reach[-1]) if reach else end)
    words: list[PdfTextLayerWord] = []
    for segment in document.segments:
        if segment.kind is not kind or segment.bbox is None:
            continue
        if segment.bbox.coordinate_space is not CoordinateSpace.PDF_POINTS:
            continue
        before = bisect_left(starts, segment.end)
        if before and reach[before - 1] > segment.start:
            continue
        text = source_text[segment.start : segment.end]
        if not text.strip():
            continue
        box = segment.bbox
        if box.x1 <= box.x0 or box.y1 <= box.y0:
            continue
        words.append(
            PdfTextLayerWord(
                box.page_index,
                (box.x0, box.y0, box.x1, box.y1),
                text,
                order=segment.start,
                turn=box.turn,
                from_ocr=kind is SegmentKind.OCR_WORD,
            )
        )
    return tuple(words)


@dataclass(frozen=True, slots=True)
class _ChangePart:
    """The part of a change that lies in one paragraph or cell."""

    segment: TextSegment
    start: int
    end: int
    replacement: str


def _change_parts(document: ExtractedDocument, change: _Change) -> Iterator[_ChangePart]:
    """The change, one part for each paragraph or cell that it covers.

    An address in a letter often has a paragraph for each line. Only the first one gets the
    replacement, as with the lines of a finding in a PDF. The others lose their text.
    """

    segments = document.segments_for_span(change.start, change.end)
    if not segments:
        raise DocumentWorkflowError("Finding liegt in keinem Absatz und keiner Zelle.")
    for index, segment in enumerate(segments):
        yield _ChangePart(
            segment=segment,
            start=max(change.start, segment.start),
            end=min(change.end, segment.end),
            replacement="" if index else change.replacement,
        )


def _boxed_segments(
    document: ExtractedDocument,
    start: int,
    end: int,
) -> tuple[TextSegment, ...]:
    segments = tuple(
        segment for segment in document.segments_for_span(start, end) if segment.bbox is not None
    )
    if not segments:
        raise DocumentWorkflowError("Finding hat keine redigierbare Bounding Box.")
    return segments


def _covered_text(
    source_text: str,
    span_start: int,
    span_end: int,
    segments: list[TextSegment],
) -> str:
    parts: list[str] = []
    # On a single line an OCR word can sit a fraction higher than the word
    # before it. Geometry groups the line, source offsets give its reading order.
    for segment in sorted(segments, key=lambda item: item.start):
        start = max(span_start, segment.start)
        end = min(span_end, segment.end)
        if end > start:
            parts.append(source_text[start:end])
    return " ".join(parts)


def _union_rect(
    segments: list[TextSegment] | tuple[TextSegment, ...],
    *,
    padding: float,
    vertical_padding: float | None = None,
) -> tuple[float, float, float, float]:
    """The box around the words of one line; ``vertical_padding`` is across that line."""

    if not segments:
        raise DocumentWorkflowError("Bounding-Box-Liste ist leer.")
    vertical = padding if vertical_padding is None else vertical_padding
    left, top, right, bottom = zip(
        *(_box(segment).seen_from_line() for segment in segments), strict=True
    )
    x0, y0, x1, y1 = turned_back(
        (min(left) - padding, min(top) - vertical, max(right) + padding, max(bottom) + vertical),
        _box(segments[0]).turn,
    )
    return (max(0.0, x0), max(0.0, y0), x1, y1)


def _box(segment: TextSegment) -> BoundingBox:
    assert segment.bbox is not None
    return segment.bbox


def _line_groups(segments: list[TextSegment]) -> tuple[list[TextSegment], ...]:
    """Groups structurally and geometrically without column gaps."""

    ordered = sorted(
        ((_box(segment).seen_from_line(), segment) for segment in segments),
        key=lambda item: (item[0][1], item[0][0]),
    )
    groups: list[list[TextSegment]] = []
    for (x0, y0, _x1, y1), segment in ordered:
        if not groups:
            groups.append([segment])
            continue
        previous_boxes = [_box(item).seen_from_line() for item in groups[-1]]
        previous_line_ref = _line_ref(groups[-1][0])
        current_line_ref = _line_ref(segment)
        top = min(box[1] for box in previous_boxes)
        bottom = max(box[3] for box in previous_boxes)
        overlap = min(bottom, y1) - max(top, y0)
        minimum_height = min(bottom - top, y1 - y0)
        right = max(box[2] for box in previous_boxes)
        horizontal_gap = max(0.0, x0 - right)
        maximum_gap = max(24.0, minimum_height * 3.0)
        same_structural_line = (
            previous_line_ref == current_line_ref
            if previous_line_ref is not None and current_line_ref is not None
            else True
        )
        if (
            same_structural_line
            and overlap > 0
            and overlap >= minimum_height * 0.45
            and horizontal_gap <= maximum_gap
        ):
            groups[-1].append(segment)
        else:
            groups.append([segment])
    return tuple(groups)


def _line_ref(segment: TextSegment) -> str | None:
    prefix, separator, _word = segment.source_ref.rpartition("/word:")
    if separator and "/line:" in prefix:
        return prefix
    return None


def _pdf_font_size(
    rect: tuple[float, float, float, float],
    replacement: str,
) -> float:
    # Upper limit for the replacement text; how small it actually becomes is
    # determined by the export at the free space of the line.
    if not replacement:
        return 5.0
    return min(8.0, (rect[3] - rect[1]) * 0.75)


def _text_start(segments: Sequence[TextSegment], rect: tuple[float, float, float, float]) -> float:
    # Left margin of the first word, excluding the box's padding.
    start = min(_box(segment).seen_from_line()[0] for segment in segments)
    x0, _y0, x1, _y1 = turned(rect, _box(segments[0]).turn)
    return min(max(start, x0), x1)


def _python_offset(offsets: Utf16Offsets, offset: int) -> int:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise DocumentWorkflowError("Apply-Offset ist ungueltig.")
    return offsets.python(offset, _ApplyOffsetError)


class _ApplyOffsetError(DocumentWorkflowError):
    def __init__(self, message: str) -> None:
        super().__init__(f"Apply-{message}")
