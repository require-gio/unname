"""Replacements stand between the other texts, not behind the last line of the page."""

from __future__ import annotations

from collections.abc import Callable

import fitz
import pytest

from presidio_sidecar.exporting import PdfRedaction, redact_pdf_page

LINES = ("Von: Sergej Huber, Linz bestellt", "IBAN: AT61 1904 3002", "Danke und bis bald")


def _plain(page: fitz.Page) -> None:
    page.insert_text((72, 100), LINES, fontsize=11)


def _table(page: fitz.Page) -> None:
    """Each text in a cell of its own, with a background and a clip, like from Word."""

    content = b""
    for row, line in enumerate(LINES):
        y = 740 - 20 * row
        content += b"q 0.9 g 70 %d 300 18 re f Q\n" % (y - 5)
        content += b"q 70 %d 300 18 re W n BT /helv 11 Tf 1 0 0 1 72 %d Tm (%b) Tj ET Q\n" % (
            y - 5,
            y,
            line.encode(),
        )
    page.insert_font(fontname="helv")
    xref = page.parent.get_new_xref()
    page.parent.update_object(xref, "<<>>")
    page.parent.update_stream(xref, content, new=True)
    page.parent.xref_set_key(page.xref, "Contents", f"{xref} 0 R")


def _turned(page: fitz.Page) -> None:
    _plain(page)
    page.set_rotation(90)


def _redacted(draw: Callable[[fitz.Page], None], *, in_order: bool) -> fitz.Page:
    document = fitz.open()
    draw(document.new_page())
    page = document.load_page(0)
    rotation = page.rotation
    items = []
    for order, (text, code) in enumerate(
        (("Sergej Huber", "[Name A]"), ("AT61 1904 3002", "[IBAN A]"))
    ):
        page.set_rotation(0)
        (rect,) = page.search_for(text)
        page.set_rotation(rotation)
        items.append(
            PdfRedaction(
                0,
                tuple(rect),
                text,
                code,
                fill=(1, 1, 1),
                text_color=(0, 0, 0),
                font_size=9,
                order=order,
            )
        )
    redact_pdf_page(page, items, in_order=in_order)
    return page


@pytest.mark.parametrize("draw", [_plain, _table, _turned])
def test_a_replacement_stands_where_the_original_was(draw: Callable[[fitz.Page], None]) -> None:
    page = _redacted(draw, in_order=True)
    text = " ".join(page.get_text().split())
    assert text == "Von: [Name A] , Linz bestellt IBAN: [IBAN A] Danke und bis bald"


@pytest.mark.parametrize("draw", [_plain, _table, _turned])
def test_the_page_looks_the_same_in_any_order(draw: Callable[[fitz.Page], None]) -> None:
    pictures = [_redacted(draw, in_order=order).get_pixmap() for order in (True, False)]
    difference = max(abs(a - b) for a, b in zip(*(p.samples for p in pictures), strict=True))
    assert difference <= 48
