"""Text units of a DOCX file – one pass for extraction, export, and preview.

A text unit is a paragraph: in body text (``body/p:N``), in a table cell
(``body/t:N/r:R/c:C/p:P``, nested further), or in a header or footer
(``part:word/header1.xml/p:N``). The extraction assembles the source text
from the units, the export finds the paragraph to change via the same
``target_id``, and the preview copy of the review view places a bookmark
at the start of each unit. To ensure all three see the same order and IDs,
there is only this one pass.

Text of a paragraph is the run view of python-docx (runs and runs in
hyperlinks, ``w:tab`` as ``\\t``, ``w:br`` as ``\\n``) and the text of its
formulas; the offsets of the replacements refer to exactly this text.
python-docx does not see text inside of smart tags or simple fields. So
all three open a file with :func:`open_docx`, which takes them away.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any, Final

from .models import SegmentKind

_COMPATIBILITY: Final = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_STORY_ATTRIBUTES = (
    "header",
    "first_page_header",
    "even_page_header",
    "footer",
    "first_page_footer",
    "even_page_footer",
)


#: Word shows the text inside of these like any other. Links are here because they can be in
#: one of the others, and the others in them.
_AROUND_TEXT: Final = ("hyperlink", "smartTag", "customXml", "fldSimple", "dir", "bdo")
_ABOUT_THEMSELVES: Final = frozenset({"smartTagPr", "customXmlPr", "fldData"})
#: What holds the picture in a drawing, and in a shape of older versions of Word.
_PICTURES: Final = frozenset({"blip", "imagedata"})
#: The letters of these fonts are pictures, such as a box to tick.
_PICTURE_FONT: Final = re.compile(r"symbol|ding|marlett|mt extra", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class DocxUnit:
    """A paragraph in extraction order.

    ``separator`` is the delimiter *within a table* (``\\t`` between cells of
    a row, ``\\n`` otherwise). For paragraphs and the first unit of a table
    it is empty; there the extraction separates with a line break once text
    already precedes it (:meth:`joined_separator`).
    """

    text: str
    target_id: str
    kind: SegmentKind
    paragraph: Any
    separator: str = ""

    def joined_separator(self, has_text: bool) -> str:
        if self.separator:
            return self.separator
        return "\n" if has_text else ""


def open_docx(source: Any, *, as_before: bool = False) -> Any:
    """Opens a Word file so that all text that Word shows is in the runs of its paragraphs.

    Earlier versions of the app did not see the text inside of smart tags, simple fields and
    formulas. ``as_before`` leaves it out, for a review that has never shown it.
    """

    from docx import Document
    from docx.oxml.ns import qn

    document = Document(source)
    tags = [qn(f"w:{name}") for name in (*_AROUND_TEXT, "ruby", "sym")]
    tags.append(f"{{{_COMPATIBILITY}}}AlternateContent")
    if as_before:
        tags += (qn("m:oMathPara"), qn("m:oMath"))
    link = qn("w:hyperlink")
    for part in document.part.package.iter_parts():
        root = getattr(part, "element", None)
        if root is None:
            continue
        # The inner ones first, so that they can still see what is around them.
        for element in reversed(tuple(root.iter(*tags))):
            content = _shown_content(element)
            if content is not None:
                was_seen = element.tag == link and not any(element.iterancestors(link))
                replace_element(element, content if was_seen or not as_before else [])
        # A formula can only have usual text in a link or a tag.
        for run in tuple(root.iterfind(f".//{qn('m:oMath')}//{qn('w:r')}")):
            run.tag = qn("m:r")
    return document


def _shown_content(element: Any) -> list[Any] | None:
    """What Word shows of an element around some text, or None if it has to stay."""

    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    name = _name(element)
    if name == "AlternateContent":
        # The same content for several programs. The last one is for those that know no other.
        texts = [content for content in element if content.find(f".//{qn('w:t')}") is not None]
        return list(texts[-1]) if texts else None
    if name == "ruby":
        runs = element.iterfind(f"{qn('w:rubyBase')}/{qn('w:r')}")
        return [child for run in runs for child in run if child.tag != qn("w:rPr")]
    if name == "sym":
        character = _character(element.get(qn("w:char"), ""))
        if not character.isprintable() or _PICTURE_FONT.search(element.get(qn("w:font"), "")):
            return None
        text = OxmlElement("w:t")
        text.text = character
        return [text]
    return [child for child in element if _name(child) not in _ABOUT_THEMSELVES]


def replace_element(element: Any, content: list[Any]) -> None:
    """Puts other elements in the place of this one."""

    parent = element.getparent()
    place = parent.index(element)
    parent[place : place + 1] = content


def _name(element: Any) -> str:
    """The name of an element without its namespace. A comment has a function as its tag."""

    return str(element.tag).rpartition("}")[2]


def _character(code: str) -> str:
    """The character with this number. A wrong number gives a line break, which is no sign."""

    try:
        return chr(int(code, 16))
    except (ValueError, OverflowError):
        return "\n"


class _FormulaRun:
    """A piece of a formula, with the same view of its text as a run of python-docx."""

    def __init__(self, element: Any) -> None:
        self._r = element

    @property
    def text(self) -> str:
        return "".join(part.text or "" for part in self._parts())

    @text.setter
    def text(self, value: str) -> None:
        first, *others = self._parts()
        first.text = value
        for part in others:
            self._r.remove(part)

    def _parts(self) -> list[Any]:
        return [child for child in self._r if _name(child) == "t"]


def docx_paragraph_runs(paragraph: Any) -> tuple[Any, ...]:
    """Runs of a paragraph, including those in links and formulas – the view for export."""

    from docx.oxml.ns import qn
    from docx.text.run import Run

    runs: list[Any] = []
    for child in paragraph._p:  # noqa: SLF001 - python-docx does not show formulas.
        if child.tag == qn("w:r"):
            runs.append(Run(child, paragraph))
        elif child.tag == qn("w:hyperlink"):
            runs.extend(Run(run, paragraph) for run in child.iterchildren(qn("w:r")))
        elif child.tag in (qn("m:oMath"), qn("m:oMathPara")):
            runs.extend(_FormulaRun(run) for run in child.iter(qn("m:r")))
    return tuple(runs)


def docx_paragraph_text(paragraph: Any) -> str:
    return "".join(run.text for run in docx_paragraph_runs(paragraph))


def docx_story_containers(document: Any) -> tuple[tuple[str, Any], ...]:
    """Unique header and footer parts with their ID prefix."""

    containers: list[tuple[str, Any]] = []
    seen_parts: set[str] = set()
    for section in document.sections:
        for attribute in _STORY_ATTRIBUTES:
            container = getattr(section, attribute)
            part_name = str(container.part.partname).lstrip("/")
            if part_name in seen_parts:
                continue
            seen_parts.add(part_name)
            containers.append((f"part:{part_name}", container))
    return tuple(containers)


def docx_units(document: Any, *, include_empty: bool = False) -> tuple[DocxUnit, ...]:
    """All text units in extraction order.

    Without ``include_empty`` only paragraphs with text – exactly the segments
    of the extraction. The export also needs the empty ones: a replacement
    can empty a paragraph, and the re-check reads it as empty text.
    Merged cells count once (the first finding wins).
    """

    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    units: list[DocxUnit] = []
    seen_cells: set[object] = set()
    paragraph_index = 0
    table_index = 0
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            paragraph = Paragraph(child, document)
            _append_paragraph(
                units,
                paragraph,
                f"body/p:{paragraph_index}",
                SegmentKind.DOCX_PARAGRAPH,
                include_empty,
            )
            paragraph_index += 1
        elif isinstance(child, CT_Tbl):
            units.extend(
                _table_units(
                    Table(child, document),
                    prefix=f"body/t:{table_index}",
                    seen_cells=seen_cells,
                    include_empty=include_empty,
                )
            )
            table_index += 1

    for prefix, container in docx_story_containers(document):
        for index, paragraph in enumerate(container.paragraphs):
            _append_paragraph(
                units,
                paragraph,
                f"{prefix}/p:{index}",
                SegmentKind.DOCX_PARAGRAPH,
                include_empty,
            )
        for index, table in enumerate(container.tables):
            units.extend(
                _table_units(
                    table,
                    prefix=f"{prefix}/t:{index}",
                    seen_cells=seen_cells,
                    include_empty=include_empty,
                )
            )
    return tuple(units)


def iter_docx_paragraphs(document: Any) -> Iterator[tuple[str, Any]]:
    """``(target_id, paragraph)`` for each paragraph, also empty (Export, Cleanup)."""

    for unit in docx_units(document, include_empty=True):
        yield unit.target_id, unit.paragraph


def _append_paragraph(
    units: list[DocxUnit],
    paragraph: Any,
    target_id: str,
    kind: SegmentKind,
    include_empty: bool,
) -> None:
    text = docx_paragraph_text(paragraph)
    if text or include_empty:
        units.append(DocxUnit(text=text, target_id=target_id, kind=kind, paragraph=paragraph))


def _table_units(
    table: Any,
    *,
    prefix: str,
    seen_cells: set[object],
    include_empty: bool,
) -> list[DocxUnit]:
    """Units of a table: cells row by row, ``\\t`` between cells.

    Empty units (only with ``include_empty``) never carry a delimiter;
    the delimiters depend solely on the units with text.
    """

    units: list[DocxUnit] = []
    table_started = False
    for row_index, row in enumerate(table.rows):
        row_started = False
        for cell_index, cell in enumerate(row.cells):
            # The element itself is kept, not its ``id``: Python may reuse the ID
            # of a shared proxy object.
            cell_element = cell._tc  # noqa: SLF001 - python-docx does not provide a stable ID.
            if cell_element in seen_cells:
                continue
            seen_cells.add(cell_element)
            cell_prefix = f"{prefix}/r:{row_index}/c:{cell_index}"
            cell_units: list[DocxUnit] = []
            cell_has_text = False
            for paragraph_index, paragraph in enumerate(cell.paragraphs):
                text = docx_paragraph_text(paragraph)
                if not text and not include_empty:
                    continue
                cell_units.append(
                    DocxUnit(
                        text=text,
                        target_id=f"{cell_prefix}/p:{paragraph_index}",
                        kind=SegmentKind.DOCX_TABLE_CELL,
                        paragraph=paragraph,
                        separator="\n" if text and cell_has_text else "",
                    )
                )
                cell_has_text = cell_has_text or bool(text)
            for table_index, nested_table in enumerate(cell.tables):
                nested_units = _table_units(
                    nested_table,
                    prefix=f"{cell_prefix}/t:{table_index}",
                    seen_cells=seen_cells,
                    include_empty=include_empty,
                )
                first = _first_with_text(nested_units)
                if first is not None:
                    if cell_has_text:
                        nested_units[first] = replace(nested_units[first], separator="\n")
                    cell_has_text = True
                cell_units.extend(nested_units)

            first = _first_with_text(cell_units)
            if first is not None:
                separator = ""
                if table_started:
                    separator = "\t" if row_started else "\n"
                cell_units[first] = replace(cell_units[first], separator=separator)
                table_started = True
                row_started = True
            units.extend(cell_units)
    return units


_REVISION_NAMES: Final = frozenset(
    {
        "ins",
        "del",
        "delText",
        "moveFrom",
        "moveTo",
        "moveFromRangeStart",
        "moveFromRangeEnd",
        "moveToRangeStart",
        "moveToRangeEnd",
        "customXmlInsRangeStart",
        "customXmlInsRangeEnd",
        "customXmlDelRangeStart",
        "customXmlDelRangeEnd",
        "cellIns",
        "cellDel",
        "cellMerge",
        "conflictIns",
        "conflictDel",
    }
)


def docx_has_revision_markup(document: Any) -> bool:
    """Detect tracked changes that python-docx hides from the review."""

    from docx.oxml.ns import qn

    # DrawingML starts a path with a:moveTo. Word uses w:moveTo for moved text.
    drawing_move_to = qn("a:moveTo")
    for part in document.part.package.parts:
        root = getattr(part, "element", None)
        if root is None:
            continue
        for element in root.iter("*"):
            if element.tag == drawing_move_to:
                continue
            name = _name(element)
            if name in _REVISION_NAMES or name.endswith("PrChange"):
                return True
    return False


def docx_picture_count(document: Any) -> int:
    """How many pictures the paragraphs, headers and footers show.

    The saved copy leaves them out (``docx_hidden.py``): nobody checked what they show.
    """

    from docx.oxml.ns import qn

    fallback = f"{{{_COMPATIBILITY}}}Fallback"
    parts = {document.part, *(item.part for _name, item in docx_story_containers(document))}
    return sum(
        # The fallback is the same picture once more, for older programs.
        next(shape.iterancestors(fallback), None) is None
        and any(_name(element) in _PICTURES for element in shape.iter("*"))
        for part in parts
        for shape in part.element.iter(qn("w:drawing"), qn("w:pict"))
    )


#: Notes that Word creates in every ``footnotes.xml``/``endnotes.xml``: the
#: separator lines above the notes. They carry no text from the document.
_SEPARATOR_NOTE_TYPES = frozenset({"separator", "continuationSeparator", "continuationNotice"})
_NOTE_PARTS = frozenset({"word/footnotes.xml", "word/endnotes.xml"})


def docx_has_notes(document: Any) -> bool:
    """Does the file have real footnotes or endnotes (or references to them)?

    Neither extraction nor export reads notes; a file with notes is therefore
    rejected so that no text remains unverified in the output.
    The separator lines that Word creates even without any note do not count.
    """

    from lxml import etree

    for part in document.part.package.parts:
        in_notes = str(part.partname).casefold().lstrip("/") in _NOTE_PARTS
        root = getattr(part, "element", None)
        if root is None and in_notes:
            # python-docx loads note parts as raw bytes, not as XML.
            try:
                root = etree.fromstring(part.blob, etree.XMLParser(resolve_entities=False))
            except etree.XMLSyntaxError:
                return True
        if root is None:
            continue
        for element in root.iter():
            tag = getattr(element, "tag", "")
            name = tag.rpartition("}")[2] if isinstance(tag, str) else ""
            if name in {"footnoteReference", "endnoteReference"}:
                return True
            if in_notes and name in {"footnote", "endnote"}:
                note_type = element.get(f"{tag.rpartition('}')[0]}}}type")
                if note_type not in _SEPARATOR_NOTE_TYPES:
                    return True
    return False


def _first_with_text(units: list[DocxUnit]) -> int | None:
    return next((index for index, unit in enumerate(units) if unit.text), None)


__all__ = [
    "DocxUnit",
    "docx_has_notes",
    "docx_has_revision_markup",
    "docx_paragraph_runs",
    "docx_picture_count",
    "docx_paragraph_text",
    "docx_story_containers",
    "docx_units",
    "iter_docx_paragraphs",
    "open_docx",
    "replace_element",
]
