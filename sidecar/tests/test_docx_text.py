"""The review shows the whole text of the paragraphs in a Word file, and the copy masks it.

python-docx only knows text that stands directly in a paragraph or in a link. Word also puts it
into fields, formulas and tags, for example around an address that it has recognized.
"""

from __future__ import annotations

import re
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document
from PIL import Image

from presidio_sidecar.extraction import ExtractionError
from test_docx_hidden import (
    CODE,
    DOCUMENT,
    RUN,
    _all_xml,
    _changed,
    _docx,
    _export,
    _part,
    _related,
    _replaced,
    _texts,
    _with_part,
)
from test_turned_text import _extract

NAME = "Sabine Huber"
TEXT = f"<w:r><w:rPr><w:b/></w:rPr><w:t>{NAME}</w:t></w:r>"
OTHERS = '<mc:Choice Requires="wps"><w:t>Sabine</w:t></mc:Choice>'


def _tag(content: str) -> str:
    return f'<w:smartTag w:uri="urn:x" w:element="PersonName">{content}</w:smartTag>'


def _xml(content: str) -> str:
    return f'<w:customXml w:uri="urn:x" w:element="name"><w:customXmlPr/>{content}</w:customXml>'


def _link(content: str) -> str:
    return f'<w:hyperlink w:anchor="a">{content}</w:hyperlink>'


def _letters(font: str) -> str:
    return "".join(f'<w:sym w:font="{font}" w:char="{ord(letter):04X}"/>' for letter in NAME)


#: How a name can stand in a line.
IN_A_LINE = {
    "smart tag": _tag(TEXT),
    "tag in a tag": _tag(_tag(TEXT)),
    "tag in a link": _link(_tag(TEXT)),
    "link in a tag": _tag(_link(TEXT)),
    "several tags": _tag("<w:r><w:t>Sabine </w:t></w:r>") + _tag("<w:r><w:t>Huber</w:t></w:r>"),
    "simple field": f'<w:fldSimple w:instr=" AUTHOR ">{TEXT}</w:fldSimple>',
    "field": (
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>AUTHOR</w:instrText></w:r>'
        f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{TEXT}'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
    ),
    "XML tag": _xml(TEXT),
    "direction": f'<w:dir w:val="ltr">{TEXT}</w:dir>',
    "forced direction": f'<w:bdo w:val="ltr">{TEXT}</w:bdo>',
    "reading aid": (
        "<w:r><w:ruby><w:rubyPr/><w:rt><w:r><w:t>Aussprache</w:t></w:r></w:rt>"
        f"<w:rubyBase>{TEXT}</w:rubyBase></w:ruby></w:r>"
    ),
    "formula": "<m:oMath><m:r><m:t>Sabine </m:t></m:r><m:r><m:t>Huber</m:t></m:r></m:oMath>",
    "formula in pieces": "<m:oMath><m:r><m:t>Sabine </m:t><m:t>Huber</m:t></m:r></m:oMath>",
    "formula of its own": (
        f"<m:oMathPara><m:oMath><m:r><m:t>{NAME}</m:t></m:r></m:oMath></m:oMathPara>"
    ),
    "link in a formula": f"<m:oMath>{_link(TEXT)}</m:oMath>",
    "letters as symbols": f"<w:r>{_letters('Arial')}</w:r>",
    "choice for other programs": (
        f"<w:r><mc:AlternateContent>{OTHERS}<mc:Fallback><w:t>{NAME}</w:t></mc:Fallback>"
        "</mc:AlternateContent></w:r>"
    ),
}


@pytest.mark.parametrize("kind", IN_A_LINE)
def test_the_review_shows_a_name_in_a_line(tmp_path: Path, kind: str) -> None:
    line = f'<w:r><w:t xml:space="preserve">Frau </w:t></w:r>{IN_A_LINE[kind]}{RUN}'
    source = _docx(tmp_path / "source.docx", _replaced(DOCUMENT, RUN, line))
    assert f"Frau {NAME}Rechnung 4711" in _extract(source).text.splitlines()
    saved = _export(source, NAME)
    assert f"Frau {CODE}Rechnung 4711" in _texts(saved)
    assert "Huber" not in _all_xml(saved)


@pytest.mark.parametrize("kind", ["smart tag", "simple field", "XML tag", "direction"])
def test_a_name_keeps_its_format(tmp_path: Path, kind: str) -> None:
    source = _docx(tmp_path / "source.docx", _replaced(DOCUMENT, RUN, IN_A_LINE[kind]))
    [name] = [text for text in Document(_export(source)).paragraphs if text.text == NAME]
    assert [run.bold for run in name.runs] == [True]


@pytest.mark.parametrize("around", ["<w:p>", "<w:tbl>", "<w:tr>", "<w:tc>"])
def test_the_review_shows_what_stands_in_a_tag(tmp_path: Path, around: str) -> None:
    """Word can put a tag around paragraphs, tables, rows and cells as well."""

    path = _docx(tmp_path / "source.docx")
    expected = _extract(path).text
    xml = _part(path, DOCUMENT)
    start = xml.index(around, xml.index("wohnt"))
    end = xml.index(around.replace("<", "</"), start) + len(around) + 1
    source = _docx(path, _replaced(DOCUMENT, xml[start:end], _xml(xml[start:end])))
    assert _extract(source).text == expected


def test_a_formula_stays_a_formula(tmp_path: Path) -> None:
    formula = "<m:oMath><m:f><m:num><m:r><m:t>a</m:t></m:r></m:num></m:f></m:oMath>"
    saved = _export(_docx(tmp_path / "source.docx", _replaced(DOCUMENT, RUN, formula)))
    assert formula in _part(saved, DOCUMENT)


@pytest.mark.parametrize(("font", "number"), [("Wingdings", "00FE"), ("Kanzlei Sans", "F0FE")])
def test_a_box_to_tick_is_no_letter(tmp_path: Path, font: str, number: str) -> None:
    box = f'<w:sym w:font="{font}" w:char="{number}"/>'
    line = f"<w:r>{box}<w:t> ja</w:t></w:r>"
    source = _docx(tmp_path / "source.docx", _replaced(DOCUMENT, RUN, line))
    assert " ja" in _extract(source).text.splitlines()
    assert box in _part(_export(source), DOCUMENT)


def test_a_letter_with_a_wrong_number_is_no_letter(tmp_path: Path) -> None:
    letters = '<w:r><w:sym w:font="Arial" w:char="x"/><w:sym w:char="110000"/><w:sym/></w:r>'
    source = _docx(tmp_path / "source.docx", _replaced(DOCUMENT, RUN, letters + RUN))
    assert "Rechnung 4711" in _extract(source).text.splitlines()
    assert "Rechnung 4711" in _texts(_export(source))


# -- What the review cannot show -------------------------------------------------------


@pytest.mark.parametrize(
    "kind", ["chart", "diagramData", "oleObject", "package", "control", "aFChunk"]
)
def test_content_of_other_files_is_rejected_in_every_folder(tmp_path: Path, kind: str) -> None:
    source = _docx(tmp_path / "source.docx", _with_part("anlage/daten.xml", kind, "<daten/>"))
    with pytest.raises(ExtractionError, match="eingebettete"):
        _extract(source)


def test_a_link_to_a_picture_is_no_content(tmp_path: Path) -> None:
    link = _related("image", "https://example.org/logo.png", 'TargetMode="External"')
    assert NAME not in _extract(_docx(tmp_path / "source.docx", link)).text


def test_text_in_a_drawing_of_another_program_is_rejected(tmp_path: Path) -> None:
    space = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
    drawing = f"<w:r><w:drawing><a:t {space}>{NAME}</a:t></w:drawing></w:r>"
    source = _docx(tmp_path / "source.docx", _replaced(DOCUMENT, RUN, drawing + RUN))
    with pytest.raises(ExtractionError, match="Textfelder"):
        _extract(source)


def _picture(tag: str = "drawing") -> str:
    """A photo with a description, as Word and as older versions write it."""

    if tag == "pict":
        return (
            '<w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml" alt="Foto von Sabine Huber">'
            '<v:imagedata r:id="rIdPhoto"/></v:shape></w:pict>'
        )
    return (
        '<w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/'
        'wordprocessingDrawing"><wp:extent cx="9525" cy="9525"/>'
        '<wp:docPr id="1" name="sabine-huber.jpg" descr="Foto von Sabine Huber"/>'
        '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<a:blip r:embed="rIdPhoto"/></a:graphicData></a:graphic>'
        "</wp:inline></w:drawing>"
    )


@pytest.mark.parametrize("tag", ["drawing", "pict"])
def test_the_copy_leaves_out_the_pictures(tmp_path: Path, tag: str) -> None:
    path = tmp_path / "source.docx"
    document = Document()
    document.add_paragraph("Rechnung 4711")
    photo = BytesIO()
    Image.new("RGB", (4, 4), "red").save(photo, "PNG")
    document.add_picture(photo)
    document.save(path)
    xml = _part(path, DOCUMENT)
    start, end = xml.index("<w:drawing>"), xml.index("</w:drawing>") + len("</w:drawing>")
    photo_id = re.search(r'r:embed="(\w+)"', xml)[1]
    source = _changed(
        path, _replaced(DOCUMENT, xml[start:end], _picture(tag).replace("rIdPhoto", photo_id))
    )

    extracted = _extract(source)
    assert (extracted.text, extracted.removed_pictures) == ("Rechnung 4711", 1)

    saved = _export(source, "4711")
    with zipfile.ZipFile(saved) as archive:
        assert not [name for name in archive.namelist() if "media" in name]
    assert "uber" not in _all_xml(saved)
    assert _texts(saved) == [f"Rechnung {CODE}"]


def test_the_same_picture_for_older_programs_counts_once(tmp_path: Path) -> None:
    both = (
        f'<w:r><mc:AlternateContent><mc:Choice Requires="wpg">{_picture()}</mc:Choice>'
        f"<mc:Fallback>{_picture('pict')}</mc:Fallback></mc:AlternateContent></w:r>"
    )
    source = _docx(tmp_path / "source.docx", _replaced(DOCUMENT, RUN, both + RUN))
    assert _extract(source).removed_pictures == 1
