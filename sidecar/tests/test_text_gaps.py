"""Two words may only be told apart if masked text really stood between them."""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path

import fitz
import pytest
from PIL import Image

from presidio_sidecar.exporting import (
    PdfRedaction,
    PdfTextLayerWord,
    PdfVerificationError,
    export_redacted_pdf,
    verify_redacted_pdf,
)
from presidio_sidecar.extraction import OcrWord
from presidio_sidecar.pdf_text import page_words
from presidio_sidecar.redactions import PageArea
from presidio_sidecar.text_direction import turned_back
from presidio_sidecar.text_gaps import ocr_text_with_gaps, pdf_text_with_gaps
from presidio_sidecar.value_matching import Repetition

#: Text at a position. A page stores its pieces in this order.
Piece = tuple[float, float, str]


def _export(
    tmp_path: Path, *pieces: Piece, rotation: int = 0, areas: Sequence[PageArea] = ()
) -> str:
    """Masks "Anna Huber" at the top and every "Kronkraft", and leaves the rest readable."""

    source, destination = tmp_path / "original.pdf", tmp_path / "export.pdf"
    with fitz.open() as document:
        page = document.new_page()
        page.set_rotation(rotation)
        for x, y, text in ((50, 40, "Anna Huber"), *pieces):
            point = fitz.Point(x, y) * page.derotation_matrix
            page.insert_text(point, text, fontsize=10, rotate=rotation)
        document.save(source)
        first, last, *words = page_words(page)
    name, turn = tuple(fitz.Rect(first.box) | last.box), first.turn
    redactions = [
        PdfRedaction(0, name, "Anna Huber", repetition=Repetition.WORD_START, turn=turn),
        *(
            PdfRedaction(0, word.box, word.text, turn=turn)
            for word in words
            if word.text == "Kronkraft"
        ),
    ]
    export_redacted_pdf(source, destination, redactions, areas=areas)
    with fitz.open(destination) as exported:
        return " ".join(exported[0].get_text().split())


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize(
    "pieces",
    [
        pytest.param([(50, 80, "Anna Kronkraft Huber")], id="one line"),
        pytest.param([(50, 80, "rief Anna Kronkraft"), (50, 100, "Huber an")], id="end of a line"),
        pytest.param(
            [(50, 80, "rief Anna"), (50, 100, "Kronkraft Huber an")], id="start of a line"
        ),
        pytest.param(
            [(50, 80, "rief Anna"), (50, 100, "Kronkraft"), (50, 120, "Huber an")], id="whole line"
        ),
        # Some programs store every word on its own, without a space.
        pytest.param([(50, 80, "Anna"), (75, 80, "Kronkraft"), (122, 80, "Huber")], id="no spaces"),
    ],
)
def test_masked_text_parts_the_words_around_it(
    tmp_path: Path, pieces: list[Piece], rotation: int
) -> None:
    result = _export(tmp_path, *pieces, rotation=rotation)
    assert "Anna" in result and "Huber" in result
    assert "Kronkraft" not in result


@pytest.mark.parametrize(
    "pieces",
    [
        pytest.param([(50, 80, "Kronkraft Anna Huber Kronkraft")], id="masked text around it"),
        # The table is stored row by row. In the file, masked text stands between the words.
        pytest.param(
            [(50, 80, "Anna"), (76, 80, "Kronkraft"), (50, 100, "Huber")],
            id="wrapped in a cell before a masked one",
        ),
        pytest.param(
            [(50, 80, "Ort"), (97, 80, "Anna"), (50, 100, "Kronkraft"), (97, 100, "Huber")],
            id="wrapped in a cell after a masked one",
        ),
        # A form is stored after the page. There, the words follow each other.
        pytest.param(
            [(75, 80, "Kronkraft"), (50, 80, "Anna"), (122, 80, "Huber")],
            id="only apart on the page",
        ),
    ],
)
def test_overlooked_name_beside_masked_text_is_still_found(
    tmp_path: Path, pieces: list[Piece]
) -> None:
    with pytest.raises(PdfVerificationError, match="weiterhin extrahierbar"):
        _export(tmp_path, *pieces)


def test_area_between_the_lines_of_an_overlooked_name(tmp_path: Path) -> None:
    # In the file, the next cell stands between the words. The area on the page does not.
    pieces = [(50, 80, "Anna"), (76, 80, "Kronkraft"), (50, 110, "Huber")]
    with pytest.raises(PdfVerificationError, match="weiterhin extrahierbar"):
        _export(tmp_path, *pieces, areas=[PageArea(0, (45, 88, 80, 96))])


@pytest.mark.parametrize(
    ("line", "right", "down", "gap"),
    [
        pytest.param("Anna Notiz Huber", 0, 0, "\0", id="masked"),
        pytest.param("Anna Notiz Huber", 100, 0, "", id="masked further right"),
        pytest.param("Anna Notiz Huber", 0, 100, "", id="masked further down"),
        pytest.param("Vera Notiz Huber", 0, 0, "", id="other word in the source"),
    ],
)
def test_only_masked_text_parts_two_words(line: str, right: int, down: int, gap: str) -> None:
    with fitz.open() as source, fitz.open() as exported:
        original, page = source.new_page(), exported.new_page()
        original.insert_text((50, 80), line, fontsize=10)
        first, masked, last = (fitz.Rect(word[:4]) for word in original.get_text("words"))
        page.insert_text((first.x0, 80), "Anna", fontsize=10)
        page.insert_text((last.x0, 80), "Huber", fontsize=10)
        place = masked + (right, down, right, down)
        # A reading that differs from the page stays as it is.
        readings = (page.get_text(), "Anna Huber", "something else")
        expected = [f"Anna\n{gap}Huber\n", f"Anna {gap}Huber", "something else"]
        assert pdf_text_with_gaps(readings, page, original, [place]) == expected


def test_check_without_the_source_trusts_no_gap(tmp_path: Path) -> None:
    _export(tmp_path, (50, 80, "Anna Kronkraft Huber"))
    source, exported = tmp_path / "original.pdf", tmp_path / "export.pdf"
    with fitz.open(source) as document:
        name, *_parts = document[0].search_for("Anna Huber")
    item = PdfRedaction(0, tuple(name), "Anna Huber", repetition=Repetition.WORD_START)
    with pytest.raises(PdfVerificationError, match="weiterhin extrahierbar"):
        verify_redacted_pdf(exported, ("Anna Huber",), positioned_redactions=(item,))


def _word(text: str, left: int, top: int, right: int, bottom: int) -> OcrWord:
    return OcrWord(text, left, top, right - left, bottom - top, (1, 1, 1, 1))


@pytest.mark.parametrize(
    ("first", "place", "second", "expected"),
    [
        # Apple's OCR extends one of the two words into the space, but not always the same one.
        ((478, 612, 760, 676), (615, 611, 770, 679), (765, 616, 931, 678), "Anna \0 Huber"),
        ((477, 476, 649, 526), (619, 473, 856, 536), (821, 476, 1012, 539), "Anna \0 Huber"),
        ((477, 476, 614, 526), (250, 550, 560, 600), (250, 620, 400, 670), "Anna \0 Huber"),
        # At the end of a line, a masked word looks like the cell of the next column.
        ((477, 476, 614, 526), (619, 473, 856, 536), (250, 550, 400, 600), "Anna Huber"),
        ((250, 476, 387, 526), (450, 510, 690, 560), (250, 550, 400, 600), "Anna Huber"),
        ((477, 476, 614, 526), (250, 473, 470, 536), (620, 476, 770, 539), "Anna Huber"),
        ((477, 476, 614, 526), (520, 550, 700, 600), (620, 476, 770, 539), "Anna Huber"),
        ((250, 476, 387, 526), (250, 620, 460, 670), (250, 550, 400, 600), "Anna Huber"),
    ],
    ids=[
        "first wider",
        "second wider",
        "line between",
        "line end",
        "next column",
        "before both",
        "line below",
        "below both lines",
    ],
)
def test_layout_of_a_scan_shows_the_gap(
    first: tuple[int, int, int, int],
    place: tuple[int, int, int, int],
    second: tuple[int, int, int, int],
    expected: str,
) -> None:
    words = (_word("Anna", *first), _word("Huber", *second))
    assert ocr_text_with_gaps(words, [fitz.Rect(place)]) == expected


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_layout_of_a_sideways_scan_shows_the_gap(turn: int) -> None:
    def box(left: int, right: int, top: int = 476) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = (round(value) for value in turned_back((left, top, right, top + 50), turn))
        return (x0 + 2000, y0 + 2000, x1 + 2000, y1 + 2000)

    words = (
        _word("Anna", *box(477, 614)),
        _word("Huber", *box(860, 1012)),
        OcrWord("zahlt", *box(477, 600, 550)[:2], 50, 50, (1, 1, 1, 2)),
    )
    assert ocr_text_with_gaps(words, [fitz.Rect(box(619, 856))]) == "Anna \0 Huber zahlt"
    assert ocr_text_with_gaps(words, [fitz.Rect(box(250, 470))]) == "Anna Huber zahlt"


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("parted", [True, False], ids=["masked between", "masked beside"])
def test_scan_with_the_parts_of_a_masked_value(tmp_path: Path, parted: bool, rotation: int) -> None:
    source, destination = tmp_path / "scan.pdf", tmp_path / "export.pdf"
    stream = BytesIO()
    Image.new("RGB", (300, 100), "white").save(stream, format="PNG")
    with fitz.open() as document:
        size = (100, 300) if rotation in (90, 270) else (300, 100)
        page = document.new_page(width=size[0], height=size[1])
        page.insert_image(page.rect, stream=stream.getvalue(), rotate=rotation)
        page.set_rotation(rotation)
        unrotated, turn = page.derotation_matrix, -rotation % 360
        document.save(source)
    boxes = {"0664": (20, 60, 50, 72), "1234567": (118, 60, 170, 72)}
    masked = {
        "0664 1234567": (20, 20, 90, 32),
        "Kronkraft": (54, 60, 114, 72) if parted else (174, 60, 234, 72),
    }

    class RemainingWordsOcr:
        def recognize(
            self, image: Image.Image, *, languages: tuple[str, ...]
        ) -> tuple[OcrWord, ...]:
            return tuple(_word(text, *box) for text, box in boxes.items())

    refused = pytest.raises(PdfVerificationError, match="weiterhin extrahierbar")
    with nullcontext() if parted else refused:
        export_redacted_pdf(
            source,
            destination,
            [
                PdfRedaction(
                    0, tuple(fitz.Rect(box) * unrotated), text, verify_source_text=False, turn=turn
                )
                for text, box in masked.items()
            ],
            text_layer=[
                PdfTextLayerWord(0, tuple(fitz.Rect(box) * unrotated), text, order, turn)
                for order, (text, box) in enumerate(boxes.items())
            ],
            ocr_backend=RemainingWordsOcr(),
            ocr_dpi=72,
        )
    assert destination.exists() is parted
