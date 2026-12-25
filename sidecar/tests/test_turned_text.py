"""Text that does not run from left to right on the unrotated page.

Margin notes and vertical column headings run up or down, and many landscape pages and
scans are stored sideways. Masking them has to work like masking any other text: nothing
of the value stays in the file, the words around it stay, and a replacement stands in the
line. Most tests therefore turn an upright page and expect the same result.
"""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path
from typing import Any

import fitz
import pytest
from PIL import Image, ImageChops, ImageStat

from presidio_sidecar import exporting
from presidio_sidecar.document_workflow import (
    export_processed_document,
    image_page_geometry,
    pdf_page_geometry,
    plan_placements,
)
from presidio_sidecar.drafts import decode_document, encode_document
from presidio_sidecar.exporting import (
    _SHEET_GAP,
    _SHEET_LINE_HEIGHT,
    _SHEET_MARGIN,
    PdfRedaction,
)
from presidio_sidecar.extraction import DocumentExtractor, ExtractedDocument, OcrBackend, OcrWord
from presidio_sidecar.extraction.ocr import OcrEngine
from presidio_sidecar.extraction.reading_order import ocr_turn
from presidio_sidecar.pdf_text import page_words
from presidio_sidecar.placement import TextStyle, plan_replacements, untouched_words
from presidio_sidecar.processing import (
    AppliedFinding,
    DocumentEdits,
    FindingKind,
    ProcessingMode,
    Reversibility,
)
from presidio_sidecar.text_direction import turned_back
from test_layout_map import layout_corpus

#: Text at a position of the displayed page.
Piece = tuple[float, float, str]
#: A word, its box and the number of its line.
PlacedWord = tuple[str, fitz.Rect, tuple[int, int]]

SIDEWAYS = (90, 180, 270)
INVOICE: tuple[Piece, ...] = (
    (40, 60, "Rechnung Nr. 17"),
    (40, 72, "Frau Anna Huber zahlt an"),
    (40, 84, "Firma Kronkraft in Wien"),
    (40, 96, "IBAN AT61 1904 3002 3457 3201"),
    (240, 96, "bei Tor 8"),
)
VALUES = ("Anna Huber", "Kronkraft", "AT61 1904 3002 3457 3201", "8")
REPLACEMENTS = {
    ProcessingMode.TOKEN_DETERMINISTIC: "<<PERSON_{:08x}>>",
    ProcessingMode.PLACEHOLDER: "[Name {}]",
    ProcessingMode.MASK: "",
    ProcessingMode.REMOVE: "",
}
CODES = ProcessingMode.TOKEN_DETERMINISTIC
#: The invisible text of a scan is in Helvetica, and has to be stretched to these letters.
SCAN_FONT: dict[str, Any] = {"fontname": "cour", "fontsize": 8}
WHITE = (255, 255, 255)


def _save(
    path: Path,
    *pieces: Piece,
    rotation: int = 0,
    displayed: bool = True,
    upright: tuple[Piece, ...] = (),
    fontname: str = "helv",
    fontsize: float = 11,
) -> Path:
    """A page of 420 × 300 pt that shows ``pieces`` upright once it is rotated.

    Unless it is ``displayed`` like that, the pieces stay sideways, beside ``upright`` text.
    """

    size = (300, 420) if rotation in (90, 270) else (420, 300)
    with fitz.open() as document:
        page = document.new_page(width=size[0], height=size[1])
        page.set_rotation(rotation)
        for x, y, text in pieces:
            point = fitz.Point(x, y) * page.derotation_matrix
            page.insert_text(point, text, fontname=fontname, fontsize=fontsize, rotate=rotation)
        if not displayed:
            page.set_rotation(0)
        for x, y, text in upright:
            page.insert_text((x, y), text, fontsize=11)
        document.save(path)
    return path


def _slanted(path: Path, text: str, angle: float) -> Path:
    with fitz.open() as document:
        page, middle = document.new_page(width=400, height=400), fitz.Point(200, 200)
        page.insert_text(middle, text, morph=(middle, fitz.Matrix(angle)))
        document.save(path)
    return path


def _extract(path: Path, ocr: OcrBackend | None = None) -> ExtractedDocument:
    return DocumentExtractor(ocr_backend=ocr).extract_path(path, ocr="always" if ocr else "never")


def _edits(text: str, values: tuple[str, ...], mode: ProcessingMode) -> DocumentEdits:
    output, cursor, applied = "", 0, []
    for number, start in enumerate(sorted(text.index(value) for value in values)):
        value = next(value for value in values if text.startswith(value, start))
        output += text[cursor:start]
        begin = len(output)
        output += REPLACEMENTS[mode].format(number)
        cursor = start + len(value)
        applied.append(
            AppliedFinding(
                finding_id=f"f-{number}",
                kind=FindingKind.CONFIRMED,
                entity_type="PERSON",
                source="test",
                score=1.0,
                mode=mode,
                reversibility=Reversibility.VAULT,
                original_start=start,
                original_end=cursor,
                output_start=begin,
                output_end=len(output),
            )
        )
    return DocumentEdits(output + text[cursor:], tuple(applied))


def _mask(
    path: Path,
    values: tuple[str, ...],
    mode: ProcessingMode = ProcessingMode.MASK,
    *,
    ocr: Any = None,
    document: ExtractedDocument | None = None,
) -> tuple[list[dict[str, Any]], Path]:
    """What the view shows for these values, and the file that is saved."""

    document = document or _extract(path, ocr)
    edits = _edits(document.text, values, mode)

    def geometry(page: int) -> Any:
        pdf = path.suffix == ".pdf"
        return pdf_page_geometry(path, page) if pdf else image_page_geometry(document)

    placements = plan_placements(document, document.text, edits, geometry, path)
    if ocr is not None:
        ocr.codes = layout_corpus.code_areas(placements)
    target = path.with_name(f"{path.stem}-{mode}{path.suffix}")
    export_processed_document(
        path,
        target,
        document=document,
        source_text=document.text,
        processing=edits,
        ocr_backend=ocr,
        pdf_ocr_dpi=200,
    )
    return placements, target


def _file_text(path: Path) -> str:
    with fitz.open(path) as document:
        return " ".join(document[0].get_text().split())


def _is_picture(path: Path) -> bool:
    with fitz.open(path) as document:
        return len(document[0].get_images()) == 1


def _words(path: Path, turned: int = 0) -> list[tuple[str, Any]]:
    """The words of a page and their boxes, once its text is no longer ``turned``."""

    with fitz.open(path) as document:
        words = page_words(document[0])
    assert {word.turn for word in words} == {turned}
    back = ~_turning(turned)
    return [(word.text, tuple(fitz.Rect(word.box) * back)) for word in words]


def _turning(turned: int, width: float = 420, height: float = 300) -> fitz.Matrix:
    """From a place on an upright page to the same place on the ``turned`` page."""

    with fitz.open() as document:
        page = document.new_page(width=width, height=height)
        page.set_rotation(turned)
        return page.rotation_matrix


def _about(value: Any, tolerance: float = 0.02) -> Any:
    """The same value without the last digits, in which turning a page can differ."""

    if isinstance(value, float):
        return pytest.approx(value, abs=tolerance)
    if isinstance(value, dict):
        return {key: _about(item, tolerance) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(_about(item, tolerance) for item in value)
    return value


# -- What stays in the file ------------------------------------------------------------


@pytest.mark.parametrize("mode", REPLACEMENTS)
@pytest.mark.parametrize("angle", [0, 5, 20, 45, 60, 75, 90, 135, 180, 225, 270, 300, 350])
def test_only_the_replacement_of_a_masked_value_stays(
    tmp_path: Path, angle: int, mode: ProcessingMode
) -> None:
    path = _slanted(tmp_path / "source.pdf", "Firma Kronkraft baut", angle)
    _, saved = _mask(path, ("Kronkraft",), mode)
    replacement = REPLACEMENTS[mode].format(0)
    assert replacement in _file_text(saved)
    assert sorted(_file_text(saved).replace(replacement, "").split()) == ["Firma", "baut"]


@pytest.mark.parametrize("mode", REPLACEMENTS)
@pytest.mark.parametrize("rotation", SIDEWAYS)
def test_words_beside_and_between_tight_lines_stay(
    tmp_path: Path, rotation: int, mode: ProcessingMode
) -> None:
    path = _save(tmp_path / "source.pdf", *_tight_lines(10), rotation=rotation)
    _, saved = _mask(path, ("Anna Huber",), mode)
    kept = _file_text(saved).replace(REPLACEMENTS[mode].format(0), "").split()
    assert kept == ["rief", "Klaus", "Maier", "an", "Frau", "zahlt", "am", "See"]


@pytest.mark.parametrize("rotation", [0, *SIDEWAYS])
def test_words_of_lines_that_reach_into_each_other_stay(tmp_path: Path, rotation: int) -> None:
    # Such letters cannot be removed on their own, so the page becomes a picture.
    path = _save(tmp_path / "source.pdf", *_tight_lines(9), rotation=rotation)
    _, saved = _mask(path, ("Anna Huber",))
    kept = _file_text(saved).split()
    assert kept == ["rief", "Klaus", "Maier", "an", "Frau", "zahlt", "am", "See"]
    assert _is_picture(saved)


@pytest.mark.parametrize("rotation", SIDEWAYS)
def test_words_of_one_line_can_differ_in_their_baseline(tmp_path: Path, rotation: int) -> None:
    upright = _save(tmp_path / "upright.pdf", (40, 60, "Preis 17"), (84, 57, "Euro"))
    path = _save(tmp_path / "turned.pdf", (40, 60, "Preis 17"), (84, 57, "Euro"), rotation=rotation)
    with fitz.open(path) as document:
        assert len({word.line for word in page_words(document[0])}) == 1
    assert _words(path, -rotation % 360) == _about(_words(upright))


def _tight_lines(pitch: float) -> tuple[Piece, ...]:
    lines = ("rief Klaus Maier an", "Frau Anna Huber zahlt", "am See")
    return tuple((40, 60 + number * pitch, line) for number, line in enumerate(lines))


@pytest.mark.parametrize("turn", [0, *SIDEWAYS])
def test_only_words_of_its_line_belong_to_a_place(turn: int) -> None:
    # The boxes of tight lines overlap by a point.
    upright = ((40, 50, 90, 61), (40, 60, 90, 71), (95, 60, 120, 71), (40, 70, 90, 81))
    words = [fitz.Rect(turned_back(box, turn)) for box in upright]
    assert untouched_words(words, [words[1]], [turn]) == (0, 2, 3)


def test_replacements_of_crossing_lines_do_not_cover_each_other() -> None:
    places = (((100, 100, 110, 112), 0), ((120, 75, 132, 85), 90))
    redactions = [
        PdfRedaction(0, box, "x", replacement="[Name 1]", font_size=8, turn=turn)
        for box, turn in places
    ]
    first, second = plan_replacements(fitz.Rect(0, 0, 420, 300), (), redactions)
    assert first.text_rect is not None and second.text_rect is not None
    assert not first.text_rect.intersects(second.text_rect)


def test_replacement_looks_like_its_own_line_where_two_lines_cross() -> None:
    upright, sideways = (
        TextStyle(box, 110, size, (0, 0, 0), "sans", False, turn)
        for box, size, turn in (((20, 100, 200, 112), 6, 0), ((100, 20, 112, 200), 9, 90))
    )
    place = PdfRedaction(0, (100, 100, 112, 120), "x", replacement="[1]", turn=90)
    (plan,) = plan_replacements(fitz.Rect(0, 0, 420, 300), (), [place], [upright, sideways])
    assert plan.size == 9


@pytest.mark.parametrize("rotation", [0, *SIDEWAYS])
def test_part_of_a_word_is_masked_along_its_line(tmp_path: Path, rotation: int) -> None:
    path = _save(tmp_path / "source.pdf", (40, 60, "Frau Huber/Maier zahlt"), rotation=rotation)
    (placement,), saved = _mask(path, ("Maier",))
    assert _file_text(saved) == "Frau Huber/ zahlt"
    ((left, top, right, bottom),) = placement["cover"]
    assert right - left < 30 and bottom - top < 16


@pytest.mark.parametrize("angle", [25, 40, 60, 130, 210])
def test_masked_part_of_a_slanted_word_spares_the_other_letters(tmp_path: Path, angle: int) -> None:
    # The boxes of slanted letters are much larger than the letters.
    path = _slanted(tmp_path / "source.pdf", "Frau Huber/Maier zahlt", angle)
    _, saved = _mask(path, ("Maier",))
    text = _file_text(saved)
    assert all(word in text for word in ("Frau", "Huber", "zahlt")) and "ier" not in text


def test_small_print_below_the_bar_leaves_the_file(tmp_path: Path) -> None:
    path = tmp_path / "source.pdf"
    with fitz.open() as document:
        page = document.new_page(width=420, height=300)
        page.insert_text((40, 60), "Firma Kronkraft baut", fontsize=12)
        page.insert_text((80, 53), "streng geheim", fontsize=4)
        document.save(path)
    _, saved = _mask(path, ("Kronkraft",))
    assert _file_text(saved) == "Firma baut"


def test_watermark_does_not_save_the_lines_below_a_masked_word(tmp_path: Path) -> None:
    # Some programs draw the letters as lines and add the text only for searching.
    path = _slanted(tmp_path / "source.pdf", "Kopie Kopie", 45)
    with fitz.open(path) as document:
        page = document[0]
        page.insert_text((120, 182), "Firma Kronkraft baut")
        (place,), (first_half,) = page.search_for("Kronkraft"), page.search_for("Kron")
        assert any(word.text == "Kopie" and place.intersects(word.box) for word in page_words(page))
        between_letters = fitz.Point(first_half.x1, (place.y0 + place.y1) / 2)
        page.draw_line(between_letters, between_letters + (0, 1), color=(0, 0, 1))
        document.saveIncr()
    _, saved = _mask(path, ("Kronkraft",))
    assert sorted(_file_text(saved).split()) == ["Firma", "Kopie", "Kopie", "baut"]
    with fitz.open(saved) as document:
        assert not [line for line in document[0].get_drawings() if line["color"]]


@pytest.mark.parametrize("mode", REPLACEMENTS)
def test_value_in_a_form_field_leaves_with_the_field(tmp_path: Path, mode: ProcessingMode) -> None:
    # The fields are deleted at the end, so the letters are still there after the masking.
    path = tmp_path / "source.pdf"
    with fitz.open() as document:
        page = document.new_page(width=420, height=300)
        page.insert_text((40, 60), "Rechnung an Klaus Maier")
        field = fitz.Widget()
        field.field_name, field.field_type = "Name", fitz.PDF_WIDGET_TYPE_TEXT
        field.field_value, field.rect = "Frau Anna Huber", fitz.Rect(40, 100, 200, 118)
        page.add_widget(field)
        document.save(path)
    _, saved = _mask(path, ("Anna Huber",), mode)
    code = REPLACEMENTS[mode].format(0)
    assert _file_text(saved) == f"Rechnung an Klaus Maier {code}".strip()


def test_boxes_of_letters_need_no_extraction_before() -> None:
    # After a restart, a draft is saved without reading its file again.
    script = "import fitz, presidio_sidecar.exporting; print(fitz.TOOLS.set_small_glyph_heights())"
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert result.stdout.split() == ["True"], result.stderr


def test_slanted_text_that_cannot_be_removed_stays_out_of_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _slanted(tmp_path / "source.pdf", "Firma Kronkraft baut", 60)
    monkeypatch.setattr(exporting, "_remove_from_pdf_page", lambda *_places, **_kind: None)
    _, saved = _mask(path, ("Kronkraft",))
    assert sorted(_file_text(saved).split()) == ["Firma", "baut"]
    assert _is_picture(saved)


def test_draft_keeps_the_direction_of_the_text(tmp_path: Path) -> None:
    document = _extract(_save(tmp_path / "source.pdf", *INVOICE, rotation=90))
    assert {segment.bbox.turn for segment in document.segments if segment.bbox} == {270}
    assert decode_document(encode_document(document)) == document


@pytest.mark.parametrize("rotation", [90, 270])
def test_draft_of_an_earlier_version_leaks_nothing(tmp_path: Path, rotation: int) -> None:
    # It does not know the direction yet, and takes the lines of the page for tall words.
    path = _save(tmp_path / "source.pdf", *INVOICE, rotation=rotation)
    draft = encode_document(_extract(path))
    for *_segment, box, _confidence in draft["segments"]:
        assert box.pop() == -rotation % 360
    _, saved = _mask(path, VALUES, document=decode_document(draft))
    assert _file_text(saved) == "Rechnung Nr. 17 Frau zahlt an Firma in Wien IBAN bei Tor"


# -- Pages that are stored sideways ----------------------------------------------------


@pytest.mark.parametrize("mode", REPLACEMENTS)
@pytest.mark.parametrize("rotation", SIDEWAYS)
def test_page_stored_sideways_is_masked_like_an_upright_one(
    tmp_path: Path, rotation: int, mode: ProcessingMode
) -> None:
    upright = _save(tmp_path / "upright.pdf", *INVOICE)
    path = _save(tmp_path / "source.pdf", *INVOICE, rotation=rotation)
    assert _extract(path).text == _extract(upright).text

    expected, wanted = _mask(upright, VALUES, mode)
    placements, saved = _mask(path, VALUES, mode)
    assert placements == _about(expected)
    assert _words(saved, -rotation % 360) == _about(_words(wanted))


# -- Lines beside upright text ---------------------------------------------------------


@pytest.mark.parametrize("mode", REPLACEMENTS)
@pytest.mark.parametrize("rotation", SIDEWAYS)
def test_line_in_the_margin_does_not_disturb_the_page(
    tmp_path: Path, rotation: int, mode: ProcessingMode
) -> None:
    margin, body = (60, 290, "Firma Vogelsang, IBAN DE89 3704 0044 0532 0130 00"), INVOICE[:4]
    values = VALUES[:3]
    alone = _save(tmp_path / "alone.pdf", upright=body)
    path = _save(tmp_path / "source.pdf", margin, rotation=rotation, displayed=False, upright=body)
    assert _extract(path).text == f"{_extract(alone).text}\n{margin[2]}"

    in_margin = ("Vogelsang", "DE89 3704 0044 0532 0130 00")
    placements, saved = _mask(path, (*values, *in_margin), mode)
    assert placements[: len(values)] == _about(_mask(alone, values, mode)[0])
    text = _file_text(saved)
    assert not any(value in text for value in (*values, *in_margin))
    assert all(word in text for word in ("Frau", "zahlt an", "in Wien", "Firma", ", IBAN"))


@pytest.mark.parametrize("rotation", [90, 270])
def test_column_headings_are_read_one_by_one(tmp_path: Path, rotation: int) -> None:
    headings = [(40, 60 + 30 * n, name) for n, name in enumerate(("Anna Huber", "Klaus Maier"))]
    rows = ((60, 200, "Summe 17"), (60, 214, "Rest 4"))
    path = _save(
        tmp_path / "source.pdf", *headings, rotation=rotation, displayed=False, upright=rows
    )
    assert _extract(path).text.splitlines() == ["Anna Huber", "Klaus Maier", "Summe 17", "Rest 4"]


@pytest.mark.parametrize("angle", [30, 45, 210, 315])
def test_crossing_line_is_read_after_the_page(tmp_path: Path, angle: float) -> None:
    path = _slanted(tmp_path / "source.pdf", "Kopie von Anna Huber", angle)
    with fitz.open(path) as document:
        for line in range(20):
            document[0].insert_text((40, 40 + 16 * line), f"Zeile {line} von 20")
        document.saveIncr()
    lines = _extract(path).text.splitlines()
    assert lines == [f"Zeile {line} von 20" for line in range(20)] + ["Kopie von Anna Huber"]


# -- Scans and pictures ----------------------------------------------------------------


class TurnedScanOcr(layout_corpus.SehendeOcr):
    """Reads the words of a turned scan as long as their pixels are untouched."""

    def __init__(self, path: Path, words: list[PlacedWord]) -> None:
        self.source_path, self.words, self.codes, self.calls = path, words, [], 0
        self._originals: dict[tuple[int, int], Image.Image] = {}
        with fitz.open(path) as scan:
            self.size_px = (scan[0].rect.width, scan[0].rect.height)


class SheetOcr(TurnedScanOcr):
    """Like Apple's text recognition: The codes are read on a sheet of their own."""

    engine = OcrEngine(name="apple-vision", version="1", readback_layout="sheet")

    def recognize(self, image: Image.Image, *, languages: tuple[str, ...]) -> tuple[OcrWord, ...]:
        rows = (image.height - 2 * _SHEET_MARGIN + _SHEET_GAP) / (_SHEET_LINE_HEIGHT + _SHEET_GAP)
        if rows != len(self.codes):
            return super().recognize(image, languages=languages)
        self.sheet = image
        return tuple(
            OcrWord(
                code,
                _SHEET_MARGIN,
                _SHEET_MARGIN + row * (_SHEET_LINE_HEIGHT + _SHEET_GAP),
                image.width - 2 * _SHEET_MARGIN,
                _SHEET_LINE_HEIGHT,
                (1, 1, 1, row),
            )
            for row, (code, _box) in enumerate(self.codes)
        )


class TurnedPictureOcr:
    """Reads the words of a turned picture, and the codes on every upright cutout."""

    def __init__(self, size: tuple[int, int], words: list[OcrWord]) -> None:
        self.size, self.words = size, tuple(words)
        self.codes: list[tuple[str, tuple[float, ...]]] = []

    def recognize(self, image: Image.Image, *, languages: tuple[str, ...]) -> tuple[OcrWord, ...]:
        if image.size == self.size:
            return self.words
        assert image.width > image.height
        codes = " ".join(code for code, _box in self.codes)
        return (OcrWord(codes, 0, 0, *image.size, (1, 1, 1, 1)),)


def _picture(folder: Path, turned: int) -> tuple[Path, list[PlacedWord]]:
    """The invoice as a ``turned`` picture with two pixels per point, and its upright words."""

    path = folder / f"picture{turned}.png"
    with fitz.open(_save(folder / "invoice.pdf", *INVOICE, **SCAN_FONT)) as document:
        page = document[0]
        pixmap = page.get_pixmap(dpi=144)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        image.rotate(-turned, expand=True).save(path)
        words = page_words(page)
    return path, [(word.text, fitz.Rect(word.box), (word.block, word.line)) for word in words]


def _put_behind(path: Path, picture: Path) -> None:
    """The picture fills the stored page, whichever way it is displayed."""

    with fitz.open(path) as document:
        page = document[0]
        rotation = page.rotation
        page.set_rotation(0)
        page.insert_image(page.rect, filename=picture, keep_proportion=False, overlay=False)
        page.set_rotation(rotation)
        document.saveIncr()


def _scan(folder: Path, turned: int, rotation: int) -> tuple[Path, TurnedScanOcr]:
    """The picture on a PDF page, which can turn it back or even further by its ``rotation``."""

    picture, words = _picture(folder, turned)
    path = folder / f"scan{turned}-{rotation}.pdf"
    with fitz.open() as document:
        size = (300, 420) if turned in (90, 270) else (420, 300)
        page = document.new_page(width=size[0], height=size[1])
        page.insert_image(page.rect, filename=picture)
        page.set_rotation(rotation)
        document.save(path)
    shown = _turning((turned + rotation) % 360)
    return path, TurnedScanOcr(path, [(text, box * shown, line) for text, box, line in words])


def _recognized(*lines: tuple[tuple[int, int], ...]) -> tuple[OcrWord, ...]:
    """Upright words of 40 × 12 pixels at these positions, line by line in reading order."""

    return tuple(
        OcrWord("Wort", left, top, 40, 12, (1, 1, 1, number))
        for number, line in enumerate(lines)
        for left, top in line
    )


def test_line_from_right_to_left_does_not_turn_an_upright_scan() -> None:
    # In Arabic or Hebrew, only the order of the lines tells that a page is upside down.
    upright = _recognized(((100, 10), (50, 10)), ((100, 30), (50, 30)))
    upside_down = _recognized(((100, 30), (50, 30)), ((100, 10), (50, 10)))
    assert ocr_turn(upright) == 0
    assert ocr_turn(upside_down) == 180


def test_single_words_of_a_scan_run_as_the_page_is_turned() -> None:
    sideways = [OcrWord("Wort", 10 + 30 * n, 10, 12, 40, (1, 1, 1, n)) for n in range(3)]
    assert ocr_turn(sideways, rotation=90) == 90
    assert ocr_turn(sideways, rotation=270) == 270
    # They stand upright on a page that is only stored sideways.
    assert ocr_turn(_recognized(((10, 10),), ((10, 30),)), rotation=90) == 0


@pytest.mark.parametrize("rotation", [0, *SIDEWAYS])
@pytest.mark.parametrize("turned", [0, *SIDEWAYS])
def test_turned_scan_is_masked_like_an_upright_one(
    tmp_path: Path, turned: int, rotation: int
) -> None:
    (tmp_path / "upright").mkdir()
    upright, ocr = _scan(tmp_path / "upright", 0, 0)
    _, wanted = _mask(upright, VALUES, CODES, ocr=ocr)
    path, ocr = _scan(tmp_path, turned, rotation)
    placements, saved = _mask(path, VALUES, CODES, ocr=ocr)
    assert {placement["text"]["rotate"] for placement in placements} == {(turned + rotation) % 360}
    # The recognized words are placed by whole pixels.
    assert _words(saved, turned) == _about(_words(wanted), 0.4)


@pytest.mark.parametrize("rotation", [0, 90])
@pytest.mark.parametrize("turned", SIDEWAYS)
def test_codes_of_a_turned_scan_stand_upright_on_the_sheet(
    tmp_path: Path, turned: int, rotation: int
) -> None:
    (tmp_path / "upright").mkdir()
    sheets = []
    for folder, place in ((tmp_path / "upright", (0, 0)), (tmp_path, (turned, rotation))):
        path, ocr = _scan(folder, *place)
        reader = SheetOcr(path, ocr.words)
        _mask(path, VALUES, CODES, ocr=reader)
        sheets.append(reader.sheet)
    expected, sheet = sheets
    difference = ImageChops.difference(expected, sheet.resize(expected.size)).convert("L")
    # Letters are drawn a little differently on a turned page. Upside down, they reach 20.
    assert ImageStat.Stat(difference).mean[0] < 10


@pytest.mark.parametrize("mode", [ProcessingMode.MASK, ProcessingMode.PLACEHOLDER])
@pytest.mark.parametrize("turned", [0, *SIDEWAYS])
def test_masked_text_of_a_searchable_scan_leaves_its_picture(
    tmp_path: Path, turned: int, mode: ProcessingMode
) -> None:
    # Such a scan has a text layer of its own, so that no text recognition is needed.
    picture, _words = _picture(tmp_path, turned)
    path = _save(tmp_path / "scan.pdf", *INVOICE, rotation=-turned % 360, **SCAN_FONT)
    _put_behind(path, picture)

    placements, target = _mask(path, VALUES, mode)
    with fitz.open(target) as document, Image.open(picture) as before:
        page = document[0]
        stored = document.extract_image(page.get_images()[0][0])["image"]
        after = Image.open(io.BytesIO(stored)).convert("RGB")
        changed = ImageChops.difference(before.convert("RGB"), after)
        for cover in (box for placement in placements for box in placement["cover"]):
            # Two pixels per point; those at the edge belong to the place only in part.
            place = fitz.Rect(cover) * page.derotation_matrix * 2
            inside = (place + (1, 1, -1, -1)).round()
            assert after.crop(tuple(inside)).getcolors() == [(inside.width * inside.height, WHITE)]
            changed.paste((0, 0, 0), tuple((place + (-1, -1, 1, 1)).round()))
    assert changed.getbbox() is None


@pytest.mark.parametrize("rotation", [0, *SIDEWAYS])
@pytest.mark.parametrize("mode", [CODES, ProcessingMode.MASK, ProcessingMode.REMOVE])
def test_tesseract_layer_covers_descenders_and_round_digits(
    tmp_path: Path, rotation: int, mode: ProcessingMode
) -> None:
    kept = ((32, 40, "Frau"), (190, 40, "zahlt"), (32, 60, "Wert"), (90, 73.5, "Bleibt"))
    values = ((90, 40, "Peggy Popp"), (90, 60, "0800 9980"))
    path = tmp_path / "scan.pdf"
    with fitz.open() as paper, fitz.open() as scan:
        original = paper.new_page(width=280, height=120)
        for x, y, text in kept:
            original.insert_text((x, y), text, fontname="helv", fontsize=14)
        expected = original.get_pixmap(dpi=288)
        for x, y, text in values:
            original.insert_text((x, y), text, fontname="cour", fontsize=14)
        picture = original.get_pixmap(dpi=288)

        width, height = (120, 280) if rotation % 180 else (280, 120)
        page = scan.new_page(width=width, height=height)
        page.insert_image(page.rect, pixmap=picture, rotate=rotation)
        page.set_rotation(rotation)
        for x, y, text in (*kept, *values):
            point = fitz.Point(x, y - 0.5) * page.derotation_matrix
            page.insert_text(
                point, text, fontname="coit", fontsize=14, render_mode=3, rotate=rotation
            )
        # Tesseract's invisible font has almost no descent. Reproduce its metrics
        # without requiring the OCR engine or language files on the test machine.
        font = page.get_fonts()[0][0]
        scan.xref_set_key(font, "BaseFont", "/GlyphLessFont")
        scan.xref_set_key(
            font,
            "FontDescriptor",
            "<< /Type /FontDescriptor /FontName /GlyphLessFont /Flags 5 /Ascent 1000 "
            "/Descent -1 /CapHeight 1000 /FontBBox [0 0 500 1000] /ItalicAngle 0 /StemV 80 >>",
        )
        scan.save(path)

    plans, saved = _mask(path, tuple(text for _, _, text in values), mode)
    with fitz.open(saved) as document:
        page = document[0]
        # Inspect the embedded image without the bars or codes drawn over it.
        stored = fitz.Pixmap(document, page.get_images()[0][0])
        assert stored.samples == expected.samples
        assert len(plans) == len(values)
        for index, plan in enumerate(plans):
            (cover,) = plan["cover"]
            assert cover[3] > values[index][1]
            assert any(
                tuple(drawing["rect"] * page.rotation_matrix) == _about(tuple(cover))
                for drawing in page.get_drawings()
            )
            if mode is CODES:
                code = REPLACEMENTS[mode].format(index)
                assert page.get_text(clip=fitz.Rect(cover) * page.derotation_matrix).strip() == code
                assert plan["text"]["value"] == code
        assert all(text not in page.get_text() for _, _, text in values)


def test_fresh_ocr_on_a_tesseract_page_uses_its_own_pixel_box() -> None:
    bounds = fitz.Rect(0, 0, 280, 120)
    layer = TextStyle((90, 26, 174, 40), 40, 14, (0, 0, 0), "mono", False, glyphless=True)
    cached = TextStyle.from_tuple(layer.as_tuple())
    item = PdfRedaction(
        0,
        (90, 30, 174, 43),
        "Peggy Popp",
        replacement="<<PERSON_12345678>>",
        verify_source_text=False,
    )
    assert plan_replacements(bounds, [], [item], [cached]) == plan_replacements(bounds, [], [item])


@pytest.mark.parametrize("rotation", [0, *SIDEWAYS])
def test_text_and_lines_on_a_picture_stay_beside_a_masked_value(
    tmp_path: Path, rotation: int
) -> None:
    # The picture can also be the paper of a letter, with tight lines and tables on it.
    path = _save(tmp_path / "source.pdf", *_tight_lines(10), rotation=rotation)
    paper = tmp_path / "paper.png"
    Image.new("RGB", (20, 20), "ivory").save(paper)
    _put_behind(path, paper)
    with fitz.open(path) as document:
        page = document[0]
        start, end = (fitz.Point(x, 71.5) * page.derotation_matrix for x in (66, 124))
        page.draw_line(start, end)
        document.saveIncr()
    _, saved = _mask(path, ("Anna Huber",))
    assert _file_text(saved) == "rief Klaus Maier an Frau zahlt am See"
    with fitz.open(saved) as document:
        assert [line["type"] for line in document[0].get_drawings()].count("s") == 1


@pytest.mark.parametrize("turned", SIDEWAYS)
def test_turned_picture_is_masked_like_an_upright_one(tmp_path: Path, turned: int) -> None:
    saved = []
    for angle in (0, turned):
        path, words = _picture(tmp_path, angle)
        turning = _turning(angle, 840, 600)
        recognized = []
        for text, box, line in words:
            left, top, right, bottom = fitz.Rect(box * 2).round() * turning
            place = (left, top, right - left, bottom - top)
            recognized.append(OcrWord(text, *place, (1, line[0], 1, line[1])))
        with Image.open(path) as picture:
            ocr = TurnedPictureOcr(picture.size, recognized)
        placements, target = _mask(path, VALUES, CODES, ocr=ocr)
        assert {placement["text"]["rotate"] for placement in placements} == {angle}
        with Image.open(target) as picture:
            saved.append(picture.convert("RGB").rotate(angle, expand=True))
    assert ImageChops.difference(*saved).getbbox() is None
