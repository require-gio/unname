"""Rewriting the content of a PDF page must not change how it looks."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import fitz
import pytest

from presidio_sidecar.pdf_content import (
    has_marks,
    in_points,
    place_lines,
    with_line_positions,
    without_marks,
)
from presidio_sidecar.pdf_text import page_words


def _page(content: str, *, rotation: int = 0) -> fitz.Page:
    document = fitz.open()
    page = document.new_page(width=420, height=300)
    for name in ("helv", "hebo"):
        page.insert_font(fontname=name)
    xref = document.get_new_xref()
    document.update_object(xref, "<<>>")
    document.update_stream(xref, content.encode("latin-1"))
    page.set_contents(xref)
    page.set_rotation(rotation)
    return page


def _lines(content: bytes) -> list[str]:
    return with_line_positions(content).decode("latin-1").splitlines()


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("40 250 Td (a) Tj", ["1 0 0 1 40 250 Tm", "(a) Tj"]),
        # Each step starts at the beginning of the line before.
        (
            "40 250 Td (a) Tj 5 -14 Td (b) Tj",
            ["1 0 0 1 40 250 Tm", "(a) Tj", "1 0 0 1 45 236 Tm", "(b) Tj"],
        ),
        # "TD" also sets the leading that "T*" uses.
        (
            "40 250 Td 0 -14 TD T* (c) Tj",
            ["1 0 0 1 40 250 Tm", "14 TL", "1 0 0 1 40 236 Tm", "1 0 0 1 40 222 Tm", "(c) Tj"],
        ),
        ("14 TL (a) '", ["14 TL", "1 0 0 1 0 -14 Tm", "(a) Tj"]),
        ('14 TL 2 1 (a) "', ["14 TL", "2 Tw 1 Tc", "1 0 0 1 0 -14 Tm", "(a) Tj"]),
        # A step follows the matrix of its line, here twice as large and turned.
        (
            "0 2 -2 0 100 50 Tm 3 -4 Td (a) Tj",
            ["0 2 -2 0 100 50 Tm", "0 2 -2 0 108 56 Tm", "(a) Tj"],
        ),
        (".5 -.25 Td", ["1 0 0 1 0.5 -0.25 Tm"]),
    ],
    ids=["first line", "next line", "TD", "quote", "double quote", "matrix", "short numbers"],
)
def test_every_line_gets_its_own_position(content: str, expected: list[str]) -> None:
    lines = _lines(b"BT " + content.encode() + b" ET")
    assert lines == ["BT", "1 0 0 1 0 0 Tm", *expected, "ET"]


def test_leading_belongs_to_the_graphics_state() -> None:
    lines = _lines(b"14 TL q 20 TL BT T* (a) Tj ET Q BT T* (b) Tj ET")
    assert [line for line in lines if line.endswith("Tm")] == [
        "1 0 0 1 0 0 Tm",
        "1 0 0 1 0 -20 Tm",
        "1 0 0 1 0 0 Tm",
        "1 0 0 1 0 -14 Tm",
    ]


@pytest.mark.parametrize(
    "content",
    [
        r"(a \) T* \( b) Tj",
        "(nested (T*) 1 0 Td) Tj",
        "(backslash at the end \\\\) Tj",
        "<542A> Tj",
        "[ (T*) -20 (Td) <27> ] TJ",
        "/T* gs",
        "/Span << /ActualText (T* ET) /Lang (de) >> BDC",
        "/GS#20Td gs",
        "[ 1 2 ] 0 d",
    ],
)
def test_what_only_looks_like_an_operator_stays(content: str) -> None:
    assert _lines(content.encode()) == [content]


def test_comments_are_left_out() -> None:
    assert _lines(b"% 5 5 Td (a) Tj\nq % T*\rQ") == ["q", "Q"]


def test_inline_image_is_copied_byte_by_byte() -> None:
    data = bytes(range(256)) + b" 1 0 Td (T* \nEIN Q "
    content = b"q BI /W 5 /H 7 /BPC 8 /CS /G ID " + data + b"\nEI Q"
    rewritten = with_line_positions(content)
    assert b"ID " + data + b"\nEI" in rewritten
    assert rewritten.endswith(b"\nQ")
    # A damaged file can end inside of the picture.
    assert with_line_positions(b"q BI /W 5 ID \x00\x01(") == b"q\nBI\n/W 5 ID \x00\x01("


@pytest.mark.parametrize("content", ["BT 5 Td ET", "BT 1 0 0 1 5 Tm ET", "TL"])
def test_position_without_its_numbers_is_an_error(content: str) -> None:
    with pytest.raises(ValueError, match="unvollstaendig"):
        with_line_positions(content.encode())


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_page_looks_the_same_with_line_positions(rotation: int) -> None:
    page = _page(
        "q 0.9 0 0.1 1 10 5 cm BT /helv 12 Tf 15 TL 40 250 Td (Erste \\(Zeile\\)) Tj "
        "T* 2 Ts (hoch) Tj 0 Ts 80 Tz ( schmal) Tj 100 Tz (vierte) ' 3 1 (weit) \" ET Q "
        "BT /hebo 9 Tf 0.7 0.7 -0.7 0.7 200 60 Tm (Schraeg) Tj 0 -12 TD (darunter) Tj "
        "T* (Ende) Tj ET",
        rotation=rotation,
    )
    words, pixels = page_words(page), page.get_pixmap(dpi=150)
    page = place_lines(page)
    assert [word.text for word in page_words(page)] == [word.text for word in words]
    assert page.get_pixmap(dpi=150).samples == pixels.samples
    content = page.read_contents().split()
    assert not {b"Td", b"TD", b"T*", b"'", b'"'} & set(content)


def test_forms_of_the_page_are_rewritten_as_well() -> None:
    with fitz.open() as inner, fitz.open() as document:
        page = _page("BT /helv 11 Tf 14 TL 40 250 Td (Erste) Tj T* (Zweite) Tj ET")
        inner.insert_pdf(page.parent)
        outer = document.new_page(width=420, height=300)
        outer.show_pdf_page(outer.rect, inner, 0)
        pixels = outer.get_pixmap().samples
        outer = place_lines(outer)
        forms = [document.xref_stream(item[0]) for item in outer.get_xobjects()]
        assert any(b"Tm" in form for form in forms)
        assert not any(b"T*" in form.split() for form in forms)
        assert outer.get_pixmap().samples == pixels


@pytest.mark.parametrize("rotation", [0, 90])
@pytest.mark.parametrize("crop", [None, (20, 30, 300, 200)])
def test_page_in_points_keeps_its_size_and_look(
    tmp_path: Path, rotation: int, crop: tuple[float, ...] | None
) -> None:
    page = _page("BT /helv 12 Tf 60 200 Td (Grosser Plan) Tj ET", rotation=rotation)
    if crop is not None:
        page.set_cropbox(fitz.Rect(crop))
    document, path = page.parent, tmp_path / "plan.pdf"
    document.xref_set_key(page.xref, "UserUnit", "1.5")
    document.save(path)
    with fitz.open(path) as document:
        page = document[0]
        before = (page.rect, page.rotation, [word[:4] for word in page.get_text("words")])
        pixels = page.get_pixmap(dpi=100)
        page = in_points(page)
        assert document.xref_get_key(page.xref, "UserUnit")[0] == "null"
        after = (page.rect, page.rotation, [word[:4] for word in page.get_text("words")])
        assert after[:2] == before[:2]
        assert after[2] == [pytest.approx(box, abs=0.01) for box in before[2]]
        assert page.get_pixmap(dpi=100).samples == pixels.samples


def test_page_without_a_unit_of_its_own_is_left_alone() -> None:
    page = _page("BT /helv 12 Tf 60 200 Td (Brief) Tj ET")
    content = page.read_contents()
    assert in_points(page) is page
    assert page.read_contents() == content


def _unmarked(content: str) -> str:
    """The content without marks. The layer ``/Off`` and the form ``/Fx9`` are hidden."""

    def mark(operands: Sequence[bytes]) -> tuple[bool, bytes | None]:
        text = operands[1] if operands[0] == b"/Span" else None
        return operands[0] == b"/OC" and operands[-1] == b"/Off", text

    result = without_marks(content.encode("latin-1"), mark, lambda name: name == b"/Fx9")
    return result.decode("latin-1").replace("\n", " ")


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("/P <</MCID 0>> BDC BT (a) Tj ET EMC", "BT (a) Tj ET"),
        ("/P BMC 0 0 9 9 re f EMC /P MP /P <</T(x)>> DP n", "0 0 9 9 re f n"),
        # The text of a mark replaces the letters of its glyphs, so the review shows it.
        ("/Span (Linz) BDC (Lnz) Tj EMC", "/Span <</ActualText (Linz)>> BDC (Lnz) Tj EMC"),
        ("/OC /On BDC (a) Tj EMC /OC /Off BDC (b) Tj EMC (c) Tj", "(a) Tj (c) Tj"),
        ("/OC /Off BDC /Span (b) BDC (b) Tj EMC (b) Tj EMC (c) Tj", "(c) Tj"),
        # Settings and positions of a hidden layer still count for what follows.
        (
            "/OC /Off BDC q 1 0 0 rg BT 1 0 0 1 5 5 Tm (b) Tj T* (b) ' ET Q EMC (c) Tj",
            "q 1 0 0 rg BT 1 0 0 1 5 5 Tm T* T* ET Q (c) Tj",
        ),
        # A hidden path must end, and it can cut off what follows.
        ("/OC /Off BDC 0 0 9 9 re W f 1 1 m S EMC 2 2 re f", "0 0 9 9 re W n 1 1 m n 2 2 re f"),
        ("/OC /Off BDC /Im1 Do /S1 sh BI /W 1 ID EMC EI EMC /Im1 Do", "/Im1 Do"),
        ("/Fx9 Do /Im1 Do", "/Im1 Do"),
        # Layers and marks that are not closed, or closed too often.
        ("EMC (a) Tj EMC /OC /Off BDC (b) Tj", "(a) Tj"),
        ("/Span (a) BDC (a) Tj", "/Span <</ActualText (a)>> BDC (a) Tj EMC"),
        # What a text says is not an operator.
        ("(/OC /Off BDC) Tj % BDC", "(/OC /Off BDC) Tj"),
        # Damaged: without what they need.
        ("BDC (a) Tj EMC Do", "(a) Tj Do"),
    ],
)
def test_marks_and_hidden_layers_are_left_out(content: str, expected: str) -> None:
    assert _unmarked(content) == expected


def test_only_content_with_marks_has_to_be_rewritten() -> None:
    for content in (b"/P <</MCID 0>>BDC (a)Tj EMC", b"/P BMC EMC", b"/P MP", b"/P<<>>DP"):
        assert has_marks(content)
    for content in (b"", b"BT (a)Tj ET", b"/EMCx 1 Tf", b"/Im1 Do"):
        assert not has_marks(content)
