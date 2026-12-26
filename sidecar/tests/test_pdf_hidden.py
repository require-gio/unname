"""Nothing stays in a saved PDF that only a program can find.

The review shows the pages of a PDF, but the file contains more. The saved copy keeps only what
is needed to show its pages, and the bookmarks that repeat text of the document.
"""

from __future__ import annotations

import base64
import io
import zlib
from collections.abc import Callable
from pathlib import Path

import fitz
import pytest
from PIL import Image

from presidio_sidecar import exporting
from presidio_sidecar.pdf_hidden import Bookmark, hidden_texts, write_bookmarks
from presidio_sidecar.pdf_jpeg import without_inline_notes, without_notes
from presidio_sidecar.pdf_text import page_words
from test_pdf_unseen import MASKED, SECRET, Change, _add, _resource
from test_protected_pdf import (
    CODE,
    NAME,
    VALUE,
    _difference,
    _everything_in,
    _export,
    _pdf,
    _words,
)

OTHER_CODE = CODE.replace("0>>", "1>>")
WORD = "BT /helv 9 Tf 40 200 Td (Wien) Tj ET\n"
TEXT = f"({VALUE} {SECRET})"
XML = f"<x:xmpmeta xmlns:x='adobe:ns:meta/'>{VALUE} {SECRET}</x:xmpmeta>".encode()
Source = str | Callable[[fitz.Document], str]


def _object(source: str, stream: bytes | None = None) -> Callable[[fitz.Document], str]:
    return lambda document: f"{_add(document, source, stream)} 0 R"


def _key(of: str, key: str, value: Source) -> Change:
    """Sets a key of the catalog, the first page, or the list of all pages."""

    def change(document: fitz.Document) -> None:
        page = document[0].xref
        xref = {
            "catalog": document.pdf_catalog(),
            "page": page,
            "pages": int(document.xref_get_key(page, "Parent")[1].split()[0]),
        }[of]
        document.xref_set_key(xref, key, value if isinstance(value, str) else value(document))

    return change


def _tags(document: fitz.Document) -> None:
    root = _add(document, "<</Type/StructTreeRoot>>")
    figure = _add(
        document,
        f"<</Type/StructElem/S/Figure/P {root} 0 R/Alt{TEXT}/ActualText{TEXT}/T{TEXT}/E{TEXT}>>",
    )
    document.xref_set_key(root, "K", f"{figure} 0 R")
    document.xref_set_key(document.pdf_catalog(), "StructTreeRoot", f"{root} 0 R")
    document.xref_set_key(document.pdf_catalog(), "MarkInfo", "<</Marked true>>")


def _inherited(document: fitz.Document) -> str:
    """Resources that all pages share, with a form that none of them uses."""

    form = f"BT /helv 9 Tf 40 150 Td {TEXT} Tj ET".encode()
    xref = _add(document, "<</Type/XObject/Subtype/Form/BBox[0 0 420 300]>>", form)
    return f"<</XObject<</Fx9 {xref} 0 R>>>>"


def _form(key: str, value: Source) -> Change:
    def change(document: fitz.Document) -> None:
        source = "<</Type/XObject/Subtype/Form/BBox[0 0 420 300]>>"
        xref = _add(document, source, b"0 0 1 rg 300 20 40 40 re f")
        document.xref_set_key(xref, key, value if isinstance(value, str) else value(document))
        _resource(document, "XObject", "Im1", xref)

    return change


def _image(key: str, value: Source) -> Change:
    def change(document: fitz.Document) -> None:
        source = (
            "<</Type/XObject/Subtype/Image/Width 2/Height 2/ColorSpace/DeviceGray"
            "/BitsPerComponent 8>>"
        )
        xref = _add(document, source, b"\x10\x60\xa0\xf0")
        document.xref_set_key(xref, key, value if isinstance(value, str) else value(document))
        _resource(document, "XObject", "Im1", xref)

    return change


METADATA = _object("<</Type/Metadata/Subtype/XML>>", XML)
SCRIPT = f"<</S/JavaScript/JS{TEXT}>>"
FILE = f"<</Type/Filespec/F{TEXT}/Desc{TEXT}>>"
#: Places of a file that no page shows.
PLACES: dict[str, Change] = {
    "tags for screen readers": _tags,
    "labels of the pages": _key("catalog", "PageLabels", f"<</Nums[0<</P{TEXT}/S/D>>]>>"),
    "targets": _key("catalog", "Dests", f"<</{VALUE.replace(' ', '#20')}#20{SECRET}[0/Fit]>>"),
    "names of targets": _key("catalog", "Names", f"<</Dests<</Names[{TEXT}[0/Fit]]>>>>"),
    "scripts": _key("catalog", "Names", f"<</JavaScript<</Names[{TEXT}{SCRIPT}]>>>>"),
    "first action": _key("catalog", "OpenAction", SCRIPT),
    "last action": _key("catalog", "AA", f"<</WC{SCRIPT}>>"),
    "address": _key("catalog", "URI", f"<</Base{TEXT}>>"),
    "data of a program": _key("catalog", "PieceInfo", f"<</App<</Private{TEXT}>>>>"),
    "unknown entry": _key("catalog", "Kunde", TEXT),
    "language": _key("catalog", "Lang", TEXT),
    "articles": _key("catalog", "Threads", _object(f"[<</Type/Thread/I<</Title{TEXT}>>>>]")),
    "columns of a portfolio": _key("catalog", "Collection", f"<</Schema<</F<</N{TEXT}>>>>>>"),
    "colors for print": _key(
        "catalog", "OutputIntents", f"[<</S/GTS_PDFX/OutputConditionIdentifier{TEXT}>>]"
    ),
    "parts of a mailing": _key(
        "catalog", "DPartRoot", f"<</DPartRootNode<</DPM<</Kunde{TEXT}>>>>>>"
    ),
    "linked files": _key("catalog", "AF", f"[{FILE}]"),
    "settings of the viewer": _key("catalog", "ViewerPreferences", f"<</Kunde{TEXT}>>"),
    "page: data of a program": _key("page", "PieceInfo", f"<</App<</Private{TEXT}>>>>"),
    "page: metadata": _key("page", "Metadata", METADATA),
    "page: action": _key("page", "AA", f"<</O{SCRIPT}>>"),
    "page: map": _key("page", "VP", f"[<</Type/Viewport/BBox[0 0 9 9]/Name{TEXT}>>]"),
    "page: linked files": _key("page", "AF", f"[{FILE}]"),
    "page: unknown entry": _key("page", "Kunde", TEXT),
    "all pages: unknown entry": _key("pages", "Kunde", TEXT),
    "all pages: resources": _key("pages", "Resources", _inherited),
    "form: data of a program": _form("PieceInfo", f"<</App<</Private{TEXT}>>>>"),
    "form: metadata": _form("Metadata", METADATA),
    "form: unknown entry": _form("Kunde", TEXT),
    "image: metadata": _image("Metadata", METADATA),
    "image: file for print": _image("OPI", f"<</2.0<</F{TEXT}>>>>"),
    "image: unknown entry": _image("Kunde", f"[1<</Name{TEXT}>>]"),
}


@pytest.mark.parametrize("place", PLACES)
def test_text_around_the_pages_does_not_stay(tmp_path: Path, place: str) -> None:
    drawn = "q 40 0 0 40 300 100 cm /Im1 Do Q " if ":" in place else ""
    source = _pdf(tmp_path / "source.pdf", NAME + WORD + drawn, change=PLACES[place])
    assert SECRET.encode() in _everything_in(source)
    result = _export(source)
    assert result.verification.picture_pages == 0
    assert SECRET.encode() not in _everything_in(result.path)
    assert b"Meier" not in _everything_in(result.path)
    assert "Wien" in _words(result.path)
    assert _difference(source, result.path, MASKED) < 20


def test_what_shows_the_pages_stays(tmp_path: Path) -> None:
    def change(document: fitz.Document) -> None:
        catalog = document.pdf_catalog()
        profile = _add(document, "<</N 4>>", b"colors")
        for key, value in {
            "Lang": "(de-DE)",
            "PageLayout": "/TwoColumnLeft",
            "ViewerPreferences": "<</Direction/L2R/NumCopies 2>>",
            "PageLabels": "<</Nums[0<</S/r>>]>>",
            "OutputIntents": f"[<</S/GTS_PDFX/DestOutputProfile {profile} 0 R>>]",
        }.items():
            document.xref_set_key(catalog, key, value)
        document.xref_set_key(document[0].xref, "Rotate", "null")
        parent = int(document.xref_get_key(document[0].xref, "Parent")[1].split()[0])
        document.xref_set_key(parent, "Rotate", "90")

    result = _export(_pdf(tmp_path / "source.pdf", NAME + WORD, change=change))
    with fitz.open(result.path) as saved:
        catalog = saved.pdf_catalog()
        assert saved.xref_get_key(catalog, "Lang") == ("string", "de-DE")
        assert saved.pagelayout == "TwoColumnLeft"
        assert saved.xref_get_key(catalog, "ViewerPreferences/NumCopies") == ("int", "2")
        assert saved[0].get_label() == "i"
        assert saved.xref_get_key(catalog, "OutputIntents")[0] != "null"
        assert saved[0].rotation == 90


def test_the_colors_of_a_palette_are_no_text(tmp_path: Path) -> None:
    def change(document: fitz.Document) -> None:
        source = (
            "<</Type/XObject/Subtype/Image/Width 2/Height 2/BitsPerComponent 8"
            "/ColorSpace[/Indexed/DeviceRGB 3(\\377\\000\\000Hans Meier)]>>"
        )
        _resource(document, "XObject", "Im1", _add(document, source, b"\x00\x01\x02\x03"))

    drawn = "q 40 0 0 40 300 100 cm /Im1 Do Q "
    source = _pdf(tmp_path / "source.pdf", NAME + drawn, change=change)
    result = _export(source)
    assert result.verification.picture_pages == 0
    assert _difference(source, result.path, MASKED) < 20


def test_the_letters_of_a_font_raise_no_false_alarm(tmp_path: Path) -> None:
    def change(document: fitz.Document) -> None:
        font = document.get_page_fonts(0)[0][0]
        letters = _add(document, "<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>")
        document.xref_set_key(font, "CIDSystemInfo", f"{letters} 0 R")

    content = "BT /helv 11 Tf 40 250 Td (Adobe) Tj ET " + WORD
    source = _pdf(tmp_path / "source.pdf", content, change=change)
    assert _export(source, ("Adobe",)).verification.picture_pages == 0


# -- Pictures from a camera ------------------------------------------------------------


def _photo(kind: str = "JPEG", **options: object) -> bytes:
    data = io.BytesIO()
    picture = Image.effect_noise((60, 40), 50).convert("RGB")
    if kind == "JPEG":
        notes = Image.Exif()
        notes[270] = notes[315] = f"{VALUE} {SECRET}"
        # A viewer for photos would turn the picture. A PDF never does.
        notes[274] = 6
        options |= {"exif": notes, "comment": SECRET.encode()}
    picture.save(data, kind, **options)
    return data.getvalue()


def _box(kind: bytes, content: bytes) -> bytes:
    return (len(content) + 8).to_bytes(4) + kind + content


@pytest.mark.parametrize(
    ("photo", "filters"),
    [
        (_photo(quality=90) + SECRET.encode(), "/DCTDecode"),
        (b"\r\n" + _photo(quality=90), "/DCTDecode"),
        (zlib.compress(_photo(quality=90)), "[/FlateDecode/DCTDecode]"),
        (zlib.compress(_photo(quality=90))[:-4] + b"sums", "[/FlateDecode/DCTDecode]"),
        (base64.a85encode(_photo(quality=90)) + b"~>", "[/ASCII85Decode/DCTDecode]"),
        (_photo("JPEG2000") + _box(b"xml ", XML) + _box(b"uuid", XML), "/JPXDecode"),
        (zlib.compress(_photo("JPEG2000") + _box(b"xml ", XML)), "[/FlateDecode/JPXDecode]"),
    ],
    ids=[
        "JPEG",
        "line break before",
        "compressed again",
        "with a wrong checksum",
        "as letters",
        "JPEG 2000",
        "JPEG 2000, again",
    ],
)
def test_the_notes_of_a_camera_are_removed(tmp_path: Path, photo: bytes, filters: str) -> None:
    def change(document: fitz.Document) -> None:
        source = (
            "<</Type/XObject/Subtype/Image/Width 60/Height 40/ColorSpace/DeviceRGB"
            "/BitsPerComponent 8>>"
        )
        xref = _add(document, source)
        document.update_stream(xref, photo, new=True, compress=False)
        document.xref_set_key(xref, "Filter", filters)
        _resource(document, "XObject", "Im1", xref)

    drawn = "q 120 0 0 80 200 100 cm /Im1 Do Q "
    source = _pdf(tmp_path / "source.pdf", NAME + drawn, change=change)
    result = _export(source)
    assert result.verification.picture_pages == 0
    with fitz.open(result.path) as saved:
        picture = saved[0].get_images()[0][0]
        kept = saved.xref_stream_raw(picture)
        # Not compressed once more, so the notes would be readable.
        assert saved.xref_get_key(picture, "Filter")[1] in ("/DCTDecode", "/JPXDecode")
    for note in (SECRET.encode(), b"Exif", b"xmpmeta"):
        assert note not in kept
    # Not a single pixel changes.
    assert _difference(source, result.path, MASKED) == 0


@pytest.mark.parametrize(
    "options",
    [{}, {"progressive": True}, {"restart_marker_blocks": 3}, {"optimize": True, "quality": 100}],
)
def test_only_the_notes_of_a_jpeg_are_removed(options: dict[str, object]) -> None:
    photo = _photo(icc_profile=b"colors " * 20, **options)
    start, end = photo.index(b"\xff\xe1"), photo.index(b"\xff\xdb")
    for data in (
        photo + SECRET.encode(),
        # Filling, which is allowed, and something unknown, which decoders skip.
        photo[:start] + b"\xff\xff" + photo[start:end] + b"\0?" + photo[end:],
    ):
        kept = without_notes(data)
        assert SECRET.encode() not in kept and b"Exif" not in kept
        before, after = (Image.open(io.BytesIO(picture)) for picture in (photo, kept))
        assert before.tobytes() == after.tobytes()
        assert after.info["icc_profile"] == b"colors " * 20
    # Without an end mark, the pixels go up to the end.
    assert without_notes(photo[:-2]) == kept[:-2]


def test_the_notes_of_a_picture_in_the_content_are_removed(tmp_path: Path) -> None:
    photos = [_photo(quality=quality) for quality in (90, 60)]
    drawn = "".join(
        f"q 60 0 0 40 {x} 100 cm BI /W 60 /H 40 /BPC 8 /CS /RGB /F [/AHx /DCT] "
        f"ID {photo.hex()}> EI Q "
        for x, photo in zip((200, 300), photos, strict=True)
    )
    source = _pdf(tmp_path / "source.pdf", NAME + drawn + WORD)
    result = _export(source)
    assert result.verification.picture_pages == 0
    with fitz.open(result.path) as saved:
        content = saved[0].read_contents()
    # MuPDF sometimes leaves out the end mark, which has two bytes.
    assert all(without_notes(photo)[:-2] in content for photo in photos)
    assert SECRET.encode() not in content and b"Exif" not in content
    assert _difference(source, result.path, MASKED) == 0


def test_only_the_notes_in_the_content_are_removed() -> None:
    content = b"q BI /W 60/F/DCT ID %b EI Q (\xff\xe1\0\x05) Tj "
    # MuPDF sometimes leaves out the end mark or the second half of it.
    for photo in (_photo(), _photo()[:-1], _photo()[:-2]):
        assert without_inline_notes(content % photo * 2) == content % without_notes(photo) * 2
    # The last one is damaged, so nothing tells where its notes end.
    for kept in (b"", b"(/DCT ID) Tj", _photo(), content % _photo()[:40]):
        assert without_inline_notes(kept) == kept


def test_a_picture_that_cannot_be_unpacked_is_emptied(tmp_path: Path) -> None:
    def change(document: fitz.Document) -> None:
        source = "<</Subtype/Image/Width 60/Height 40/ColorSpace/DeviceRGB/BitsPerComponent 8>>"
        xref = _add(document, source)
        document.update_stream(xref, b"??" + zlib.compress(_photo()), new=True, compress=False)
        document.xref_set_key(xref, "Filter", "[/FlateDecode/DCTDecode]")
        _resource(document, "XObject", "Im1", xref)

    source = _pdf(tmp_path / "source.pdf", NAME + "q 60 0 0 40 9 9 cm /Im1 Do Q ", change=change)
    result = _export(source)
    assert result.verification.picture_pages == 0
    with fitz.open(result.path) as saved:
        assert saved.xref_stream_raw(saved[0].get_images()[0][0]) == b""


def test_a_damaged_jpeg_stays_as_far_as_it_can_be_shown() -> None:
    for data in (b"", b"\xff\xd8", b"\xff\xd8broken"):
        assert data.startswith(without_notes(data))
    # MuPDF does not show such a file, but some browsers look for the picture in it.
    assert without_notes(b"no picture" + _photo()) == b""


# -- Layers and marks ------------------------------------------------------------------


def _layers(*names: str, off: tuple[str, ...] = (), also: Change | None = None) -> Change:
    """Adds layers that the content can use by their names."""

    def change(document: fitz.Document) -> None:
        layers = {}
        for name in names:
            layers[name] = _add(document, f"<</Type/OCG/Name({name} {SECRET})>>")
            _resource(document, "Properties", name, layers[name])
        everything = " ".join(f"{xref} 0 R" for xref in layers.values())
        hidden = " ".join(f"{layers[name]} 0 R" for name in off)
        document.xref_set_key(
            document.pdf_catalog(),
            "OCProperties",
            f"<</OCGs[{everything}]/D<</Name{TEXT}/Order[{everything}]/OFF[{hidden}]>>>>",
        )
        if also:
            also(document)

    return change


def _hidden_object(source: str, stream: bytes) -> Change:
    """A form or an image that belongs to the layer that was added last."""

    def change(document: fitz.Document) -> None:
        layer = document.xref_length() - 1
        xref = _add(document, f"<</Type/XObject{source}/OC {layer} 0 R>>", stream)
        _resource(document, "XObject", "Im1", xref)

    return change


def _text(text: str, y: int = 180, x: int = 40) -> str:
    return f"BT /helv 9 Tf {x} {y} Td ({text}) Tj ET "


@pytest.mark.parametrize(
    ("content", "change", "words"),
    [
        (
            f"/OC /En BDC {_text(SECRET)}EMC /OC /De BDC {_text('Graz')}EMC",
            _layers("De", "En", off=("En",)),
            ["Wien", "Graz"],
        ),
        (
            f"/OC /De BDC {_text('Graz')}/OC /En BDC {_text(SECRET, x=90)}EMC "
            f"{_text('Linz', x=140)}EMC",
            _layers("De", "En", off=("En",)),
            ["Wien", "Graz", "Linz"],
        ),
        # What a hidden layer sets still counts for everything after it.
        (
            f"/OC /En BDC 1 0 0 rg 0 0 1 RG 3 w {_text(SECRET)}40 100 60 20 re B EMC "
            "200 100 60 20 re B",
            _layers("En", off=("En",)),
            ["Wien"],
        ),
        # MuPDF shows a layer that is not closed as soon as it changes the page.
        (f"/OC /En BDC {_text(SECRET)}", _layers("En", off=("En",)), ["Wien"]),
        (f"EMC {_text('Graz')}/P BMC EMC EMC", _layers("En"), ["Wien", "Graz"]),
        (
            "q /Im1 Do Q",
            _layers(
                "En",
                off=("En",),
                also=_hidden_object(
                    "/Subtype/Form/BBox[0 0 420 300]", f"% {SECRET}\n0 0 99 99 re f".encode()
                ),
            ),
            ["Wien"],
        ),
        (
            "q 80 0 0 40 200 100 cm /Im1 Do Q",
            _layers(
                "En",
                off=("En",),
                also=_hidden_object(
                    "/Subtype/Image/Width 6/Height 1/ColorSpace/DeviceGray/BitsPerComponent 8",
                    SECRET.encode(),
                ),
            ),
            ["Wien"],
        ),
    ],
    ids=["languages", "nested", "settings", "not closed", "not opened", "form", "image"],
)
def test_hidden_layers_do_not_stay(
    tmp_path: Path, content: str, change: Change, words: list[str]
) -> None:
    source = _pdf(tmp_path / "source.pdf", NAME + WORD + content, change=change)
    result = _export(source)
    assert result.verification.picture_pages == 0
    assert SECRET.encode() not in _everything_in(result.path)
    assert set(_words(result.path)) == {CODE, *words}
    assert _difference(source, result.path, MASKED) < 20
    with fitz.open(result.path) as saved:
        assert not saved.get_ocgs()


def test_hidden_text_in_the_middle_of_a_line_does_not_move_the_rest(tmp_path: Path) -> None:
    line = f"BT /helv 9 Tf 40 180 Td (Graz ) Tj /OC /En BDC ({SECRET} ) Tj EMC (Linz) Tj ET"
    source = _pdf(tmp_path / "source.pdf", NAME + line, change=_layers("En", off=("En",)))
    result = _export(source)
    assert SECRET.encode() not in _everything_in(result.path)
    with fitz.open(source) as before, fitz.open(result.path) as after:
        places = [
            next(word.x0 for word in page_words(document[0]) if word.text == "Linz")
            for document in (before, after)
        ]
    assert places[0] == pytest.approx(places[1], abs=1)


def test_marks_in_the_content_only_keep_the_text_that_the_review_shows(tmp_path: Path) -> None:
    def properties(document: fitz.Document) -> None:
        source = f"<</ActualText<FEFF004C0069006E007A>/Title{TEXT}/Metadata {{}}>>"
        xref = _add(document, source.format(METADATA(document)))
        _resource(document, "Properties", "MC0", xref)

    content = (
        f"/Artifact <</Type/Pagination/Contents{TEXT}>> BDC {_text('Graz')}EMC "
        f"/Kunde <</T{TEXT}>> DP /P <</MCID 3/E{TEXT}>> BDC {_text('Bonn', x=90)}EMC "
        # The glyphs of these words have other letters.
        f"/Span /MC0 BDC {_text('Lnz', x=140)}EMC "
        f"/Span <</MCID 4/ActualText(Köln)>> BDC {_text('K~ln', x=190)}EMC"
    )
    source = _pdf(tmp_path / "source.pdf", NAME + WORD + content, change=properties)
    result = _export(source)
    assert result.verification.picture_pages == 0
    assert SECRET.encode() not in _everything_in(result.path)
    assert sorted(_words(result.path)) == sorted([CODE, *_words(source)[2:]])
    assert {"Li", "nz", "Köl"} <= set(_words(result.path))
    assert _difference(source, result.path, MASKED) < 20


# -- Bookmarks -------------------------------------------------------------------------

CHAPTERS = (
    NAME + "BT /helv 11 Tf 40 200 Td (1. Vertragsparteien) Tj ET",
    "BT /helv 11 Tf 40 200 Td (2. Mietgegenstand) Tj 0 -40 Td (Anlage zu Hans Meier) Tj ET",
    "BT /helv 11 Tf 40 200 Td (3. Kaution) Tj ET",
)


def _bookmarks(*entries: tuple[int, str, str], change: Change | None = None) -> Change:
    """Adds bookmarks with these levels and titles. ``{}`` in their target is the third page."""

    def add(document: fitz.Document) -> None:
        if change:
            change(document)
        document.set_toc([[level, title, 1] for level, title, _target in entries])
        for (*_row, item), (_level, _title, target) in zip(
            document.get_toc(simple=False), entries, strict=True
        ):
            document.xref_set_key(item["xref"], "A", "null")
            key, _space, value = target.partition(" ")
            value = value.replace("{}", f"{document.page_xref(2)} 0 R")
            document.xref_set_key(item["xref"], key, value)

    return add


def _saved_bookmarks(path: Path) -> list[tuple[int, str, int, str]]:
    with fitz.open(path) as document:
        found = []
        for level, title, page, target in document.get_toc(simple=False):
            view = document.xref_get_key(target["xref"], "Dest")[1]
            found.append((level, title, page, view.split(" R", 1)[1].strip(" ]")))
        return found


def test_bookmarks_stay_if_the_document_contains_their_text(tmp_path: Path) -> None:
    def names(document: fitz.Document) -> str:
        target = f"[{document.page_xref(2)} 0 R/FitR 1 2 30 40]"
        return f"<</Dests<</Names[(Kapitel 3)<</D{target}>>]>>>>"

    change = _bookmarks(
        (1, "1. Vertragsparteien", "Dest [{} /XYZ 40 211.5 0]"),
        (2, f"Kündigung {SECRET}", "Dest [{} /Fit]"),
        (3, "Anlage zu Hans Meier", "Dest [{} /XYZ null 170 null]"),
        (2, "Hans Meier", "A <</S/GoTo/D[{} /FitH 180]>>"),
        (1, "Kaution", "Dest (Kapitel 3)"),
        (1, "Mietgegenstand", f"A <</S/URI/URI{TEXT}>>"),
        change=_key("catalog", "Names", names),
    )
    source = _pdf(tmp_path / "source.pdf", *CHAPTERS, change=change)
    result = _export(source, ("Hans Meier", "Anlage"))
    assert result.verification.picture_pages == 0
    assert _saved_bookmarks(result.path) == [
        (1, "1. Vertragsparteien", 3, "/XYZ 40 211.5 0"),
        # The bookmark above it is gone, and this one is masked as on its page.
        (2, f"{OTHER_CODE} zu {CODE}", 3, "/XYZ null 170 null"),
        (2, CODE, 3, "/FitH 180"),
        (1, "Kaution", 3, "/FitR 1 2 30 40"),
    ]
    assert SECRET.encode() not in _everything_in(result.path)
    assert b"Meier" not in _everything_in(result.path)


@pytest.mark.parametrize("box", [None, "[30 20 400 280]"])
def test_bookmarks_keep_their_look_and_place(tmp_path: Path, box: str | None) -> None:
    def change(document: fitz.Document) -> None:
        _bookmarks(
            (1, "Vertragsparteien", "Dest [{} /XYZ 40 211.5 1.5]"),
            (2, "Mietgegenstand", "Dest [{} /FitBH 200]"),
            (1, "Kaution", "Dest [{} /FitV 40]"),
            (2, "Anlage", "Dest [{} /Unknown 40]"),
        )(document)
        first, _second, third, _last = (item[3]["xref"] for item in document.get_toc(simple=False))
        document.xref_set_key(third, "Count", "1")
        for key, value in (("Count", "-1"), ("C", "[1 0 0]"), ("F", "3")):
            document.xref_set_key(first, key, value)
        document.set_pagemode("UseOutlines")
        for page in document:
            if box:
                document.xref_set_key(page.xref, "CropBox", box)

    result = _export(_pdf(tmp_path / "source.pdf", *CHAPTERS, change=change))
    assert [view for *_title, view in _saved_bookmarks(result.path)] == [
        "/XYZ 40 211.5 1.5",
        "/FitBH 200",
        "/FitV 40",
        "/Fit",
    ]
    with fitz.open(result.path) as saved:
        assert saved.pagemode == "UseOutlines"
        first, _second, third, _last = (item[3] for item in saved.get_toc(simple=False))
        assert (first["color"], first["bold"], first["italic"]) == ((1, 0, 0), True, True)
        assert saved.xref_get_key(first["xref"], "Count") == ("int", "-1")
        assert saved.xref_get_key(third["xref"], "Count") == ("int", "1")


def test_a_list_without_bookmarks_does_not_open(tmp_path: Path) -> None:
    def change(document: fitz.Document) -> None:
        _bookmarks((1, SECRET, "Dest [{} /Fit]"))(document)
        document.set_pagemode("UseOutlines")

    result = _export(_pdf(tmp_path / "source.pdf", *CHAPTERS, change=change))
    with fitz.open(result.path) as saved:
        assert saved.get_toc() == []
        assert saved.pagemode == "UseNone"
    assert SECRET.encode() not in _everything_in(result.path)


@pytest.mark.parametrize(
    "value",
    ["(broken)", "<</First 99999 0 R>>", "<</First 1 0 R/Last 1 0 R/Count 7>>", "[1 2 3]"],
)
def test_a_damaged_list_of_bookmarks_does_not_prevent_saving(tmp_path: Path, value: str) -> None:
    source = _pdf(tmp_path / "source.pdf", *CHAPTERS, change=_key("catalog", "Outlines", value))
    result = _export(source)
    assert result.verification.picture_pages == 0
    assert _saved_bookmarks(result.path) == []


def test_half_an_emoji_in_a_bookmark_does_not_prevent_saving(tmp_path: Path) -> None:
    # Some programs cut long titles off after a fixed number of characters.
    title = "Kaution".encode("utf-16-be").hex() + "D83D"
    change = _bookmarks((1, "Kaution", "Dest [{} /Fit]"))

    def cut(document: fitz.Document) -> None:
        change(document)
        xref = document.get_toc(simple=False)[0][3]["xref"]
        document.xref_set_key(xref, "Title", f"<FEFF{title}>")

    result = _export(_pdf(tmp_path / "source.pdf", *CHAPTERS, change=cut))
    assert result.verification.picture_pages == 0
    assert [title for _level, title, *_place in _saved_bookmarks(result.path)] == ["Kaution"]


def test_bookmarks_that_cannot_be_saved_are_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    change = _bookmarks((1, "Kaution", "Dest [{} /Fit]"))
    source = _pdf(tmp_path / "source.pdf", *CHAPTERS, change=change)
    real = fitz.Document.set_toc

    def fail(document: fitz.Document, *arguments: object) -> None:
        real(document, *arguments)
        # At this point, the list is in the document already.
        raise ValueError("not possible")

    monkeypatch.setattr(fitz.Document, "set_toc", fail)
    result = _export(source)
    assert result.verification.picture_pages == 0
    assert _saved_bookmarks(result.path) == []


def test_bookmarks_can_have_any_characters() -> None:
    titles = ["Über „Meier & Söhne“ – 5 € (netto)", "Résumé \\ [1]", "日本語 😀", "a\tb"]
    bookmarks = [Bookmark(1, title, 1, "/Fit", {}, False) for title in titles]
    document = fitz.open()
    document.new_page()
    write_bookmarks(document, bookmarks)
    with fitz.open(stream=document.tobytes(garbage=4, clean=True)) as saved:
        assert [title for _level, title, _page in saved.get_toc()] == titles
        assert set(titles) <= set(hidden_texts(saved))


def test_bookmarks_stay_if_all_pages_are_pictures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_page: fitz.Page) -> None:
        raise ValueError("not possible")

    monkeypatch.setattr(exporting, "remove_unseen_content", fail)
    change = _bookmarks((1, "Kaution", "Dest [{} /XYZ 40 200 0]"), (1, SECRET, "Dest [{} /Fit]"))
    result = _export(_pdf(tmp_path / "source.pdf", *CHAPTERS, change=change))
    assert result.verification.picture_pages == 3
    assert _saved_bookmarks(result.path) == [(1, "Kaution", 3, "/XYZ 40 200 0")]


# -- The check of the saved file -------------------------------------------------------


@pytest.mark.parametrize("place", ["unknown entry", "page: unknown entry", "layer"])
def test_the_check_finds_a_masked_value_that_is_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    change = _layers("En", also=_key("catalog", "Kunde", TEXT)) if place == "layer" else None
    source = _pdf(tmp_path / "source.pdf", NAME + WORD, change=change or PLACES[place])
    monkeypatch.setattr(exporting, "keep_only_pages", lambda _document, _on_page: None)
    monkeypatch.setattr(exporting, "remove_marks", lambda *_arguments: [])
    result = _export(source)
    # A new file with pictures of the pages contains nothing else.
    assert result.verification.picture_pages == 1
    assert b"Meier" not in _everything_in(result.path)
