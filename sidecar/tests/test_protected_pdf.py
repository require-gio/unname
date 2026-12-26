"""A masked PDF can be saved, however its pages are written, and nothing masked stays in it.

MuPDF damages some pages when it removes text from them, and a few even when it only cleans the
file. The check rejects such a page. The export then writes it in a safer way, at the latest as
a picture (:class:`~presidio_sidecar.exporting.PageWay`).
"""

from __future__ import annotations

import errno
import io
import math
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import fitz
import pytest
from PIL import Image, ImageChops

from presidio_sidecar import exporting, protected_pdf
from presidio_sidecar.document_workflow import export_processed_document
from presidio_sidecar.exporting import (
    ExportResult,
    ExportValidationError,
    PdfVerificationError,
)
from presidio_sidecar.pdf_text import page_characters, page_words
from presidio_sidecar.processing import ProcessingMode
from presidio_sidecar.redactions import RedactionArea, plan_redactions
from test_turned_text import CODES, REPLACEMENTS, _edits, _extract

VALUE = "Hans Meier"
CODE = REPLACEMENTS[CODES].format(0)
NAME = "BT /helv 11 Tf 40 250 Td (Hans Meier) Tj ET\n"

#: Pages where MuPDF moves or drops the text after a masked value.
FRAGILE = {
    # A text at the origin of its coordinates starts with "0 0 Td". MuPDF drops that.
    "corner": NAME + "BT /helv 9 Tf 0 0 Td (Ecke) Tj ET",
    "own origin": NAME + "q 1 0 0 1 40 200 cm BT /helv 9 Tf 0 0 Td (Rechnung 4711) Tj ET Q",
    "next line": (
        "BT /helv 11 Tf 14 TL 40 250 Td (Herr Hans Meier) Tj (Hauptplatz 12) ' "
        '2 0 (1100 Wien) " ET'
    ),
}
#: The words after the value follow in another size, without a position. MuPDF moves them.
SIZES = (
    "BT 40 250 Td /helv 12 Tf (Herr Hans Meier) Tj /helv 6 Tf ( Note 1) Tj "
    "/helv 12 Tf ( in Wien) Tj 0 -20 Td (Anna) Tj ET"
)


def _pdf(
    path: Path,
    *contents: str,
    background: bool = False,
    rotation: int = 0,
    change: Callable[[fitz.Document], object] = lambda _document: None,
) -> Path:
    """A PDF with these page contents, in the words of the program that wrote it."""

    with fitz.open() as document:
        for content in contents:
            page = document.new_page(width=420, height=300)
            for name in ("helv", "hebo"):
                page.insert_font(fontname=name)
            drawn = b""
            if background:
                pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40), False)
                pixels.clear_with(245)
                page.insert_image(page.rect, pixmap=pixels)
                drawn = page.read_contents()
            xref = document.get_new_xref()
            document.update_object(xref, "<<>>")
            document.update_stream(xref, b"q\n%b\nQ\n%b" % (drawn, content.encode("latin-1")))
            page.set_contents(xref)
            page.set_rotation(rotation)
        change(document)
        document.save(path)
    return path


def _export(
    source: Path,
    values: tuple[str, ...] = (VALUE,),
    mode: ProcessingMode = CODES,
    *,
    kept: tuple[tuple[int, int], ...] = (),
    areas: tuple[RedactionArea, ...] = (),
    ocr: Any = None,
) -> ExportResult:
    document = _extract(source, ocr)
    edits = _edits(document.text, values, mode)
    if areas:
        object.__setattr__(edits, "redactions", plan_redactions(areas, document, source))
    return export_processed_document(
        source,
        source.with_name(f"{source.stem}-{mode}.pdf"),
        document=document,
        source_text=document.text,
        processing=edits,
        pdf_retained_spans=kept,
        ocr_backend=ocr,
        pdf_ocr_dpi=150,
    )


def _words(path: Path, page: int = 0) -> list[str]:
    with fitz.open(path) as document:
        return [word.text for word in page_words(document[page])]


def _farthest_move(source: Path, saved: Path, page: int = 0) -> float:
    """How far a word has moved that was not masked. Each word is there only once."""

    places = []
    for path in (source, saved):
        with fitz.open(path) as document:
            words = page_words(document[page])
        places.append({word.text: (word.x0, (word.y0 + word.y1) / 2) for word in words})
    before, after = places
    lost = (math.inf, math.inf)
    return max(
        abs(old - new)
        for word, place in before.items()
        if word not in VALUE.split()
        for old, new in zip(place, after.get(word, lost), strict=True)
    )


def _picture(path: Path, page: int = 0) -> Image.Image:
    with fitz.open(path) as document:
        pixels = document[page].get_pixmap(dpi=144, alpha=False, annots=False)
    return Image.frombytes("RGB", (pixels.width, pixels.height), pixels.samples)


def _difference(source: Path, saved: Path, *masked: tuple[float, float, float, float]) -> int:
    """How much the pages differ outside of the masked places, from 0 to 255."""

    images = [_picture(path) for path in (source, saved)]
    assert images[0].size == images[1].size
    for image in images:
        for x0, y0, x1, y1 in masked:
            image.paste((255, 255, 255), (int(2 * x0), int(2 * y0), int(2 * x1), int(2 * y1)))
    difference = ImageChops.difference(*images).convert("L")
    # Smoothed edges do not matter, but a letter in another place does.
    size = (difference.width // 8, difference.height // 8)
    return difference.resize(size, Image.Resampling.BOX).getextrema()[1]


def _everything_in(path: Path) -> bytes:
    """All objects of the file and all streams without their compression."""

    with fitz.open(path) as document:
        parts = [document.xref_object(-1).encode()]
        for xref in range(1, document.xref_length()):
            parts.append(document.xref_object(xref).encode("utf-8", "replace"))
            if document.xref_is_stream(xref) and "/Image" not in document.xref_object(xref):
                parts.append(document.xref_stream(xref) or b"")
    return b"\n".join(parts)


# -- Pages that MuPDF damages ----------------------------------------------------------


@pytest.mark.parametrize("mode", REPLACEMENTS)
@pytest.mark.parametrize("content", FRAGILE.values(), ids=FRAGILE)
def test_words_after_a_masked_value_stay_where_they_are(
    tmp_path: Path, content: str, mode: ProcessingMode
) -> None:
    source = _pdf(tmp_path / "source.pdf", content, background=True)
    result = _export(source, mode=mode)
    assert _farthest_move(source, result.path) <= 0.05
    assert not {"Hans", "Meier"} & set(_words(result.path))
    assert REPLACEMENTS[mode].format(0) in " ".join(_words(result.path))
    assert result.verification.picture_pages == 0


def test_page_without_a_masked_value_keeps_its_words(tmp_path: Path) -> None:
    # MuPDF loses these lines when it cleans the file.
    source = _pdf(tmp_path / "source.pdf", NAME, FRAGILE["next line"].replace(VALUE, "Huber"))
    result = _export(source)
    assert _words(result.path, 1) == ["Herr", "Huber", "Hauptplatz", "12", "1100", "Wien"]
    assert _farthest_move(source, result.path, 1) <= 0.05


@pytest.mark.parametrize("mode", REPLACEMENTS)
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_page_that_cannot_be_edited_becomes_a_picture(
    tmp_path: Path, rotation: int, mode: ProcessingMode
) -> None:
    source = _pdf(tmp_path / "source.pdf", SIZES, rotation=rotation)
    result = _export(source, mode=mode)
    assert result.verification.picture_pages == 1
    with fitz.open(source) as original, fitz.open(result.path) as saved:
        (before,), (after,) = original, saved
        assert (after.rect, after.rotation) == (before.rect, before.rotation)
        assert len(after.get_images()) == 1
        first, last = (before.search_for(word)[0] for word in VALUE.split())
        # The code is wider than the name.
        place = ((first | last) + (-2, -4, 45, 4)) * before.rotation_matrix
    assert _difference(source, result.path, tuple(place)) < 40
    # The words can still be selected and searched, at their old places.
    code = REPLACEMENTS[mode].format(0).split()
    assert _words(result.path) == ["Herr", *code, "Note", "1", "in", "Wien", "Anna"]
    assert _farthest_move(source, result.path) < 2


@pytest.mark.parametrize("values", [("Hans Meier N",), ("Hans Meier", "te")], ids=["end", "start"])
def test_rest_of_a_word_stays_where_it_is(tmp_path: Path, values: tuple[str, ...]) -> None:
    """MuPDF also moves the letters of a word that is only masked in part."""

    content = "BT 40 250 Td /helv 12 Tf (Herr Hans Meier) Tj /helv 6 Tf ( Note) Tj ET"
    source = _pdf(tmp_path / "source.pdf", content)
    with fitz.open(source) as document:
        places = [tuple(place) for value in values for place in document[0].search_for(value)]
    result = _export(source, values, ProcessingMode.REMOVE)
    assert result.verification.picture_pages == 1
    assert _difference(source, result.path, *places) < 40


def test_only_the_page_that_fails_becomes_a_picture(tmp_path: Path) -> None:
    source = _pdf(tmp_path / "source.pdf", NAME, SIZES, FRAGILE["corner"])
    result = _export(source)
    assert (result.verification.picture_pages, result.verification.rendered_pages) == (1, 3)
    with fitz.open(result.path) as saved:
        assert [len(page.get_images()) for page in saved] == [0, 1, 0]
        assert ["Hans" in page.get_text() for page in saved] == [False] * 3


def test_nothing_of_the_old_page_stays_in_the_file(tmp_path: Path) -> None:
    def shared(document: fitz.Document) -> None:
        # Resources of all pages and tags for screen readers can repeat the text of a page.
        form = document.get_new_xref()
        document.update_object(form, "<</Type/XObject/Subtype/Form/BBox[0 0 9 9]>>")
        document.update_stream(form, NAME.encode())
        _kind, parent = document.xref_get_key(document.page_xref(0), "Parent")
        pages = int(parent.split()[0])
        document.xref_set_key(pages, "Resources", f"<</XObject<</Old {form} 0 R>>>>")
        tags = document.get_new_xref()
        document.update_object(tags, f"<</Type/StructTreeRoot/ActualText({VALUE})>>")
        document.xref_set_key(document.pdf_catalog(), "StructTreeRoot", f"{tags} 0 R")
        document.set_metadata({"author": VALUE})

    source = _pdf(tmp_path / "source.pdf", SIZES, "BT /helv 11 Tf 40 250 Td (Ende) Tj ET")
    with fitz.open(source) as document:
        shared(document)
        document.save(tmp_path / "shared.pdf")
    assert _everything_in(tmp_path / "shared.pdf").count(b"Meier") == 4
    result = _export(tmp_path / "shared.pdf")
    assert result.verification.picture_pages == 1
    assert b"Meier" not in _everything_in(result.path)
    assert _words(result.path, 1) == ["Ende"]


def test_picture_contains_the_code_if_it_cannot_have_a_text_layer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_document: fitz.Document, words: list[Any], codes: list[Any]) -> None:
        if words or codes:
            raise RuntimeError

    monkeypatch.setattr(exporting, "_insert_text_layer", broken)
    source = _pdf(tmp_path / "source.pdf", SIZES)
    result = _export(source)
    assert result.verification.picture_pages == 1
    assert _words(result.path) == []
    # "Herr" ends at 65 pt, and the code follows.
    assert _difference(source, result.path, (66, 30, 200, 56)) < 40
    code = _picture(result.path).crop((2 * 70, 2 * 38, 2 * 130, 2 * 54))
    assert code.convert("L").getextrema()[0] < 100


def test_text_that_cannot_be_removed_stays_out_of_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(exporting, "_remove_from_pdf_page", lambda *_places, **_kind: None)
    result = _export(_pdf(tmp_path / "source.pdf", NAME))
    assert result.verification.picture_pages == 1
    assert _words(result.path) == [CODE]
    assert b"Meier" not in _everything_in(result.path)


# -- The check stays strict ------------------------------------------------------------


def test_picture_that_shows_a_masked_value_is_not_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    painted = exporting.painted_picture
    monkeypatch.setattr(exporting, "painted_picture", lambda page, _paints: painted(page, ()))
    source = _pdf(tmp_path / "source.pdf", SIZES)
    with pytest.raises(PdfVerificationError, match="im Bild ihrer Seite noch sichtbar"):
        _export(source)
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize(
    ("added", "problem"),
    [
        ("picture", "nicht ihr geschuetztes Bild"),
        ("text", "ohne Textebene enthaelt weiterhin Text"),
    ],
)
def test_page_that_became_a_picture_shows_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, added: str, problem: str
) -> None:
    clean = exporting._sanitize_pdf_document

    def leaking(document: fitz.Document) -> None:
        clean(document)
        if document[0].get_images():
            if added == "picture":
                image = io.BytesIO()
                _picture(source).save(image, format="PNG")
                document[0].insert_image(document[0].rect, stream=image.getvalue())
            else:
                document[0].insert_text((40, 200), VALUE)

    monkeypatch.setattr(exporting, "_sanitize_pdf_document", leaking)
    source = _pdf(tmp_path / "source.pdf", SIZES)
    with pytest.raises(PdfVerificationError, match=problem):
        _export(source)
    assert list(tmp_path.iterdir()) == [source]


def test_wrong_place_is_an_error_on_every_way(tmp_path: Path) -> None:
    source = _pdf(tmp_path / "source.pdf", NAME)
    wrong = exporting.PdfRedaction(0, (40, 200, 90, 215), VALUE, replacement=CODE)
    with pytest.raises(ExportValidationError, match="nicht den erwarteten Text"):
        protected_pdf.export_protected_pdf(source, tmp_path / "saved.pdf", [wrong])
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize(
    "error", [OSError(errno.ENOSPC, "disk full"), exporting.OriginalChangedError("changed")]
)
def test_trouble_with_the_files_is_not_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    attempts = []

    def failing(*_arguments: Any, **_options: Any) -> None:
        attempts.append(1)
        raise error

    monkeypatch.setattr(protected_pdf, "export_redacted_pdf", failing)
    with pytest.raises(type(error)):
        _export(_pdf(tmp_path / "source.pdf", NAME))
    assert attempts == [1]


# -- Masked values in further places ---------------------------------------------------


def test_value_is_masked_wherever_the_check_still_finds_it(tmp_path: Path) -> None:
    again = (
        "BT /helv 11 Tf 40 200 Td (Gruss von Hans Meier) Tj ET "
        "BT /helv 11 Tf 40 180 Td (Hans) Tj 0 -14 Td (Meier) Tj ET"
    )
    source = _pdf(tmp_path / "source.pdf", NAME + again, again)
    result = _export(source)
    # A value over two lines has its code in the first one.
    assert [" ".join(_words(result.path, page)).count(CODE) for page in (0, 1)] == [3, 2]
    assert b"Meier" not in _everything_in(result.path)
    assert result.verification.further_places == 4
    assert result.verification.picture_pages == 0


def test_kept_value_stays(tmp_path: Path) -> None:
    source = _pdf(tmp_path / "source.pdf", NAME + "BT /helv 11 Tf 40 200 Td (Hans Meier) Tj ET")
    start = _extract(source).text.rindex(VALUE)
    result = _export(source, kept=((start, start + len(VALUE)),))
    assert sorted(_words(result.path)) == [CODE, "Hans", "Meier"]
    assert result.verification.further_places == 0


# -- Unusual pages ---------------------------------------------------------------------


def test_form_fields_and_notes_are_not_missed_in_the_picture(tmp_path: Path) -> None:
    def fill(document: fitz.Document) -> None:
        page = document[0]
        field = fitz.Widget()
        field.field_name, field.field_type = "Name", fitz.PDF_WIDGET_TYPE_TEXT
        field.field_value, field.rect = "Frau Huber", fitz.Rect(40, 100, 200, 118)
        page.add_widget(field)
        page.add_freetext_annot(fitz.Rect(40, 200, 300, 220), "Notiz von Petra")

    source = _pdf(tmp_path / "source.pdf", SIZES, change=fill)
    result = _export(source)
    assert result.verification.picture_pages == 1
    assert _words(result.path) == ["Herr", CODE, "Note", "1", "in", "Wien", "Anna"]


def test_redaction_marks_of_another_program_are_not_carried_out(tmp_path: Path) -> None:
    def mark(document: fitz.Document) -> None:
        document[0].add_redact_annot(document[0].search_for("Ecke")[0])

    source = _pdf(tmp_path / "source.pdf", FRAGILE["corner"], change=mark)
    result = _export(source)
    assert sorted(_words(result.path)) == [CODE, "Ecke"]


@pytest.mark.parametrize("content", [NAME + "BT /helv 9 Tf 40 200 Td (Wien) Tj ET", SIZES])
@pytest.mark.parametrize("rotation", [0, 90])
def test_page_with_a_unit_of_its_own(tmp_path: Path, rotation: int, content: str) -> None:
    def enlarge(document: fitz.Document) -> None:
        document.xref_set_key(document.page_xref(0), "UserUnit", "2")

    source = _pdf(tmp_path / "source.pdf", content, rotation=rotation, change=enlarge)
    result = _export(source)
    with fitz.open(source) as original, fitz.open(result.path) as saved:
        assert saved[0].rect == original[0].rect
        before, after = original[0].search_for("Wien")[0], saved[0].search_for("Wien")[0]
        assert abs(before.tl - after.tl) < 4
        (code,) = saved[0].search_for(CODE)
        assert original[0].search_for("Hans")[0].intersects(code)
    assert not {"Hans", "Meier"} & set(_words(result.path))


def test_words_in_another_order_than_on_the_page(tmp_path: Path) -> None:
    # MuPDF turns the words of a Hebrew line around, but not if it reads only a part of the page.
    source = tmp_path / "source.pdf"
    font = fitz.Font(script=fitz.mupdf.UCDN_SCRIPT_HEBREW)
    with fitz.open() as document:
        page = document.new_page(width=420, height=300)
        page.insert_font(fontname="hebrew", fontbuffer=font.buffer)
        page.insert_text(
            (40, 60), "\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd", fontname="hebrew"
        )
        page.insert_text((40, 120), "Wien")
        document.save(source)
    value = _extract(source).text.splitlines()[0]
    assert len(value.split()) == 2
    result = _export(source, (value,))
    assert sorted(_words(result.path)) == [CODE, "Wien"]
    assert result.verification.picture_pages == 0


@pytest.mark.parametrize(
    "content", ["BT /helv 11 Tf 40 250 Td (Herr Hans Meier) Tj ET", SIZES], ids=["line", "sizes"]
)
def test_text_that_the_file_gives_to_its_glyphs(tmp_path: Path, content: str) -> None:
    # The text of a ligature or of a drawn word can be in the file (``ActualText``). MuPDF
    # spreads it over the glyphs, but differently if it reads only a part of the page.
    words = _words(_pdf(tmp_path / "plain.pdf", content))
    marked = f"/P <</ActualText ({' '.join(words)})>> BDC {content} EMC"
    source = _pdf(tmp_path / "source.pdf", marked)
    result = _export(source)
    assert _words(result.path) == [
        CODE if word == "Hans" else word for word in words if word != "Meier"
    ]
    assert b"Meier" not in _everything_in(result.path)


def test_ligature_in_a_word_that_is_masked_in_part(tmp_path: Path) -> None:
    # One glyph for three letters. The last two have no width if the font in the file lacks
    # them as single letters, like most fonts from office programs.
    text = [*"Herr Ge", "ffi", *"ner. Wien"]
    font = fitz.Font(script=fitz.mupdf.UCDN_SCRIPT_HEBREW)
    glyphs = {
        letters: f"<{font.has_glyph(0x05D0 + index):04X}>"
        for index, letters in enumerate(dict.fromkeys(text))
    }
    pairs = [f"{glyph} <{letters.encode('utf-16-be').hex()}>" for letters, glyph in glyphs.items()]
    source = tmp_path / "source.pdf"
    with fitz.open() as document:
        page = document.new_page(width=420, height=300)
        embedded = page.insert_font(fontname="embedded", fontbuffer=font.buffer)
        document.update_stream(
            int(document.xref_get_key(embedded, "ToUnicode")[1].split()[0]),
            (
                "/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapType 2 def "
                "1 begincodespacerange <0000> <FFFF> endcodespacerange "
                f"{len(pairs)} beginbfchar {' '.join(pairs)} endbfchar endcmap end end"
            ).encode(),
        )
        line = "".join(glyphs[letters] for letters in text)
        xref = document.get_new_xref()
        document.update_object(xref, "<<>>")
        document.update_stream(xref, f"BT /embedded 11 Tf 40 250 Td [{line}] TJ ET".encode())
        page.set_contents(xref)
        document.save(source)
    with fitz.open(source) as document:
        widths = {char.text: char.box[2] - char.box[0] for char in page_characters(document[0])}
    assert widths["f"] == 0
    result = _export(source, ("Geffiner",))
    assert _words(result.path) == ["Herr", ".", "Wien", CODE]
    assert result.verification.picture_pages == 0


@pytest.mark.parametrize(("x", "seen"), [(-4, "Hans"), (400, "Han")], ids=["left", "right"])
def test_replacement_of_a_cut_off_word_stays_on_the_page(
    tmp_path: Path, x: float, seen: str
) -> None:
    source = _pdf(tmp_path / "source.pdf", f"BT /helv 11 Tf {x} 250 Td (Hans) Tj ET")
    assert _words(source) == [seen]
    result = _export(source, (seen,))
    with fitz.open(result.path) as saved:
        (code,) = saved[0].search_for(CODE)
        assert (saved[0].rect + (-0.01, 0, 0.01, 0)).contains(code)


def test_words_that_only_the_value_kept_apart(tmp_path: Path) -> None:
    # The value stands elsewhere, but between them in the file. Now they read as one word.
    content = (
        "BT /helv 11 Tf 40 250 Td (Fa.) Tj ET BT /helv 11 Tf 40 200 Td (Hans Meier) Tj ET "
        "BT /helv 11 Tf 56 250 Td (KG) Tj ET"
    )
    source = _pdf(tmp_path / "source.pdf", content)
    assert _words(source) == ["Fa.", "Hans", "Meier", "KG"]
    result = _export(source, mode=ProcessingMode.REMOVE)
    assert _words(result.path) == ["Fa.KG"]
    assert result.verification.picture_pages == 0


def test_replacement_with_an_apostrophe_can_be_read(tmp_path: Path) -> None:
    source = _pdf(tmp_path / "source.pdf", NAME)
    document = _extract(source)
    result = _export_as(source, document, "[Driver’s license number]")
    assert " ".join(_words(result.path)) == "[Driver’s license number]"


def test_replacement_that_the_font_cannot_write_becomes_a_bar(tmp_path: Path) -> None:
    source = _pdf(tmp_path / "source.pdf", NAME)
    result = _export_as(source, _extract(source), "高橋")
    assert _words(result.path) == []
    assert _picture(result.path).getpixel((2 * 60, 2 * 46)) == (0, 0, 0)


def _export_as(source: Path, document: Any, replacement: str) -> ExportResult:
    edits = _edits(document.text, (VALUE,), CODES)
    (applied,) = edits.applied_findings
    applied = replace(applied, output_end=applied.output_start + len(replacement))
    return export_processed_document(
        source,
        source.with_name("saved.pdf"),
        document=document,
        source_text=document.text,
        processing=type(edits)(edits.text.replace(CODE, replacement), (applied,)),
    )
