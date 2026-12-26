"""Nothing stays on a page of a saved PDF that a reader cannot see.

Text can be outside of the page, cut off, or be the old text layer of a scan. Pictures that
were cropped in a text document are often in the PDF as a whole.
"""

from __future__ import annotations

import io
import re
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path

import fitz
import pytest
from PIL import Image, ImageDraw, ImageFont, ImageStat

from presidio_sidecar.extraction.ocr import OcrWord
from presidio_sidecar.pdf_unseen import remove_old_text_layer
from presidio_sidecar.processing import ProcessingMode
from test_protected_pdf import CODE, NAME, _difference, _everything_in, _export, _pdf, _words

SECRET = "Geheim"
#: Where the name was, with some room for its code.
MASKED = (35.0, 35.0, 220.0, 60.0)
Change = Callable[[fitz.Document], object]


def _add(document: fitz.Document, source: str, stream: bytes | None = None) -> int:
    xref = document.get_new_xref()
    document.update_object(xref, source)
    if stream is not None:
        document.update_stream(xref, stream)
    return xref


def _resource(document: fitz.Document, kind: str, name: str, xref: int) -> None:
    """Lets the first page use an object."""

    page = document[0].xref
    where, value = document.xref_get_key(page, "Resources")
    if where == "xref":
        document.xref_set_key(int(value.split()[0]), f"{kind}/{name}", f"{xref} 0 R")
    else:
        document.xref_set_key(page, f"Resources/{kind}/{name}", f"{xref} 0 R")


def _form(content: str) -> Change:
    def add(document: fitz.Document) -> None:
        resources = f"<</Font<</helv {document.get_page_fonts(0)[0][0]} 0 R>>>>"
        source = f"<</Type/XObject/Subtype/Form/BBox[0 0 420 300]/Resources{resources}>>"
        _resource(document, "XObject", "Fx1", _add(document, source, content.encode()))

    return add


def _crop(*box: float, rotation: int = 0) -> Change:
    def crop(document: fitz.Document) -> None:
        document[0].set_cropbox(fitz.Rect(box))
        document[0].set_rotation(rotation)

    return crop


def _all_text(path: Path) -> str:
    """The text of the first page as a program can read it, without any limits."""

    with fitz.open(path) as document:
        flags = fitz.TEXTFLAGS_TEXT & ~fitz.TEXT_CLIP
        return " ".join(document[0].get_text(clip=fitz.INFINITE_RECT(), flags=flags).split())


# -- Text ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "change", "words"),
    [
        ("BT /helv 9 Tf 700 200 Td (Geheim) Tj ET", None, []),
        ("BT /helv 9 Tf 40 900 Td (Geheim) Tj ET", None, []),
        ("BT /helv 9 Tf 40 30 Td (Geheim) Tj ET", _crop(20, 10, 400, 220), []),
        ("BT /helv 9 Tf 40 30 Td (Geheim) Tj ET", _crop(20, 10, 400, 220, rotation=90), []),
        ("q 0 0 9 9 re W n BT /helv 9 Tf 40 200 Td (Geheim) Tj ET Q", None, []),
        # Table cells cut off long words.
        ("q 40 195 50 14 re W n BT /helv 9 Tf 42 200 Td (Betrag Geheim) Tj ET Q", None, ["Bet"]),
        (
            "q 40 195 50 14 re W n BT /helv 9 Tf 42 200 Td [(Wien)-900(Ge)20(heim)] TJ ET Q",
            None,
            ["Wien"],
        ),
        # The same letters again, a little to the right, make a text bold.
        (
            "q 0 0 9 9 re W n BT /helv 9 Tf 40 200 Td (Geheim) Tj .3 0 Td (Geheim) Tj "
            "-.3 0 Td (Geheim) Tj ET Q",
            None,
            [],
        ),
        # One form can be cut off here and visible there.
        (
            "q 38 140 28 30 re W n /Fx1 Do Q q 1 0 0 1 0 -60 cm 104 140 60 30 re W n /Fx1 Do Q",
            _form("BT /helv 11 Tf 40 150 Td (Wien Geheim Linz) Tj ET"),
            ["Wien", "Linz"],
        ),
    ],
    ids=[
        "right of the page",
        "above the page",
        "cropped",
        "cropped and turned",
        "cut off",
        "cut off word",
        "cut off with spacing",
        "bold",
        "form",
    ],
)
def test_text_that_nobody_can_see_is_removed(
    tmp_path: Path, content: str, change: Change | None, words: list[str]
) -> None:
    source = _pdf(tmp_path / "source.pdf", NAME + content, change=change or (lambda _pdf: None))
    assert SECRET in _all_text(source)
    result = _export(source)
    assert result.verification.picture_pages == 0
    found = _all_text(result.path)
    assert "heim" not in found
    assert all(word in found for word in words)
    if not change or "Fx1" in content:
        assert _difference(source, result.path, MASKED) < 20


def test_a_partly_visible_word_keeps_the_letters_that_can_be_seen(tmp_path: Path) -> None:
    cell = "q 40 195 48 14 re W n BT /helv 9 Tf 42 200 Td (Betrag Geheim) Tj ET Q "
    source = _pdf(tmp_path / "source.pdf", NAME + cell)
    result = _export(source)
    assert re.search(r"Betrag Geh?\b", _all_text(result.path))
    assert _difference(source, result.path, MASKED) < 20


def test_only_the_upper_ends_of_some_letters_are_on_the_page(tmp_path: Path) -> None:
    # MuPDF reports a space for the letters that are completely below the page.
    content = "BT /helv 11 Tf 40 -6.5 Td (Ihre Bestellung vom 15.07.2026) Tj ET"
    source = _pdf(tmp_path / "source.pdf", NAME + content)
    result = _export(source)
    assert result.verification.picture_pages == 0
    assert "Bestellung" not in _all_text(result.path)
    assert _difference(source, result.path, MASKED) < 20


def test_a_letter_that_the_font_does_not_have_changes_nothing(tmp_path: Path) -> None:
    # Many programs write the letter 0 for it, and MuPDF then returns bytes that are not UTF-8.
    content = "BT /helv 9 Tf 40 200 Td (Wien \\000 Linz) Tj 660 0 Td (Geheim) Tj ET"
    result = _export(_pdf(tmp_path / "source.pdf", NAME + content))
    assert result.verification.picture_pages == 0
    assert "Wien" in _all_text(result.path) and SECRET not in _all_text(result.path)


def test_a_background_with_text_looks_the_same(tmp_path: Path) -> None:
    def pattern(document: fitz.Document) -> None:
        font = document.get_page_fonts(0)[0][0]
        source = (
            "<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 100 40]"
            f"/XStep 100/YStep 40/Resources<</Font<</helv {font} 0 R>>>>>>"
        )
        content = b"BT /helv 9 Tf 5 15 Td (Kopie nur intern) Tj ET"
        _resource(document, "Pattern", "P1", _add(document, source, content))

    # MuPDF only tells where the first copy of the text is, and that nobody can see it there.
    # Removing it would remove all copies.
    background = "/Pattern cs /P1 scn 0 80 420 120 re f "
    source = _pdf(tmp_path / "source.pdf", NAME + background, change=pattern)
    result = _export(source)
    assert result.verification.picture_pages == 1
    assert _difference(source, result.path, MASKED) < 60


def test_text_that_the_review_shows_stays(tmp_path: Path) -> None:
    content = "BT /helv 9 Tf 3 Tr 40 200 Td (Rechnung) Tj 0 Tr 1 g 60 0 Td (4711) Tj ET"
    result = _export(_pdf(tmp_path / "source.pdf", NAME + content))
    assert result.verification.picture_pages == 0
    assert {"Rechnung", "4711"} <= set(_words(result.path))


def test_drawings_outside_of_the_page_are_removed_but_still_limit_what_follows(
    tmp_path: Path,
) -> None:
    outside = "0 0 1 rg 500 20 77 77 re f 600 20 m 655 88 l S "
    limit = "q 500 200 20 20 re W f 1 0 0 rg 60 60 40 40 re f Q "
    reaching_in = "0 g 20 w -9 0 m -9 300 l S 0 w 0 290 m 420 290 l S"
    source = _pdf(tmp_path / "source.pdf", NAME + outside + limit + reaching_in)
    result = _export(source)
    assert result.verification.picture_pages == 0
    saved = _everything_in(result.path)
    assert b"77 77" not in saved and b"655 88" not in saved
    assert _difference(source, result.path, MASKED) < 20


# -- Old text layers of scans ----------------------------------------------------------

LINES = (("Hans Meier", 100), ("wohnt in Wien", 160), ("Rechnung 4711", 220))


def _boxes() -> Iterator[tuple[str, int, int, int, int]]:
    for line, (text, y) in enumerate(LINES):
        x = 60
        for word in text.split():
            yield word, x, y, 13 * len(word), line
            x += 13 * len(word) + 14


class _InkOcr:
    """Reads a word of the scan if there is still ink at its place."""

    def recognize(self, image: Image.Image, *, languages: tuple[str, ...]) -> tuple[OcrWord, ...]:
        del languages
        scale, found = image.width / 600, []
        for word, x, y, width, line in _boxes():
            box = tuple(round(value * scale) for value in (x, y, x + width, y + 24))
            crop = image.convert("L").crop(box)
            dark = 1 - ImageStat.Stat(crop.point(lambda value: 255 * (value > 127))).mean[0] / 255
            if 0.02 < dark < 0.8:
                place = (box[0], box[1], box[2] - box[0], box[3] - box[1])
                found.append(OcrWord(word, *place, line_id=(1, 1, 1, line + 1), confidence=0.95))
        return tuple(found)


def _scan(path: Path, *old: str, mode: int = 3, covered: bool = False, change=None) -> Path:
    """A picture of the ``LINES`` with the text that another program had read in it."""

    picture = Image.new("RGB", (1200, 800), "white")
    draw = ImageDraw.Draw(picture)
    for word, x, y, _width, _line in _boxes():
        draw.text((2 * x, 2 * y), word, fill="black", font=ImageFont.load_default(size=36))
    data = io.BytesIO()
    picture.save(data, "PNG")
    with fitz.open() as document:
        page = document.new_page(width=600, height=400)
        if not covered:
            page.insert_image(page.rect, stream=data.getvalue())
        for text, (_line, y) in zip(old, LINES, strict=False):
            page.insert_text((60, y + 18), text, fontsize=20, render_mode=mode)
        if covered:
            page.insert_image(page.rect, stream=data.getvalue())
        if change:
            change(page)
        document.save(path)
    return path


# Not painted at all, below the picture, or only a shape that cuts off what follows.
@pytest.mark.parametrize(("mode", "covered"), [(3, False), (0, True), (7, False)])
def test_the_old_text_layer_of_a_scan_is_replaced(tmp_path: Path, mode: int, covered: bool) -> None:
    # The other program misread the name. So nothing in its text was masked.
    old = ("Hans Meler", "wohnt in Geheim", "Rechnung 4711")
    source = _scan(tmp_path / "scan.pdf", *old, mode=mode, covered=covered)
    assert "Meler" in _all_text(source)
    result = _export(source, mode=ProcessingMode.REMOVE, ocr=_InkOcr())
    assert result.verification.picture_pages == 0
    assert _all_text(result.path) == "wohnt in Wien Rechnung 4711"


def test_visible_text_over_a_scan_stays(tmp_path: Path) -> None:
    def stamp(page: fitz.Page) -> None:
        page.insert_text((400, 60), "Eingang Dienstag", fontsize=14)

    source = _scan(tmp_path / "scan.pdf", "Hans Meler", change=stamp)
    result = _export(source, mode=ProcessingMode.REMOVE, ocr=_InkOcr())
    assert result.verification.picture_pages == 0
    assert "Eingang Dienstag" in _all_text(result.path)
    assert "Meler" not in _all_text(result.path)


@pytest.mark.parametrize("size", [600, 14_400], ids=["usual page", "largest page"])
def test_only_visible_text_of_a_scan_stays(size: int) -> None:
    with fitz.open() as document:
        page = document.new_page(width=size, height=size)
        page.draw_rect((95, 180, 300, 230), fill=(0, 0.4, 0))
        for text, y, color in (
            ("Eingang", 60, (0, 0, 0)),
            # A light watermark, and a color that is as bright as the one below it.
            ("Entwurf", 140, (0.88, 0.88, 0.88)),
            ("Kopie", 220, (0.78, 0, 0)),
            (SECRET, 300, (1, 1, 1)),
        ):
            page.insert_text((100, y), text, fontsize=40, color=color)
        remove_old_text_layer(page)
        assert page.get_text().split() == ["Eingang", "Entwurf", "Kopie"]


def test_unseen_text_goes_no_matter_what_was_in_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    # MuPDF does not set ``no_update`` itself, so it can start with any value.
    create = fitz.mupdf.PdfFilterOptions

    def with_leftovers() -> fitz.mupdf.PdfFilterOptions:
        options = create()
        options.no_update = 438
        return options

    monkeypatch.setattr(fitz.mupdf, "PdfFilterOptions", with_leftovers)
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((40, 60), "Eingang")
        page.insert_text((40, 90), SECRET, color=(1, 1, 1))
        remove_old_text_layer(page)
        assert page.get_text().split() == ["Eingang"]


def test_a_scan_without_unseen_text_is_not_rewritten() -> None:
    with fitz.open() as document:
        page = document.new_page()
        page.insert_text((40, 60), "Eingang")
        page.insert_text((40, 90), "   ")
        content = page.read_contents()
        # MuPDF can move lines when it rewrites a page.
        remove_old_text_layer(page)
        assert page.read_contents() == content


def test_text_that_shines_through_a_scan_stays_visible(tmp_path: Path) -> None:
    def see_through(page: fitz.Page) -> None:
        document = page.parent
        mask = _add(
            document,
            "<</Type/XObject/Subtype/Image/Width 1/Height 1/ColorSpace/DeviceGray"
            "/BitsPerComponent 8>>",
            b"\xc0",
        )
        document.xref_set_key(page.get_images()[0][0], "SMask", f"{mask} 0 R")

    old = ("", "", "", "")
    source = _scan(tmp_path / "scan.pdf", *old, covered=True, change=see_through)
    with fitz.open(source) as document:
        page = document[0]
        page.insert_text((400, 60), "Eingang", fontsize=14, overlay=False)
        document.save(tmp_path / "stamped.pdf")
    result = _export(tmp_path / "stamped.pdf", mode=ProcessingMode.REMOVE, ocr=_InkOcr())
    # The page is a picture now, as the review shows it.
    with fitz.open(result.path) as saved:
        stamp = saved[0].get_pixmap(clip=(395, 45, 460, 65), colorspace=fitz.csGRAY)
    assert min(stamp.samples) < 200


# -- Cropped pictures ------------------------------------------------------------------

SIZE = (400, 300)


def _art(mode: str = "RGB") -> Image.Image:
    noise = Image.effect_noise(SIZE, 40).convert("RGB")
    picture = Image.new("RGB", SIZE, "white") if mode == "1" else noise
    draw = ImageDraw.Draw(picture)
    for x in range(8, 400, 66):
        for y in range(6, 300, 24):
            draw.text((x, y), SECRET, fill=(150, 20, 20))
    return picture.convert(mode)


def _file(picture: Image.Image, kind: str, **options: object) -> bytes:
    data = io.BytesIO()
    picture.save(data, kind, **options)
    return data.getvalue()


def _picture(entries: str, data: bytes, filters: str = "") -> Callable[[fitz.Document], int]:
    """An image object. ``data`` is compressed already if there are ``filters``."""

    def add(document: fitz.Document) -> int:
        head = f"<</Type/XObject/Subtype/Image/Width {SIZE[0]}/Height {SIZE[1]}{entries}>>"
        if not filters:
            return _add(document, head, data)
        xref = _add(document, head)
        document.update_stream(xref, data, new=True, compress=False)
        document.xref_set_key(xref, "Filter", filters)
        return xref

    return add


def _with_mask(key: str, mask: Callable[[fitz.Document], int]) -> Callable[[fitz.Document], int]:
    def add(document: fitz.Document) -> int:
        blue = Image.new("RGB", SIZE, (0, 0, 120)).tobytes()
        entries = f"/ColorSpace/DeviceRGB/BitsPerComponent 8/{key} {mask(document)} 0 R"
        return _picture(entries, blue)(document)

    return add


def _palette() -> Callable[[fitz.Document], int]:
    picture = _art().quantize(200)
    colors = bytes(picture.getpalette() or ()).ljust(768, b"\0").hex()
    return _picture(
        f"/ColorSpace[/Indexed/DeviceRGB 255 <{colors}>]/BitsPerComponent 8", picture.tobytes()
    )


def _fax() -> Callable[[fitz.Document], int]:
    data = _file(_art("1"), "TIFF", compression="group4")
    with Image.open(io.BytesIO(data)) as picture:
        strips = zip(picture.tag_v2[273], picture.tag_v2[279], strict=True)
        lines = b"".join(data[start : start + length] for start, length in strips)
    options = f"/DecodeParms<</K -1/Columns {SIZE[0]}/Rows {SIZE[1]}>>"
    return _picture(f"/ColorSpace/DeviceGray/BitsPerComponent 1{options}", lines, "/CCITTFaxDecode")


GRAY, RGB = "/ColorSpace/DeviceGray/BitsPerComponent 8", "/ColorSpace/DeviceRGB/BitsPerComponent 8"
CMYK = "/ColorSpace/DeviceCMYK/BitsPerComponent 8"
PICTURES = {
    "JPEG": _picture(RGB, _file(_art(), "JPEG", quality=80), "/DCTDecode"),
    "JPEG in gray": _picture(GRAY, _file(_art("L"), "JPEG", quality=70), "/DCTDecode"),
    "JPEG for print": _picture(
        f"{CMYK}/Decode[1 0 1 0 1 0 1 0]", _file(_art("CMYK"), "JPEG", quality=80), "/DCTDecode"
    ),
    "JPEG compressed again": _picture(
        RGB, zlib.compress(_file(_art(), "JPEG", quality=80)), "[/FlateDecode/DCTDecode]"
    ),
    "JPEG 2000": _picture("", _file(_art(), "JPEG2000", quality_layers=[8]), "/JPXDecode"),
    "colors": _picture(RGB, _art().tobytes()),
    "print colors": _picture(CMYK, _art("CMYK").tobytes()),
    "palette": _palette(),
    "black and white": _picture("/ColorSpace/DeviceGray/BitsPerComponent 1", _art("1").tobytes()),
    "stencil": _picture("/ImageMask true/BitsPerComponent 1", _art("1").tobytes()),
    "fax": _fax(),
    "soft mask": _with_mask("SMask", _picture(GRAY, _art("L").tobytes())),
    "hard mask": _with_mask(
        "Mask", _picture("/ImageMask true/BitsPerComponent 1", _art("1").tobytes())
    ),
}
#: Shows a part in the middle of the picture.
CUT = "q 160 100 80 70 re W n 280 0 0 150 60 60 cm /Im1 Do Q "


def _with_picture(name: str = "JPEG", also: Change = lambda _document: None) -> Change:
    def add(document: fitz.Document) -> None:
        _resource(document, "XObject", "Im1", PICTURES[name](document))
        also(document)

    return add


def _corners(path: Path) -> list[float]:
    """How much the pixels in the corners of all pictures differ. Text or noise is above 10."""

    spread = []
    with fitz.open(path) as document:
        images = document.get_page_images(0, full=True)
        for xref in {xref for image in images for xref in image[:2] if xref}:
            pixmap = fitz.Pixmap(document, xref)
            if pixmap.colorspace and pixmap.n > 1:
                pixmap = fitz.Pixmap(pixmap, 0) if pixmap.alpha else pixmap
                pixmap = fitz.Pixmap(fitz.csGRAY, pixmap)
            picture = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
            for x, y in ((0, 0), (370, 0), (0, 280), (370, 280)):
                corner = picture.crop((x, y, x + 30, y + 20))
                spread.append(ImageStat.Stat(corner).stddev[0])
    return spread


@pytest.mark.parametrize("name", PICTURES)
def test_the_hidden_part_of_a_cropped_picture_is_emptied(tmp_path: Path, name: str) -> None:
    source = _pdf(tmp_path / "source.pdf", CUT + NAME, change=_with_picture(name))
    assert max(_corners(source)) > 10
    result = _export(source)
    assert result.verification.picture_pages == 0
    assert max(_corners(result.path)) == 0
    assert _difference(source, result.path, MASKED) < 20
    # MuPDF cannot write JPEG 2000. All others must not need more room than before.
    assert name == "JPEG 2000" or result.path.stat().st_size < source.stat().st_size + 1000


@pytest.mark.parametrize(
    ("content", "change"),
    [
        ("q 100 60 60 80 re W n 0 180 -240 0 330 40 cm /Im1 Do Q ", None),
        ("q 120 100 m 120 150 200 150 200 100 c h W n 280 0 0 150 60 60 cm /Im1 Do Q ", None),
        ("q 5 5 9 9 re W n 280 0 0 150 60 60 cm /Im1 Do Q ", None),
        ("q 280 0 0 150 500 60 cm /Im1 Do Q ", None),
        ("q 500 0 0 180 -40 -10 cm /Im1 Do Q ", _crop(20, 10, 400, 240)),
        ("q 500 0 0 180 -40 -10 cm /Im1 Do Q ", _crop(20, 10, 400, 240, rotation=270)),
    ],
    ids=["turned", "round", "invisible", "outside", "cropped page", "cropped and turned page"],
)
def test_a_picture_can_be_cut_off_in_many_ways(
    tmp_path: Path, content: str, change: Change | None
) -> None:
    source = _pdf(
        tmp_path / "source.pdf",
        content + NAME,
        change=_with_picture(also=change or (lambda _document: None)),
    )
    result = _export(source)
    assert result.verification.picture_pages == 0
    assert _corners(result.path).count(0) >= len(_corners(result.path)) - 1
    if not change:
        assert _difference(source, result.path, MASKED) < 20


def test_a_picture_stays_as_it_is_where_any_place_shows_it(tmp_path: Path) -> None:
    def pattern(document: fitz.Document) -> None:
        image = document.get_page_images(0)[0][0]
        source = (
            "<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 90 60]/XStep 90"
            f"/YStep 60/Resources<</XObject<</Im1 {image} 0 R>>>>>>"
        )
        content = b"q 90 0 0 60 0 0 cm /Im1 Do Q"
        _resource(document, "Pattern", "P1", _add(document, source, content))

    def second_page(document: fitz.Document) -> None:
        page = document.new_page(width=420, height=300)
        page.insert_image((20, 20, 120, 95), xref=document.get_page_images(0)[0][0])

    for name, content, also in (
        ("twice", CUT + "q 60 0 0 40 340 20 cm /Im1 Do Q ", lambda _document: None),
        ("strip", "q 67 67 266 136 re W n 280 0 0 150 60 60 cm /Im1 Do Q ", lambda _document: None),
        ("pattern", CUT + "/Pattern cs /P1 scn 40 10 300 40 re f ", pattern),
        ("page", CUT, second_page),
    ):
        source = _pdf(tmp_path / f"{name}.pdf", content + NAME, change=_with_picture(also=also))
        result = _export(source)
        assert result.verification.picture_pages == 0, name
        assert min(_corners(result.path)) > 10, name
        assert _difference(source, result.path, MASKED) < 20, name


def test_all_visible_parts_of_a_picture_stay(tmp_path: Path) -> None:
    content = (
        "q 60 60 50 40 re W n 200 0 0 150 60 60 cm /Im1 Do Q "
        "q 300 100 40 40 re W n 200 0 0 150 200 60 cm /Im1 Do Q "
    )
    source = _pdf(tmp_path / "source.pdf", content + NAME, change=_with_picture())
    result = _export(source)
    assert _corners(result.path).count(0) == 3
    assert _difference(source, result.path, MASKED) < 20


def test_a_page_becomes_a_picture_if_emptying_would_change_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from presidio_sidecar import pdf_unseen

    monkeypatch.setattr(pdf_unseen, "_pixels", lambda *_details: iter(()))
    source = _pdf(tmp_path / "source.pdf", CUT + NAME, change=_with_picture())
    result = _export(source)
    assert result.verification.picture_pages == 1
    assert _difference(source, result.path, MASKED) < 40


def test_a_damaged_picture_does_not_prevent_saving(tmp_path: Path) -> None:
    # The review shows nothing in its place, but another program may be able to read it.
    def damaged(document: fitz.Document) -> None:
        broken = _picture(RGB, b"\xff\xd8 broken", "/DCTDecode")
        _resource(document, "XObject", "Im1", broken(document))
        empty = _add(document, "<</Type/XObject/Subtype/Image>>", b"")
        _resource(document, "XObject", "Im2", empty)

    source = _pdf(tmp_path / "source.pdf", CUT + CUT.replace("Im1", "Im2") + NAME, change=damaged)
    result = _export(source)
    assert result.verification.picture_pages == 1
    assert _words(result.path) == [CODE]
    assert b"broken" not in _everything_in(result.path)
    assert _difference(source, result.path, MASKED) < 60
