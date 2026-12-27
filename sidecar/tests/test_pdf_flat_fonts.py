"""Type 3 fonts of payroll and bank printouts, whose letters are much lower than their size."""

from __future__ import annotations

import string

import fitz
import pytest

from presidio_sidecar.exporting import PdfRedaction, redact_pdf_page
from presidio_sidecar.pdf_text import page_characters, page_words
from presidio_sidecar.placement import page_styles

SIZE = 17.0
PITCH = 9.0
LINES = ("Personalnummer Eintritt", "Eva Muster", "Konfession Beitrag")
_DIGITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def _page(turn: int = 0) -> fitz.Page:
    """Three lines close to each other. All letters are bars from -8 to 33 % of the size."""

    document = fitz.open()
    page = document.new_page()
    glyph, font, contents = (document.get_new_xref() for _ in range(3))
    for xref in (glyph, font, contents):
        document.update_object(xref, "<<>>")
    document.update_stream(glyph, b"300 0 20 -80 280 330 d1 20 -80 260 410 re f", new=True)
    names = [*string.ascii_uppercase, *string.ascii_lowercase, *_DIGITS]
    codes = [ord(name) if len(name) == 1 else 48 + _DIGITS.index(name) for name in names]
    differences = " ".join(f"{code} /{name}" for code, name in zip(codes, names, strict=True))
    procedures = " ".join(f"/{name} {glyph} 0 R" for name in names)
    document.update_object(
        font,
        "<</Type/Font/Subtype/Type3/FontBBox[0 -80 300 330]/FontMatrix[0.001 0 0 0.001 0 0]"
        f"/CharProcs<<{procedures}>>/Encoding<</Type/Encoding/Differences[{differences}]>>"
        f"/FirstChar 32/LastChar 122/Widths[{' '.join(['300'] * 91)}]/Resources<<>>>>",
    )
    matrix = {0: "1 0 0 1 72 {}", 90: "0 -1 1 0 {} 700"}[turn]
    content = "".join(
        f"BT /F0 {SIZE} Tf {matrix.format(700 - PITCH * row if turn == 0 else 300 - PITCH * row)}"
        f" Tm ({line}) Tj ET\n"
        for row, line in enumerate(LINES)
    )
    document.update_stream(contents, content.encode(), new=True)
    document.xref_set_key(page.xref, "Resources", f"<</Font<</F0 {font} 0 R>>>>")
    document.xref_set_key(page.xref, "Contents", f"{contents} 0 R")
    return document.load_page(0)


@pytest.mark.parametrize("turn", [0, 90])
def test_boxes_are_as_low_as_the_letters(turn: int) -> None:
    page = _page(turn)
    across = 1 if turn == 0 else 0
    words = page_words(page)

    assert " ".join(word.text for word in words) == " ".join(LINES)
    for box, origin in [(char.box, char.origin) for char in page_characters(page)]:
        # The letters reach from 33 % above to 8 % below the baseline, on either side of it.
        low, high = box[across], box[across + 2]
        assert high - low < PITCH
        assert low <= origin[across] - 0.08 * SIZE
        assert high >= origin[across] + 0.08 * SIZE
    assert all(word.box[across + 2] - word.box[across] < PITCH for word in words)
    assert {round(style.size, 1) for style in page_styles(page)} == {round(0.41 * SIZE, 1)}


def test_a_replacement_leaves_the_lines_above_and_below_alone() -> None:
    page = _page()
    first, last = (word for word in page_words(page) if word.text in LINES[1].split())
    rect = (first.x0, first.y0, last.x1, last.y1)
    colors = {"fill": (1.0, 1.0, 1.0), "text_color": (0.0, 0.0, 0.0)}

    redact_pdf_page(page, [PdfRedaction(0, rect, LINES[1], "[Name A]", font_size=9, **colors)])

    text = " ".join(page.get_text().split())
    assert LINES[0] in text and LINES[2] in text and "[Name A]" in text
    assert "Eva" not in text
    (code,) = (word for word in page_words(page) if word.text == "[Name")
    assert code.y1 - code.y0 < PITCH
