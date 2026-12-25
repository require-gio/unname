"""Nothing stays in a saved Word file that its paragraphs do not show.

Bookmarks, styles, lists, shapes and many other places of the file contain text as well. The
review does not show it, so the saved copy forgets it or gives it a neutral name.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from io import BytesIO
from pathlib import Path

import pytest
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.style import WD_STYLE_TYPE
from docx.shared import Pt
from lxml import etree

from presidio_sidecar import docx_hidden
from presidio_sidecar.document_workflow import DocumentEdits, export_processed_document
from presidio_sidecar.exporting import ExportError, _verify_docx_copy
from presidio_sidecar.extraction import ExtractedDocument
from presidio_sidecar.extraction.docx_units import docx_units, open_docx
from presidio_sidecar.hidden_text import MaskedPlace, ReviewedText
from presidio_sidecar.processing import AppliedFinding, FindingKind, ProcessingMode, Reversibility
from presidio_sidecar.value_matching import Repetition
from test_turned_text import _extract

VALUE = "Hans Meier"
CODE = "<<PERSON_1>>"
SECRET = "Kowalski"
BOTH = f"{VALUE} {SECRET}"
#: For places that allow no spaces.
NAME = f"Meier{SECRET}"
SAVED = [f"Herr {CODE} wohnt in Wien.", "Rechnung 4711", "Ort", "Graz", "Punkt eins", "Kopf"]

Parts = dict[str, bytes]
Change = Callable[[Parts], None]

DOCUMENT = "word/document.xml"
SETTINGS = "word/settings.xml"
STYLES = "word/styles.xml"
LISTS = "word/numbering.xml"
THEME = "word/theme/theme1.xml"
FONTS = "word/fontTable.xml"
HEADER = "word/header1.xml"
RELATIONS = "word/_rels/document.xml.rels"
TYPES = "[Content_Types].xml"
RUN = "<w:r><w:t>Rechnung 4711</w:t></w:r>"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WORD = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
LATER_WORD = "http://schemas.microsoft.com/office/word/2012/wordml"
DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"
COMPATIBILITY = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _docx(path: Path, *changes: Change) -> Path:
    document = Document()
    # The template has 100 styles for tables, which only make the tests slower.
    for style in document.styles.element.xpath("w:style[@w:type='table'][position() > 1]"):
        style.getparent().remove(style)
    document.add_paragraph(f"Herr {VALUE} wohnt in Wien.")
    document.add_paragraph("Rechnung 4711")
    place, city = document.add_table(1, 2).rows[0].cells
    place.text, city.text = "Ort", "Graz"
    document.add_paragraph("Punkt eins", style="List Number")
    document.sections[0].header.paragraphs[0].text = "Kopf"
    document.save(path)
    return _changed(path, *changes)


def _changed(path: Path, *changes: Change) -> Path:
    with zipfile.ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    for change in changes:
        change(parts)
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return path


def _replaced(part: str, old: str, new: str) -> Change:
    def change(parts: Parts) -> None:
        assert old.encode() in parts[part]
        parts[part] = parts[part].replace(old.encode(), new.encode(), 1)

    return change


def _all(*changes: Change) -> Change:
    def change(parts: Parts) -> None:
        for item in changes:
            item(parts)

    return change


def _in_text(xml: str) -> Change:
    """Puts XML into the paragraph with the invoice number."""

    return _replaced(DOCUMENT, RUN, xml + RUN)


def _around_text(start: str, end: str) -> Change:
    return _replaced(DOCUMENT, RUN, start + RUN + end)


def _in_settings(xml: str) -> Change:
    return _replaced(SETTINGS, "<w:zoom", f"{xml}<w:zoom")


def _compatibility(
    name: str = "compatibilityMode",
    uri: str = "http://schemas.microsoft.com/office/word",
    value: str = "15",
) -> Change:
    setting = f'<w:compatSetting w:name="{name}" w:uri="{uri}" w:val="{value}"/>'
    return _replaced(SETTINGS, "<w:compatSetting", f"{setting}<w:compatSetting")


def _relations(xml: str) -> bytes:
    space = "http://schemas.openxmlformats.org/package/2006/relationships"
    return f'<Relationships xmlns="{space}">{xml}</Relationships>'.encode()


def _related(kind: str, target: str, more: str = "") -> Change:
    kind = kind if ":" in kind else f"{OFFICE}/{kind}"
    relation = f'<Relationship Id="rId90" Type="{kind}" Target="{target}" {more}/>'
    return _replaced(RELATIONS, "</Relationships>", f"{relation}</Relationships>")


def _with_part(name: str, kind: str, xml: str, type_: str = "application/xml") -> Change:
    override = f'<Override PartName="/{name}" ContentType="{type_}"/></Types>'
    return _all(
        lambda parts: parts.update({name: xml.encode()}),
        _related(kind, f"/{name}"),
        _replaced(TYPES, "</Types>", override),
    )


def _properties(parts: Parts) -> None:
    author = f"<dc:creator>{BOTH}</dc:creator><cp:keywords>{BOTH}</cp:keywords>"
    parts["docProps/core.xml"] = re.sub(
        rb"<dc:creator>.*?</dc:creator>|<dc:creator/>",
        author.encode(),
        parts["docProps/core.xml"],
    )


def _renamed_header(parts: Parts) -> None:
    parts[f"word/{NAME}.xml"] = parts.pop(HEADER)
    for part in (RELATIONS, TYPES):
        parts[part] = parts[part].replace(b"header1.xml", f"{NAME}.xml".encode())


def _other_ids(parts: Parts) -> None:
    [number] = re.findall(rb'headerReference [^>]*r:id="(\w+)"', parts[DOCUMENT])
    for part in (DOCUMENT, RELATIONS):
        parts[part] = parts[part].replace(b'"%b"' % number, f'"{NAME}"'.encode())


def _note_before(part: str, xml: str) -> Change:
    """XML of another program in a part, right before this element."""

    note = f'<x:note xmlns:x="urn:{NAME}">{BOTH}</x:note>'
    return _replaced(part, xml, note + xml)


def _shape(
    about: str = "",
    points: str = "",
    link: str = "",
    kind: str = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    geometry: str = "",
) -> str:
    """A shape as Word draws it, one centimeter below its paragraph."""

    geometry = geometry or f'<a:prstGeom prst="line"><a:avLst>{points}</a:avLst></a:prstGeom>'
    return (
        '<w:r><w:drawing><wp:anchor behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1"'
        ' simplePos="0" relativeHeight="2"><wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="column"><wp:align>left</wp:align></wp:positionH>'
        '<wp:positionV relativeFrom="paragraph"><wp:posOffset>360000</wp:posOffset>'
        '</wp:positionV><wp:extent cx="900000" cy="9000"/><wp:wrapNone/>'
        f'<wp:docPr id="7" name="Linie {SECRET}" {about}>{link}</wp:docPr>'
        f'<a:graphic xmlns:a="{DRAWING}">'
        f'<a:graphicData uri="{kind}">'
        f"<wps:wsp><wps:cNvCnPr/><wps:spPr>{geometry}</wps:spPr><wps:bodyPr/></wps:wsp>"
        "</a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>"
    )


def _old_shape(about: str = "", inside: str = "", id_: str = "Linie1") -> str:
    shape = f'<v:shape id="{id_}" style="width:90pt;height:1pt" {about}>{inside}</v:shape>'
    return f"<w:r><w:pict>{shape}</w:pict></w:r>"


def _watermark(text: str, font: str = "Calibri") -> str:
    style = f"font-family:&quot;{font}&quot;;font-size:1pt"
    return _old_shape(
        'fillcolor="silver" stroked="f"', f'<v:textpath style="{style}" string="{text}"/>'
    )


#: Next to the paragraphs, or around their text.
IN_THE_TEXT: dict[str, Change] = {
    "bookmark": _in_text(f'<w:bookmarkStart w:id="1" w:name="{NAME}"/><w:bookmarkEnd w:id="1"/>'),
    "editor of a part": _in_text(f'<w:permStart w:id="1" w:ed="{BOTH}"/><w:permEnd w:id="1"/>'),
    "code of a field": _in_text(f"<w:r><w:instrText>AUTHOR {BOTH}</w:instrText></w:r>"),
    "deleted code": _in_text(f"<w:r><w:delInstrText>{BOTH}</w:delInstrText></w:r>"),
    "form field": _in_text(
        f'<w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="{BOTH}"/>'
        f'<w:helpText w:val="{BOTH}"/></w:ffData></w:fldChar></w:r>'
    ),
    "caption of a table": _replaced(
        DOCUMENT,
        "</w:tblPr>",
        f'<w:tblCaption w:val="{BOTH}"/><w:tblDescription w:val="{BOTH}"/></w:tblPr>',
    ),
    "author of a list": _replaced(
        DOCUMENT, "<w:tblGrid>", f'<w:numberingChange w:id="1" w:author="{BOTH}"/><w:tblGrid>'
    ),
    "tag that was moved": _in_text(
        f'<w:customXmlMoveFromRangeStart w:id="1" w:author="{BOTH}"/>'
        '<w:customXmlMoveFromRangeEnd w:id="1"/>'
    ),
    "author of a row": _replaced(
        DOCUMENT,
        "<w:tr>",
        f'<w:tr><w:tblPrEx><w:tblPrExChange w:id="1" w:author="{BOTH}"><w:tblPrEx/>'
        "</w:tblPrExChange></w:tblPrEx>",
    ),
    "name of a cell": _replaced(DOCUMENT, "<w:tc>", f'<w:tc w:id="{NAME}">'),
    "header of a cell": _replaced(
        DOCUMENT, "<w:tcPr>", f'<w:tcPr><w:headers><w:header w:val="{BOTH}"/></w:headers>'
    ),
    "unknown style": _in_text(f'<w:r><w:rPr><w:rStyle w:val="{NAME}"/></w:rPr></w:r>'),
    "font": _in_text(f'<w:r><w:rPr><w:rFonts w:ascii="{BOTH}"/></w:rPr></w:r>'),
    "description of a shape": _in_text(_shape(f'descr="{BOTH}" title="{BOTH}"')),
    "description of an old shape": _in_text(
        _old_shape(f'alt="{BOTH}" title="{BOTH}" href="http://{NAME}.example" o:title="{BOTH}"')
    ),
    "link of a shape": _in_text(
        _shape(link=f'<a:hlinkClick xmlns:a="{DRAWING}" r:id="rId90" tooltip="{BOTH}"/>')
    ),
    "extension of a shape": _in_text(
        _shape(link=f'<a:extLst xmlns:a="{DRAWING}"><a:ext uri="{NAME}"/></a:extLst>')
    ),
    "place of a shape": _in_text(_shape().replace("360000", BOTH)),
    "effect of a shape": _in_text(
        _shape().replace("</wps:spPr>", f'<a:effectDag name="{NAME}"/></wps:spPr>')
    ),
    "point of a shape": _in_text(_shape(points=f'<a:gd name="{NAME}" fmla="val 5"/>')),
    "shape of another program": _in_text(_shape(kind=f"urn:{NAME}")),
    "name of an old shape": _in_text(_old_shape(id_=NAME)),
    "other name of an old shape": _in_text(_old_shape(f'o:spid="{NAME}" r:id="{NAME}"')),
    "kind of an old shape": _in_text(_old_shape(f'type="#{NAME}"')),
    "watermark": _in_text(_watermark(BOTH)),
    "font of a watermark": _in_text(_watermark("ENTWURF", font=BOTH)),
    "stray text": _around_text("", BOTH),
    "text without a paragraph": _replaced(
        DOCUMENT, "<w:sectPr", f"<w:r><w:t>{BOTH}</w:t></w:r><w:sectPr"
    ),
    "text in a wrong place": _replaced(DOCUMENT, "<w:tblGrid>", f"<w:tblGrid>{BOTH}"),
    "text of another program": _note_before(DOCUMENT, RUN),
    "XML comment": _in_text(f"<!-- {BOTH} --><?note {BOTH}?>"),
}

IN_OTHER_PARTS: dict[str, Change] = {
    "name of a style": _replaced(STYLES, 'w:val="List Bullet"', f'w:val="{BOTH}"'),
    "id of a style": _all(
        _replaced(STYLES, 'w:styleId="ListNumber"', f'w:styleId="{NAME}"'),
        _replaced(DOCUMENT, 'w:val="ListNumber"', f'w:val="{NAME}"'),
    ),
    "other name of a style": _replaced(
        STYLES, '<w:name w:val="List Bullet"/>', f'<w:aliases w:val="{BOTH}"/>'
    ),
    "style that nobody uses": _replaced(STYLES, 'w:name="Normal"', f'w:name="{BOTH}"'),
    "font of a style": _replaced(
        STYLES, "<w:tblPr>", f'<w:rPr><w:rFonts w:ascii="{BOTH}"/></w:rPr><w:tblPr>'
    ),
    "caption in a style": _replaced(
        STYLES, "<w:tblPr>", f'<w:tblPr><w:tblCaption w:val="{BOTH}"/>'
    ),
    "author in a list": _replaced(
        LISTS,
        "<w:pPr>",
        f'<w:pPr><w:numPr><w:numberingChange w:id="1" w:author="{BOTH}" w:original="{BOTH}"/>'
        "</w:numPr>",
    ),
    "label of a list": _replaced(LISTS, '<w:lvlText w:val="', f'<w:lvlText w:val="{BOTH} '),
    "name of a list": _replaced(LISTS, "<w:multiLevelType", f'<w:name w:val="{BOTH}"/><w:tmpl'),
    "numbers of a list": _replaced(
        LISTS,
        '<w:numFmt w:val="decimal"/>',
        f'<w:numFmt w:val="custom" w:format="{NAME}, {NAME}"/>',
    ),
    "theme": _replaced(THEME, 'name="Office Theme"', f'name="{BOTH}"'),
    "font of the theme": _replaced(THEME, '<a:latin typeface="', f'<a:latin typeface="{BOTH} '),
    "link of the theme": _replaced(
        THEME,
        "<a:lstStyle/>",
        "<a:lstStyle><a:defPPr><a:defRPr>"
        f'<a:hlinkClick xmlns:r="{OFFICE}" r:id="rId1" tooltip="{BOTH}"/>'
        "</a:defRPr></a:defPPr></a:lstStyle>",
    ),
    "list of fonts": _replaced(FONTS, "<w:font ", f'<w:font w:name="{BOTH}"/><w:font '),
    "other name of a font": _replaced(FONTS, "<w:panose1", f'<w:altName w:val="{BOTH}"/><w:sig'),
    "sign for decimals": _replaced(
        SETTINGS, '<w:decimalSymbol w:val="."', f'<w:decimalSymbol w:val="{BOTH}"'
    ),
    "variables": _in_settings(f'<w:docVars><w:docVar w:name="{BOTH}" w:val="{BOTH}"/></w:docVars>'),
    "names for captions": _in_settings(f'<w:captions><w:caption w:name="{BOTH}"/></w:captions>'),
    "form letter": _in_settings(f'<w:mailMerge><w:dataSource w:name="{BOTH}"/></w:mailMerge>'),
    "name of a setting": _compatibility(name=NAME),
    "address of a setting": _compatibility(uri=f"urn:{NAME}"),
    "value of a setting": _compatibility(value=NAME),
    "note in the styles": _note_before(STYLES, "<w:tblPr>"),
    "note in the lists": _note_before(LISTS, "<w:pPr>"),
    "note in the settings": _note_before(SETTINGS, "<w:compatSetting"),
    "note in the theme": _note_before(THEME, "<a:clrScheme"),
    "note in the list of fonts": _note_before(FONTS, "<w:panose1"),
    "header that nobody uses": _with_part(
        "word/header7.xml",
        "header",
        f"<w:hdr {WORD}><w:p><w:r><w:t>{BOTH}</w:t></w:r></w:p></w:hdr>",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml",
    ),
    "properties": _properties,
}

#: Also here the copy has to be clean, but its check does not look at them. They are not part of
#: a text or its look, so the export never takes them over from the source.
NOT_CHECKED: dict[str, Change] = {
    "target of a link": _all(
        _related("hyperlink", f"mailto:{NAME}@example.org", 'TargetMode="External"'),
        _around_text(f'<w:hyperlink r:id="rId90" w:tooltip="{BOTH}">', "</w:hyperlink>"),
    ),
    "target of a link in a header": lambda parts: parts.update(
        {
            "word/_rels/header1.xml.rels": _relations(
                f'<Relationship Id="rId1" Type="{OFFICE}/hyperlink"'
                f' Target="https://{NAME}.example" TargetMode="External"/>'
            )
        }
    ),
    "smart tag": _around_text(
        f'<w:smartTag w:uri="{BOTH}" w:element="PersonName"><w:smartTagPr>'
        f'<w:attr w:name="{BOTH}" w:val="{BOTH}"/></w:smartTagPr>',
        "</w:smartTag>",
    ),
    "field": _around_text(f'<w:fldSimple w:instr="AUTHOR {BOTH}">', "</w:fldSimple>"),
    "XML tag": _around_text(f'<w:customXml w:uri="{BOTH}" w:element="{NAME}">', "</w:customXml>"),
    "language": _in_text(f'<w:r><w:rPr><w:lang w:val="{BOTH}"/></w:rPr></w:r>'),
    "comment before the text": _replaced(DOCUMENT, "<w:document", f"<!-- {BOTH} --><w:document"),
    "namespace": _replaced(DOCUMENT, "<w:document", f'<w:document xmlns:{NAME}="urn:{NAME}"'),
    "namespace of the fonts": _replaced(FONTS, "<w:fonts", f'<w:fonts xmlns:{NAME}="urn:x"'),
    "rules for other programs": _all(
        _replaced(DOCUMENT, 'mc:Ignorable="', f'mc:Ignorable="{NAME} '),
        _replaced(
            DOCUMENT,
            "<w:document",
            f'<w:document xmlns:{NAME}="urn:x" mc:ProcessContent="{NAME}:x"'
            ' mc:MustUnderstand="w14"',
        ),
    ),
    "spaces": _replaced(DOCUMENT, "<w:tblGrid>", f'<w:tblGrid xml:space="{BOTH}">'),
    "attribute of another program": _in_text(f'<w:r xmlns:x="urn:x" x:note="{BOTH}"/>'),
    "drawing with a pen": _in_text(_old_shape(inside=f'<o:ink i="{NAME}"/>')),
    "diagram": _in_text(
        _old_shape(
            inside=f'<o:diagram><o:relationtable><o:rel idsrc="#{NAME}"/></o:relationtable>'
            "</o:diagram>"
        )
    ),
    "wrong sign": _in_text(f'<w:r><w:sym w:font="Wingdings" w:char="{NAME}"/></w:r>'),
    "signs of a font": _replaced(FONTS, "<w:charset ", f'<w:charset w:characterSet="{BOTH}" '),
    "choice for another program": _in_text(
        f'<w:r><mc:AlternateContent xmlns:x="urn:{NAME}"><mc:Choice Requires="x"><w:tab/>'
        "</mc:Choice></mc:AlternateContent></w:r>"
    ),
    "protection": _in_settings(
        f'<w:documentProtection w:edit="readOnly" w:enforcement="1" w:hash="{NAME}"/>'
    ),
    "template": _all(
        lambda parts: parts.update(
            {
                "word/_rels/settings.xml.rels": _relations(
                    f'<Relationship Id="rId1" Type="{OFFICE}/attachedTemplate"'
                    f' Target="file:///C:/{NAME}.dotx" TargetMode="External"/>'
                )
            }
        ),
        _in_settings('<w:attachedTemplate r:id="rId1"/>'),
    ),
    "people": _with_part(
        "word/people.xml",
        "http://schemas.microsoft.com/office/2011/relationships/people",
        f'<w15:people xmlns:w15="{LATER_WORD}"><w15:person w15:author="{BOTH}"/></w15:people>',
    ),
    "building blocks": _with_part(
        "word/glossary/document.xml", "glossaryDocument", f"<glossary>{BOTH}</glossary>"
    ),
    "data of other programs": _with_part(
        "customXml/item2.xml", "customXml", f"<customer>{BOTH}</customer>"
    ),
    "relation of another program": _with_part("word/x.xml", f"urn:{NAME}", "<x/>"),
    "name of a part": _renamed_header,
    "id of a part": _other_ids,
}

PLACES = IN_THE_TEXT | IN_OTHER_PARTS | NOT_CHECKED


def _export(
    source: Path,
    *values: str,
    document: ExtractedDocument | None = None,
    repetition: Repetition = Repetition.WORD,
) -> Path:
    """Masks these values in all paragraphs, as the app does."""

    document = document or _extract(source)
    output, cursor, applied = "", 0, []
    pattern = "|".join(map(re.escape, values or (VALUE,)))
    for number, match in enumerate(re.finditer(pattern, document.text)):
        output += document.text[cursor : match.start()]
        applied.append(
            AppliedFinding(
                finding_id=f"f-{number}",
                kind=FindingKind.CONFIRMED,
                entity_type="PERSON",
                source="test",
                score=1.0,
                mode=ProcessingMode.TOKEN_DETERMINISTIC,
                reversibility=Reversibility.VAULT,
                original_start=match.start(),
                original_end=match.end(),
                output_start=len(output),
                output_end=len(output) + len(CODE),
                repetition=repetition,
            )
        )
        output, cursor = output + CODE, match.end()
    result = export_processed_document(
        source,
        source.with_name("saved.docx"),
        document=document,
        source_text=document.text,
        processing=DocumentEdits(output + document.text[cursor:], tuple(applied)),
    )
    return result.path


def _names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return archive.namelist()


def _part(path: Path, name: str) -> str:
    with zipfile.ZipFile(path) as archive:
        return archive.read(name).decode("utf-8", "replace")


def _all_xml(path: Path) -> str:
    return "\n".join(name + _part(path, name) for name in _names(path))


def _texts(path: Path) -> list[str]:
    return [unit.text for unit in docx_units(Document(path))]


def _undeclared_prefixes(path: Path) -> list[str]:
    """Word does not open a file that names the prefix of an XML schema without its address."""

    undeclared = []
    for name in _names(path):
        for element in etree.fromstring(_part(path, name).encode()).iter("*"):
            for attribute in (f"{{{COMPATIBILITY}}}Ignorable", "Requires"):
                prefixes = element.get(attribute, "").split()
                undeclared += [prefix for prefix in prefixes if prefix not in element.nsmap]
    return undeclared


# -- What does not stay ----------------------------------------------------------------


@pytest.mark.parametrize("place", PLACES)
def test_text_outside_of_the_paragraphs_does_not_stay(tmp_path: Path, place: str) -> None:
    source = _docx(tmp_path / "source.docx", PLACES[place])
    assert SECRET in _all_xml(source)
    saved = _export(source)
    assert SECRET not in _all_xml(saved)
    assert "Meier" not in _all_xml(saved)
    assert _texts(saved) == SAVED
    assert STYLES in _names(saved)
    assert not _undeclared_prefixes(saved)
    # The app opens the copy again to restore the names.
    assert CODE in _extract(saved).text


@pytest.mark.parametrize("place", IN_THE_TEXT | IN_OTHER_PARTS)
def test_the_check_finds_a_masked_value_that_is_left(tmp_path: Path, place: str) -> None:
    path = _docx(tmp_path / "saved.docx", PLACES[place])
    masked = MaskedPlace(0, len("Meier"), CODE, Repetition.ANYWHERE)
    with pytest.raises(ExportError, match="versteckten Text"):
        _verify_docx_copy(BytesIO(path.read_bytes()), _texts(path), ReviewedText("Meier", [masked]))


def test_a_copy_only_has_the_parts_for_its_pages(tmp_path: Path) -> None:
    saved = _export(_docx(tmp_path / "source.docx", *(PLACES[p] for p in ("people", "watermark"))))
    assert set(_names(saved)) == {
        *(TYPES, "_rels/.rels", "docProps/core.xml", RELATIONS, DOCUMENT, HEADER),
        *(STYLES, LISTS, SETTINGS, THEME, FONTS),
        # python-docx adds the other kinds of headers and footers, which are empty.
        *(f"word/{name}.xml" for name in ("header2", "header3", "footer1", "footer2", "footer3")),
    }
    # Word gives every session of editing a number.
    assert "rsid" not in _all_xml(saved)


# -- What stays ------------------------------------------------------------------------


def test_styles_keep_their_look_and_get_neutral_names(tmp_path: Path) -> None:
    source = tmp_path / "source.docx"
    document = Document()
    own = document.styles.add_style(f"Kanzlei {VALUE}", WD_STYLE_TYPE.PARAGRAPH)
    own.base_style, own.font.bold, own.font.size = document.styles["Quote"], True, Pt(17)
    other = document.styles.add_style(f"Beilage {SECRET}", WD_STYLE_TYPE.PARAGRAPH)
    other.base_style = own
    document.add_paragraph(f"Klage von {VALUE}", style=own)
    document.add_paragraph("Beilagen", style=other)
    document.add_paragraph("Beweise", style="Heading 2")
    document.add_table(1, 1, style="Light Grid Accent 1").cell(0, 0).text = "Zelle"
    document.save(source)

    path = _export(source)
    saved = Document(path)
    first, second, third = saved.paragraphs
    assert first.style.name == "Style1"
    assert (first.style.font.bold, first.style.font.size) == (True, Pt(17))
    assert first.style.base_style.name == "Quote"
    assert (second.style.name, second.style.base_style.name) == ("Style2", "Style1")
    assert third.style.name == "Heading 2"
    assert saved.tables[0].style.name == "Light Grid Accent 1"
    assert saved.styles["Heading 2"].next_paragraph_style.name == "Normal"
    # Tells Word which of its own styles it offers.
    assert '<w:lsdException w:name="heading 1"' in _part(path, STYLES)


@pytest.mark.parametrize(
    ("name", "stays"),
    [
        ("Table Web 3", True),
        ("Medium Shading 1 Accent 2", True),
        ("Kanzlei", False),
        # Could be a phone number.
        ("Heading 06 64 12 34", False),
        ("§§", False),
        ("", False),
    ],
)
def test_only_styles_of_word_keep_their_name(tmp_path: Path, name: str, stays: bool) -> None:
    source = _docx(
        tmp_path / "source.docx",
        _replaced(STYLES, 'w:val="List Bullet"', f'w:val="{name}"'),
        # Damaged, but Word opens it.
        _replaced(STYLES, 'w:val="List Bullet 2"', 'w:val="List Number"'),
    )
    styles = _part(_export(source), STYLES)
    assert (f'<w:name w:val="{name}"/>' in styles) is stays
    assert '<w:name w:val="Style1"/>' in styles
    ids = re.findall(r'w:styleId="(.*?)"', styles)
    assert len(ids) == len(set(ids)) and all(ids)


@pytest.mark.parametrize(
    ("label", "saved"),
    [
        ("%1.", "%1."),
        ("§ %1 Abs. %2", "§ %1 Abs. %2"),
        ("Artikel %1:", "Artikel %1:"),
        ("Exhibit %1 –", "Exhibit %1 –"),
        ("Kundennummer\u00a0%1", "Kundennummer\u00a0%1"),
        # The paragraphs show these words as well.
        ("Rechnung %1", "Rechnung %1"),
        (f"Zeuge {SECRET} %1:", "Zeuge %1:"),
        (f"{VALUE} %1", " %1"),
        # Every word is usual, but together they are the name of a company.
        ("Teil Kopie %1", "%1"),
    ],
)
def test_the_label_of_a_list_keeps_its_usual_words(tmp_path: Path, label: str, saved: str) -> None:
    source = _docx(
        tmp_path / "source.docx",
        _replaced(LISTS, 'w:val="%1."', f'w:val="{label}"'),
        _replaced(DOCUMENT, "in Wien", "in der Teil Kopie"),
    )
    assert f'<w:lvlText w:val="{saved}"/>' in _part(_export(source, VALUE, "Teil Kopie"), LISTS)


@pytest.mark.parametrize(
    ("numbers", "stays"), [("001, 002, 003, ...", True), ("4711, 4712, 4713, ...", False)]
)
def test_the_numbers_of_a_list_can_have_zeros(tmp_path: Path, numbers: str, stays: bool) -> None:
    own = f'<w:numFmt w:val="custom" w:format="{numbers}"/>'
    usual = '<w:numFmt w:val="decimal"/>'
    source = _docx(tmp_path / "source.docx", _replaced(LISTS, usual, own))
    lists = _part(_export(source, "4711"), LISTS)
    assert re.findall("<w:numFmt .*?/>", lists)[0] == (own if stays else usual)


@pytest.mark.parametrize(
    ("text", "stays"),
    [
        ("ENTWURF", True),
        ("Streng vertraulich – nicht kopieren", True),
        ("CONFIDENTIAL", True),
        ("Rechnung 4711", True),
        (f"Kanzlei {SECRET}", False),
        (f"Kopie für {VALUE}", False),
    ],
)
def test_a_watermark_stays_if_it_has_usual_words(tmp_path: Path, text: str, stays: bool) -> None:
    saved = _export(_docx(tmp_path / "source.docx", _in_text(_watermark(text))))
    assert (f'string="{text}"' in _part(saved, DOCUMENT)) is stays


@pytest.mark.parametrize(
    ("font", "stays"),
    [("Georgia", True), ("Kanzlei Sans", True), ("Meier Sans", False), (VALUE, False)],
)
def test_a_font_stays_unless_it_is_called_like_a_masked_name(
    tmp_path: Path, font: str, stays: bool
) -> None:
    run = f'<w:r><w:rPr><w:b/><w:rFonts w:ascii="{font}"/></w:rPr><w:t>Rechnung 4711</w:t></w:r>'
    saved = _export(
        _docx(
            tmp_path / "source.docx",
            _replaced(DOCUMENT, RUN, run),
            _replaced(
                FONTS,
                "<w:font ",
                f'<w:font w:name="{font}"><w:altName w:val="Times New Roman"/></w:font><w:font ',
            ),
            _replaced(THEME, 'typeface="Calibri"', f'typeface="{font}"'),
        ),
        VALUE,
        "Meier",
    )
    [text] = [item for item in Document(saved).paragraphs if item.text == "Rechnung 4711"]
    assert (text.runs[0].font.name, text.runs[0].font.bold) == (font if stays else None, True)
    # The other name tells Word what to take if the font is missing.
    entry = f'<w:font w:name="{font}"><w:altName w:val="Times New Roman"/></w:font>'
    assert (entry in _part(saved, FONTS)) is stays
    # The theme always needs a font.
    assert f'<a:latin typeface="{font if stays else ""}"/>' in _part(saved, THEME)


def test_the_letters_of_a_font_stay(tmp_path: Path) -> None:
    """An author can put a font into the file, for devices that do not have it."""

    fonts, relations, letters = "", "", {}
    for font, number in (("Kanzlei Sans", "rId7"), ("Ungenutzt", "rId8")):
        fonts += (
            f'<w:font w:name="{font}"><w:embedRegular r:id="{number}"/>'
            '<w:embedBold r:id="rId9"/><w:embedItalic r:id="rId10"/></w:font>'
        )
        target = f"fonts/{NAME}{number}.odttf"
        relations += f'<Relationship Id="{number}" Type="{OFFICE}/font" Target="{target}"/>'
        letters[f"word/{target}"] = font.encode()
    link = f'Target="https://{NAME}.example/x" TargetMode="External"'
    relations += f'<Relationship Id="rId10" Type="{OFFICE}/font" {link}/>'
    letters["word/_rels/fontTable.xml.rels"] = _relations(relations)
    letters[f"word/fonts/_rels/{NAME}rId7.odttf.rels"] = _relations(
        f'<Relationship Id="rId1" Type="{OFFICE}/hyperlink" {link}/>'
    )
    run = '<w:r><w:rPr><w:rFonts w:ascii="Kanzlei Sans"/></w:rPr><w:t>Rechnung 4711</w:t></w:r>'
    default = '<Default Extension="odttf" ContentType="application/x-font"/>'
    saved = _export(
        _docx(
            tmp_path / "source.docx",
            _replaced(DOCUMENT, RUN, run),
            _replaced(FONTS, "<w:font ", f"{fonts}<w:font "),
            _replaced(TYPES, "<Override", f"{default}<Override"),
            lambda parts: parts.update(letters),
        )
    )
    assert [name for name in _names(saved) if "/fonts/" in name] == ["word/fonts/font1.odttf"]
    assert _part(saved, "word/fonts/font1.odttf") == "Kanzlei Sans"
    expected = '<w:font w:name="Kanzlei Sans"><w:embedRegular r:id="rId1"/></w:font>'
    assert expected in _part(saved, FONTS)
    assert SECRET not in _all_xml(saved)


def test_a_picture_in_the_theme_becomes_a_color(tmp_path: Path) -> None:
    fills = "<a:bgFillStyleLst>"
    picture = f'<a:blipFill><a:blip xmlns:r="{OFFICE}" r:embed="rId1"/></a:blipFill>'
    saved = _export(_docx(tmp_path / "source.docx", _replaced(THEME, fills, f"{fills}{picture}")))
    theme = re.sub(r">\s+<", "><", _part(saved, THEME))
    assert f'{fills}<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>' in theme
    assert "blip" not in theme


def test_an_old_shape_still_finds_its_kind(tmp_path: Path) -> None:
    kind = f'<v:shapetype id="{NAME}" path="m,l,21600r21600,l21600,xe"/>'
    shape = f'<v:shape id="Linie1" type="#{NAME}"/>'
    usual = '<v:shape id="_x0000_s1026" type="#_x0000_t136"/>'
    run = f"<w:r><w:pict>{kind}{shape}</w:pict></w:r><w:r><w:pict>{usual}</w:pict></w:r>"
    document = _part(_export(_docx(tmp_path / "source.docx", _in_text(run))), DOCUMENT)
    assert re.findall(r'<v:shapetype id="(\w+)"', document) == ["Shape1"]
    assert '<v:shape id="Shape2" type="#Shape1"/>' in document
    assert usual in document


def _for_all_versions(shape: str) -> str:
    """The way in which Word writes a shape: once more for its versions before 2010."""

    old = _old_shape().replace("<w:r>", "").replace("</w:r>", "")
    return shape.replace("<w:r>", '<w:r><mc:AlternateContent><mc:Choice Requires="wps">').replace(
        "</w:r>", f"</mc:Choice><mc:Fallback>{old}</mc:Fallback></mc:AlternateContent></w:r>"
    )


def test_a_letterhead_keeps_its_line_and_its_theme(tmp_path: Path) -> None:
    line = _for_all_versions(_shape(points='<a:gd name="adj1" fmla="val 5"/>'))
    saved = _export(_docx(tmp_path / "source.docx", _replaced(HEADER, "<w:r>", f"{line}<w:r>")))
    header = _part(saved, HEADER)
    assert header.count('<mc:Choice Requires="wps"><w:drawing>') == 1
    assert header.count("<mc:Fallback><w:pict><v:shape ") == 1
    assert "<wp:align>left</wp:align>" in header
    assert "<wp:posOffset>360000</wp:posOffset>" in header
    assert '<wp:extent cx="900000" cy="9000"/>' in header
    assert 'name="adj1" fmla="val 5"' in header
    assert 'name="Shape1"' in header
    theme = _part(saved, THEME)
    assert '<a:latin typeface="Calibri"/>' in theme
    assert '<a:accent1><a:srgbClr val="4F81BD"/></a:accent1>' in re.sub(r">\s+<", "><", theme)


@pytest.mark.parametrize("part", [DOCUMENT, HEADER])
def test_a_freeform_shape_keeps_its_path(tmp_path: Path, part: str) -> None:
    geometry = (
        '<a:custGeom><a:pathLst><a:path w="100" h="10">'
        '<a:moveTo><a:pt x="0" y="0"/></a:moveTo>'
        '<a:lnTo><a:pt x="100" y="10"/></a:lnTo>'
        "</a:path></a:pathLst></a:custGeom>"
    )
    shape = _for_all_versions(_shape(geometry=geometry))
    source = _docx(tmp_path / "source.docx", _replaced(part, "<w:r>", f"{shape}<w:r>"))
    saved = _export(source)
    assert _texts(saved) == SAVED
    assert geometry in _part(saved, part)


def test_a_shape_only_loses_its_notes(tmp_path: Path) -> None:
    link = f'<a:hlinkClick xmlns:a="{DRAWING}" r:id="rId90"/>'
    shapes = _shape(f'descr="{BOTH}"', link=link) + _old_shape(f'o:spid="{NAME}" r:id="{NAME}"')
    document = _part(_export(_docx(tmp_path / "source.docx", _in_text(shapes))), DOCUMENT)
    assert '<wp:docPr id="7" name="Shape1"/>' in document
    assert '<v:shape id="Shape2" style="width:90pt;height:1pt"/>' in document


def test_a_shape_that_only_another_program_knows_goes(tmp_path: Path) -> None:
    shape = _for_all_versions(_shape()).replace('Requires="wps"', 'xmlns:x="urn:x" Requires="x"')
    document = _part(_export(_docx(tmp_path / "source.docx", _in_text(shape))), DOCUMENT)
    assert "AlternateContent" not in document


def test_a_number_only_stays_as_the_place_of_a_shape(tmp_path: Path) -> None:
    phone = "06641234567"
    changes = _replaced(DOCUMENT, "<w:tblGrid>", f"<w:tblGrid>{phone}"), _in_text(_shape())
    document = _part(_export(_docx(tmp_path / "source.docx", *changes)), DOCUMENT)
    assert phone not in document
    assert "<wp:posOffset>360000</wp:posOffset>" in document


def test_spaces_and_languages_stay(tmp_path: Path) -> None:
    runs = (
        '<w:r><w:rPr><w:lang w:val="de-AT"/></w:rPr><w:t xml:space="preserve">Rechnung </w:t></w:r>'
        "<w:r><w:t>4711</w:t></w:r>"
    )
    source = _docx(tmp_path / "source.docx", _replaced(DOCUMENT, RUN, runs))
    assert runs in _part(_export(source), DOCUMENT)


def test_pages_and_settings_stay(tmp_path: Path) -> None:
    source = tmp_path / "source.docx"
    document = Document()
    document.add_paragraph(VALUE)
    document.settings.odd_and_even_pages_header_footer = True
    first = document.sections[0]
    first.different_first_page_header_footer = True
    first.first_page_header.paragraphs[0].text = "Titelseite"
    first.even_page_footer.paragraphs[0].text = "Gerade Seite"
    second = document.add_section()
    second.orientation, second.page_width = WD_ORIENT.LANDSCAPE, second.page_height
    second.header.is_linked_to_previous = False
    second.header.paragraphs[0].text = "Anlage"
    document.save(source)

    saved = Document(_export(source))
    first, second = saved.sections
    assert saved.settings.odd_and_even_pages_header_footer
    assert first.different_first_page_header_footer
    assert first.first_page_header.paragraphs[0].text == "Titelseite"
    assert first.even_page_footer.paragraphs[0].text == "Gerade Seite"
    assert second.orientation == WD_ORIENT.LANDSCAPE
    assert second.header.paragraphs[0].text == "Anlage"
    settings = _part(tmp_path / "saved.docx", SETTINGS)
    assert 'w:name="compatibilityMode"' in settings
    assert '<w:decimalSymbol w:val="."/><w:listSeparator w:val=","/>' in settings


@pytest.mark.parametrize(
    "value",
    [
        *("1", "a", "e", "o", "s", "en", "Normal", "Table", "Heading", "Light", "Office", "Arial"),
        *("Accent", "Style"),
    ],
)
def test_words_of_the_file_format_raise_no_false_alarm(tmp_path: Path, value: str) -> None:
    """A marked "1" is in the name of a style such as "Heading 1", but nobody reads it there."""

    source = _docx(
        tmp_path / "source.docx",
        _in_settings('<w:themeFontLang w:val="en-US"/>'),
        PLACES["name of a style"],
        _in_text(_shape(f'descr="{BOTH}"', points='<a:gd name="adj1" fmla="val 5"/>')),
        _in_text('<w:r><w:pict><v:shape id="_x0000_s1026" type="#_x0000_t136"/></w:pict></w:r>'),
        _in_text(_watermark("ENTWURF", font="Arial")),
        # A bullet.
        _replaced(LISTS, 'w:val="%1."', 'w:val="o"'),
        _replaced(DOCUMENT, "Rechnung 4711", f"Nr. {value}"),
    )
    saved = _export(source, value, repetition=Repetition.ANYWHERE)
    assert f"Nr. {CODE}" in _texts(saved)
    assert {STYLES, LISTS, THEME} <= set(_names(saved))
    assert '<w:lvlText w:val="o"/>' in _part(saved, LISTS)
    watermark = re.search(r'<v:shape .*string="ENTWURF".*</v:shape>', _part(saved, DOCUMENT))
    if value in ("e", "en"):
        assert watermark is None
    else:
        assert watermark is not None and "font-family:&quot;Arial&quot;" in watermark[0]


# -- Damaged files ---------------------------------------------------------------------


def _other_kind(kind: str) -> Change:
    return _replaced(RELATIONS, f'Type="{OFFICE}/{kind}"', 'Type="urn:other"')


#: python-docx reads the paragraphs of these files, so the review shows them.
DAMAGED: dict[str, Change] = {
    "theme": lambda parts: parts.update({THEME: parts[THEME][:300]}),
    "list of fonts": lambda parts: parts.update({FONTS: b""}),
    "header with a wrong relation": _other_kind("header"),
    "lists with a wrong relation": _other_kind("numbering"),
    "relation without a type": _replaced(RELATIONS, f'Type="{OFFICE}/theme"', ""),
    "settings of an unknown type": _replaced(TYPES, "settings+xml", "other+xml"),
    "style without a name": _replaced(STYLES, '<w:name w:val="List Number"/>', ""),
    "style without an id": _replaced(STYLES, ' w:styleId="ListNumber"', ""),
    "two styles with one name": _replaced(STYLES, 'w:val="List Bullet"', 'w:val="List Number"'),
    "label without a text": _replaced(LISTS, ' w:val="%1."', ""),
    "list of fonts from the internet": _all(
        _other_kind("fontTable"),
        _related("fontTable", "https://example.org/fonts.xml", 'TargetMode="External"'),
    ),
    "styles with a second relation": _replaced(
        RELATIONS, 'Target="webSettings.xml"', 'Target="styles.xml"'
    ),
}


@pytest.mark.parametrize("part", DAMAGED)
def test_a_damaged_part_does_not_prevent_saving(tmp_path: Path, part: str) -> None:
    saved = _export(_docx(tmp_path / "source.docx", DAMAGED[part]))
    assert _texts(saved) == SAVED
    assert STYLES in _names(saved)


@pytest.mark.parametrize(
    "step", ["styles", "lists", "settings", "theme", "font_table", "_can_stay"]
)
def test_the_paragraphs_are_saved_if_their_look_cannot_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    def fail(*_args: object) -> None:
        raise ValueError("not possible")

    source = _docx(
        tmp_path / "source.docx",
        _replaced(DOCUMENT, RUN, RUN.replace("<w:r>", "<w:r><w:rPr><w:b/></w:rPr>")),
        _replaced(DOCUMENT, "Punkt eins</w:t></w:r>", "Punkt eins</w:t></w:r>" + _watermark(BOTH)),
        PLACES["name of a style"],
    )
    monkeypatch.setattr(docx_hidden._Cleaner, step, fail)
    saved = _export(source)
    assert _texts(saved) == SAVED
    assert Document(saved).paragraphs[1].runs[0].bold
    assert SECRET not in _all_xml(saved)
    assert not {STYLES, LISTS, SETTINGS, THEME, FONTS} & set(_names(saved))


# -- Drafts of earlier versions --------------------------------------------------------


def _extracted_before(path: Path, monkeypatch: pytest.MonkeyPatch) -> ExtractedDocument:
    """The document as earlier versions of the app read it."""

    def as_before(source: object) -> object:
        return open_docx(source, as_before=True)

    with monkeypatch.context() as patch:
        patch.setattr("presidio_sidecar.extraction.extractor.open_docx", as_before)
        return _extract(path)


@pytest.mark.parametrize(
    "xml",
    [
        f'<w:smartTag w:uri="u" w:element="e"><w:r><w:t>{SECRET}</w:t></w:r></w:smartTag>',
        f'<w:fldSimple w:instr="TITLE"><w:r><w:t>{SECRET}</w:t></w:r></w:fldSimple>',
        f"<m:oMath><m:r><m:t>{SECRET}</m:t></m:r></m:oMath>",
        f'<w:hyperlink w:anchor="a"><w:hyperlink w:anchor="b"><w:r><w:t>{SECRET}</w:t></w:r>'
        "</w:hyperlink></w:hyperlink>",
    ],
    ids=["smart tag", "field", "formula", "link in a link"],
)
def test_a_review_of_an_earlier_version_can_be_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, xml: str
) -> None:
    """It never showed this text, so nobody could check it. The copy does not contain it."""

    link = '<w:hyperlink w:anchor="a"><w:r><w:t>Zur </w:t></w:r></w:hyperlink>'
    source = _docx(tmp_path / "source.docx", _in_text(xml + link))
    before = _extracted_before(source, monkeypatch)
    assert SECRET not in before.text
    assert SECRET in _extract(source).text
    saved = _export(source, document=before)
    assert _texts(saved) == [text.replace("Rechnung", "Zur Rechnung") for text in SAVED]
    assert SECRET not in _all_xml(saved)


def test_a_shape_with_text_does_not_stay(tmp_path: Path) -> None:
    """The import refuses it, but earlier versions did not notice it."""

    source = _docx(tmp_path / "source.docx")
    reviewed = _extract(source)
    text = f'<a:p xmlns:a="{DRAWING}"><a:r><a:t>{BOTH}</a:t></a:r></a:p>'
    saved = _export(_changed(source, _in_text(_shape(link=text))), document=reviewed)
    assert "<w:drawing" not in _part(saved, DOCUMENT)
    assert CODE in _extract(saved).text


def test_a_file_with_another_text_than_the_review_is_not_saved(tmp_path: Path) -> None:
    source = _docx(tmp_path / "source.docx")
    reviewed = _extract(source)
    _changed(source, _replaced(DOCUMENT, "Graz", SECRET))
    with pytest.raises(ExportError, match="passt nicht zur Pruefung"):
        _export(source, document=reviewed)
    assert not (tmp_path / "saved.docx").exists()
