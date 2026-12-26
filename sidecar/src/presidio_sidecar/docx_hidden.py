"""Keep out of a saved Word file what is not in its paragraphs.

A Word file contains more text than the review shows: names of bookmarks and styles,
descriptions of tables, the people who wrote comments, building blocks. Nobody could check it
for names. So it is removed or gets a neutral name, and the pages still look the same. A text
that belongs to the look, such as a watermark, only stays if it consists of usual words or if
the paragraphs contain it as well.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping
from contextlib import suppress
from functools import cache
from itertools import count
from typing import Any, Final

from docx.document import Document
from docx.opc.constants import CONTENT_TYPE as CT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.parts.coreprops import CorePropertiesPart
from docx.oxml.ns import qn
from lxml import etree

from .detection.wordlists import LabelWords, load_label_words
from .extraction.docx_units import (
    docx_paragraph_runs,
    docx_story_containers,
    docx_units,
    replace_element,
)
from .hidden_text import ReviewedText

#: The parts that give the paragraphs their look, with their usual names and types. The copy has
#: no other parts except the document, its headers and footers.
_LOOK: Final = {
    RT.STYLES: ("/word/styles.xml", CT.WML_STYLES),
    RT.NUMBERING: ("/word/numbering.xml", CT.WML_NUMBERING),
    RT.SETTINGS: ("/word/settings.xml", CT.WML_SETTINGS),
    RT.THEME: ("/word/theme/theme1.xml", CT.OFC_THEME),
    RT.FONT_TABLE: ("/word/fontTable.xml", CT.WML_FONT_TABLE),
}
_TYPE_OF_FONTS: Final = "application/vnd.openxmlformats-officedocument.obfuscatedFont"

_OF_WORD: Final = re.compile(
    r"\{?(?:http://schemas\.(?:openxmlformats\.org|microsoft\.com)/|urn:schemas-microsoft-com:)"
)
_COMPATIBILITY: Final = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_WORD_XML: Final = qn("w:p").removesuffix("p")
_REFERENCE: Final = qn("r:id").removesuffix("id")
_SPACE: Final = "{http://www.w3.org/XML/1998/namespace}space"
_SHAPE: Final = "{urn:schemas-microsoft-com:vml}shape"

#: Without links and fields, nothing uses a bookmark. The others are notes of Word about people
#: and devices, or content from elsewhere. The import refuses the usual tracked changes.
_NOT_SHOWN: Final = (
    *("bookmarkStart", "bookmarkEnd", "permStart", "permEnd", "proofErr", "numberingChange"),
    *("commentRangeStart", "commentRangeEnd", "commentReference", "annotationRef"),
    *("customXmlMoveFromRangeStart", "customXmlMoveFromRangeEnd"),
    *("customXmlMoveToRangeStart", "customXmlMoveToRangeEnd", "tblPrExChange", "tblGridChange"),
    *("fldChar", "instrText", "delInstrText", "tblCaption", "tblDescription", "headers", "divId"),
    *("altChunk", "subDoc", "contentPart", "object", "control", "movie", "printerSettings"),
)
_SHAPES: Final = ("pict", "drawing", "background")
_STYLE_REFERENCES: Final = (
    *("pStyle", "rStyle", "tblStyle", "basedOn", "next", "link", "styleLink", "numStyleLink"),
)
_FONT_REFERENCES: Final = frozenset(
    {*(qn(f"w:{name}") for name in ("ascii", "hAnsi", "eastAsia", "cs", "font")), "typeface"}
)
#: Settings for the look of the pages. The others are about the work on the file.
_KEPT_SETTINGS: Final = frozenset(
    {
        *("zoom", "view", "displayBackgroundShape", "embedTrueTypeFonts", "embedSystemFonts"),
        *("saveSubsetFonts", "mirrorMargins", "alignBordersAndEdges", "gutterAtTop"),
        *("bordersDoNotSurroundHeader", "bordersDoNotSurroundFooter", "hideSpellingErrors"),
        *("hideGrammaticalErrors", "defaultTabStop", "autoHyphenation", "hyphenationZone"),
        *("consecutiveHyphenLimit", "doNotHyphenateCaps", "evenAndOddHeaders", "listSeparator"),
        *("bookFoldRevPrinting", "bookFoldPrinting", "bookFoldPrintingSheets", "printTwoOnOne"),
        *("noPunctuationKerning", "characterSpacingControl", "strictFirstAndLastChars"),
        *("compat", "mathPr", "themeFontLang", "clrSchemeMapping", "decimalSymbol"),
    }
)
#: Pictures, text and content of other programs in a shape. The import refuses them, but earlier
#: versions of the app did not know all of them.
_REFUSED: Final = frozenset(
    {"blip", "imagedata", "relIds", "chart", "OLEObject", "signatureline", "ink", "t"}
)
#: What a shape says about itself. "gfxdata" is a second copy of the whole shape.
_ABOUT_SHAPES: Final = frozenset(
    {
        *("alt", "althref", "altLang", "bmk", "class", "contentType", "descr", "equationxml"),
        *("gfxdata", "href", "lang", "master", "relid", "spid", "src", "target", "title"),
        "tooltip",
    }
)
#: Links, and notes for the next change of a shape. They refer to other shapes by their names.
_NOTES_IN_SHAPES: Final = frozenset(
    {"hlinkClick", "hlinkHover", "hlinkMouseOver", "diagram", "shapelayout", "shapedefaults"}
)
#: These only serve to compare several versions of a document. Word ignores the last one.
_OF_VERSIONS: Final = re.compile(r"rsid\w*|paraId|textId|anchorId|editId|characterSet")

#: Shorter ones are signs and abbreviations.
_WORD: Final = re.compile(r"[^\W_]{3,}")
_LANGUAGE: Final = re.compile(
    r"x-none|[a-z]{2,3}(?:-[a-z]{4})?(?:-(?:[a-z]{2}|\d{3}))?(?:_tradnl)?", re.IGNORECASE
)
#: The names that Word itself gives to styles consist of these words.
_WORD_OF_STYLES: Final = re.compile(
    r"\d\d?(?!\d)|normal|heading|index|toc|indent|footnote|annotation|text|header|footer|caption|table"
    r"|of|figures|envelope|address|return|reference|line|number|page|endnote|authorities|macro"
    r"|toa|list|bullet|title|closing|signature|default|paragraph|font|body|continue|message"
    r"|subtitle|salutation|date|first|note|block|hyperlink|followedhyperlink|strong|emphasis"
    r"|document|map|plain|e|mail|html|top|bottom|form|web|acronym|cite|code|definition|keyboard"
    r"|preformatted|sample|typewriter|variable|subject|no|outline|simple|classic|colorful|columns"
    r"|grid|3d|effects|contemporary|elegant|professional|subtle|balloon|theme|placeholder|spacing"
    r"|light|shading|medium|dark|accent|revision|quote|intense|book|bibliography|mention|smart"
    r"|hashtag|unresolved|link|error|char"
)
_ID_OF_STYLE: Final = re.compile(rf"(?:{_WORD_OF_STYLES.pattern})+")
_COMPATIBILITY_SETTINGS: Final = frozenset(
    {
        *("compatibilityMode", "overrideTableStyleFontSizeAndJustification"),
        *("enableOpenTypeFeatures", "doNotFlipMirrorIndents", "allowHyphenationAtTrackBottom"),
        *("differentiateMultirowTableHeaders", "useWord2013TrackBottomHyphenation"),
        "allowTextAfterFloatingTableBreak",
    }
)
#: Usual words in the labels of lists and in watermarks, next to the words of labels in forms.
_WORD_OF_LABELS: Final = re.compile(
    r"abb|abbildung|abs|absatz|abschnitt|abschrift|anhang|anlage|antwort|art|artikel|aufgabe"
    r"|beilage|beispiel|beweis|bezahlt|bild|definition|dringend|duplikat|eilt|entwurf|fall|formel"
    r"|frage|freigegeben|gebrauch|geheim|interne?[nr]?|kap|kapitel|klausel|kopie|kopieren|lektion"
    r"|lit|modul|muster|nicht|option|original|paragraph|persönlich|phase|pos|position|punkt|regel"
    r"|satz|schritt|storniert|storno|streng|stufe|tab|tabelle|teil|thema|titel|übung|ungültig"
    r"|unterabschnitt|variante|vertraulich|vorabzug|zeuge|ziff|ziffer"
    r"|answer|appendix|article|asap|case|chapter|clause|confidential|copy|draft|example|exhibit"
    r"|figure|final|internal|item|lesson|level|module|not|note|only|paid|part|question|rule"
    r"|sample|schedule|section|specimen|step|strictly|table|task|unit|urgent|use|void"
)
#: Fonts have names such as Georgia, too. Only an unusual one can say who made the document.
_USUAL_FONT: Final = re.compile(
    r"^[@+\"']*(?:aptos|arial|avenir|bahnschrift|baskerville|batang|bell mt|berlin sans|bernard mt"
    r"|bodoni|book antiqua|bookman|bradley hand|calibri|cambria|candara|carlito|century"
    r"|comic sans|consolas|constantia|cooper|copperplate|corbel|courier|dejavu|didot|ebrima"
    r"|felix titling|franklin gothic|frutiger|futura|gabriola|garamond|geneva|georgia|gill sans"
    r"|goudy|gulim|harrington|helvetica|impact|inter|lato|leelawadee|liberation|lucida|malgun"
    r"|mangal|marion|meiryo|menlo|microsoft|mingliu|monaco|montserrat|ms|mt extra|myriad|nirmala"
    r"|noto|nsimsun|open sans|opensymbol|optima|palatino|perpetua|poor richard|poppins|roboto"
    r"|rockwell|segoe|simhei|simsun|source|sylfaen|symbol|tahoma|times new roman|times|trebuchet"
    r"|tw cen|ubuntu|univers|verdana|vivaldi|vladimir script|webdings|wingdings|yu gothic"
    r"|yu mincho|zapf)\b",
    re.IGNORECASE,
)
_FONT_OF_SHAPE: Final = re.compile(r"font-family:([^;]*);?")
_PLACE_OF_SHAPE: Final = re.compile(r"-?\d+|left|right|center|inside|outside|top|bottom")
_ID_OF_SHAPE: Final = re.compile(r"\d+|_x0000_\w\d+")
#: What Word calls the points of a shape.
_POINT_OF_SHAPE: Final = re.compile(r"adj\d*|[A-Za-z]{1,2}\d*|connsite[XY]\d+")
#: python-docx gives runs and paragraphs another "text" than the one in the XML.
_XML_TEXT: Final = etree._Element.text  # noqa: SLF001


def keep_only_paragraphs(
    document: Document, reviewed: ReviewedText, *, with_look: bool = True
) -> None:
    """Removes or replaces every text that is not in the paragraphs.

    ``with_look=False`` is for a file with damaged styles, lists or shapes. The copy then only
    has the paragraphs and the format that stands next to their text.
    """

    main = document.part
    stories = [container.part for _name, container in docx_story_containers(document)]
    # Before the ids of the headers change, by which python-docx finds them.
    cleaner = _Cleaner(_Texts(reviewed), _shown_runs(document), with_look=with_look)
    look = _parts_for_the_look(main) if with_look else {}
    main.partname = PackURI("/word/document.xml")
    kinds = {}
    for kind, (part, _root) in look.items():
        name, part._content_type = _LOOK[kind]  # noqa: SLF001
        part.partname = PackURI(name)
        kinds[part] = kind
    for name, tag, kind in (("header", "w:hdr", RT.HEADER), ("footer", "w:ftr", RT.FOOTER)):
        for number, part in enumerate((p for p in stories if p.element.tag == qn(tag)), 1):
            part.partname = PackURI(f"/word/{name}{number}.xml")
            kinds[part] = kind
    _keep_relations(main.package.rels, "/", {main: RT.OFFICE_DOCUMENT})
    # Without this part, some programs show their own values as properties of the document.
    properties = CorePropertiesPart._new(main.package)  # noqa: SLF001
    main.package.relate_to(properties, RT.CORE_PROPERTIES)
    ids = _keep_relations(main.rels, "/word", kinds)

    # Styles come first, because all others refer to them.
    for kind, clean in (
        (RT.STYLES, cleaner.styles),
        (RT.NUMBERING, cleaner.lists),
        (RT.SETTINGS, cleaner.settings),
        (RT.THEME, cleaner.theme),
    ):
        if kind in look:
            part, root = look[kind]
            part.rels.clear()
            clean(root)
    cleaner.story(main.element, ids)
    for part in stories:
        part.rels.clear()
        cleaner.story(part.element, {})
    # The last one, because it only keeps the fonts that the others use.
    if RT.FONT_TABLE in look:
        cleaner.font_table(*look[RT.FONT_TABLE])
    for part, root in look.values():
        if getattr(part, "element", None) is None:
            part._blob = etree.tostring(  # noqa: SLF001
                root, encoding="UTF-8", xml_declaration=True, standalone=True
            )


def _shown_runs(document: Document) -> set[Any]:
    """The XML of all runs that the review shows."""

    units = docx_units(document)
    return {run._r for unit in units for run in docx_paragraph_runs(unit.paragraph)}  # noqa: SLF001


# -- Parts of the file ------------------------------------------------------


def _parts_for_the_look(main: Any) -> dict[str, tuple[Any, Any]]:
    """These parts with their XML."""

    look = {}
    for relation in main.rels.values():
        if relation.reltype in _LOOK and not relation.is_external:
            # The review did not need a damaged one either.
            with suppress(etree.XMLSyntaxError):
                look[relation.reltype] = relation.target_part, _xml_of(relation.target_part)
    return look


def _xml_of(part: Any) -> Any:
    """The XML of a part. python-docx has not read all of them."""

    root = getattr(part, "element", None)
    if root is None:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        root = etree.fromstring(part.blob, parser)
    return root


def _keep_relations(relations: Any, folder: str, kinds: Mapping[Any, str]) -> dict[str, str]:
    """Drops the relations to all parts but these. Returns the new ids of those that stay.

    The type of a relation comes from us, because the review also shows a header behind a
    relation of a wrong type.
    """

    ids: dict[str, str] = {}
    of_parts: dict[Any, str] = {}
    for relation in relations.values():
        if not relation.is_external and (part := relation.target_part) in kinds:
            ids[relation.rId] = of_parts.setdefault(part, f"rId{len(of_parts) + 1}")
    relations.clear()
    relations._baseURI = folder  # noqa: SLF001
    for part, new in of_parts.items():
        relations.add_relationship(kinds[part], part, new)
    return ids


class _Cleaner:
    """Cleans the XML of the parts, and remembers which styles and fonts they use."""

    def __init__(self, texts: _Texts, shown: Collection[Any], *, with_look: bool) -> None:
        self._texts = texts
        self._shown = shown
        self._not_shown = _NOT_SHOWN
        if not with_look:
            self._not_shown += (*_SHAPES, "numPr", "rFonts", "lang", "sym")
        #: Old and new ids.
        self._styles: dict[str | None, str] = {}
        self._fonts: set[str] = set()

    def styles(self, root: Any) -> None:
        """Gives the styles that are not from Word neutral names."""

        self._start(root)
        _drop(root, "aliases", "rsid")
        numbers, taken = count(1), set()
        for style in _all(root, "style"):
            name = style.find(qn("w:name"))
            text = "" if name is None else name.get(qn("w:val"), "")
            new = re.sub(r"\W", "", text.title())
            if not _is_from_word(text) or new in taken:
                text = new = f"Style{next(numbers)}"
            if name is not None:
                name.set(qn("w:val"), text)
            taken.add(new)
            self._styles.setdefault(style.get(qn("w:styleId")), new)
            style.set(qn("w:styleId"), new)
        for exception in _all(root, "lsdException"):
            if not _is_from_word(exception.get(qn("w:name"), "")):
                _remove(exception)
        self._finish(root)

    def lists(self, root: Any) -> None:
        self._start(root)
        _drop(root, "name", "numPicBullet", "lvlPicBulletId")
        for label in _all(root, "lvlText"):
            label.set(qn("w:val"), self._texts.label(label.get(qn("w:val"), "")))
        self._finish(root)

    def settings(self, root: Any) -> None:
        self._start(root)
        for setting in tuple(root):
            if _local_name(setting) not in _KEPT_SETTINGS:
                root.remove(setting)
        for setting in _all(root, "compatSetting"):
            if not _is_compatibility_setting(setting):
                _remove(setting)
        for sign in _all(root, "decimalSymbol", "listSeparator"):
            if len(sign.get(qn("w:val"), "")) != 1:
                _remove(sign)
        self._finish(root)

    def theme(self, root: Any) -> None:
        """Keeps the colors and fonts, which are often called like a company."""

        self._start(root)
        for other in root:
            if _local_name(other) != "themeElements":
                # What new shapes look like, for example. This can contain links.
                del other[:]
        for element in tuple(root.iter("*")):
            if "name" in element.attrib:
                element.set("name", "Theme1")
            if _local_name(element) == "blipFill":
                # A picture. A theme always needs the same number of fills.
                fill = etree.Element(element.tag.replace("blipFill", "solidFill"))
                etree.SubElement(fill, fill.tag.replace("solidFill", "schemeClr"), val="phClr")
                replace_element(element, [fill])
        self._finish(root)

    def story(self, root: Any, ids: Mapping[str, str]) -> None:
        """Paragraphs and tables, of the document itself or of a header or footer."""

        self._start(root)
        for sign in _all(root, "sym"):
            if not re.fullmatch(r"[0-9A-Fa-f]{1,4}", sign.get(qn("w:char"), "")):
                _remove(sign)
        for cell in _all(root, "tc"):
            cell.attrib.pop(qn("w:id"), None)
        self._shapes(root)
        _refer(root, ids)
        self._finish(root)

    def _shapes(self, root: Any) -> None:
        """Keeps shapes such as the line in a letterhead, but not what they say about them."""

        names: dict[str, str] = {}
        numbers = count(1)
        for shape in _all(root, *_SHAPES):
            for element in tuple(shape.iter("*")):
                kind = _local_name(element)
                if not self._can_stay(element, kind):
                    _remove(shape)
                    break
                if kind in _NOTES_IN_SHAPES:
                    _remove(element)
                for name in element.attrib:
                    if name.rpartition("}")[2] in _ABOUT_SHAPES:
                        del element.attrib[name]
                if kind in ("docPr", "cNvPr"):
                    element.set("name", f"Shape{next(numbers)}")
                elif kind != "gd":
                    element.attrib.pop("name", None)
                if (old := element.get("id")) and not _ID_OF_SHAPE.fullmatch(old):
                    names[old] = f"Shape{next(numbers)}"
                    element.set("id", names[old])
                if style := element.get("style"):
                    element.set("style", _FONT_OF_SHAPE.sub(self._font_of_shape, style))
        for shape in root.iter(_SHAPE):
            old = shape.get("type", "").removeprefix("#")
            if old in names:
                shape.set("type", f"#{names[old]}")
            elif not _ID_OF_SHAPE.fullmatch(old):
                shape.attrib.pop("type", None)

    def _can_stay(self, element: Any, kind: str) -> bool:
        if kind == "gd":
            return _POINT_OF_SHAPE.fullmatch(element.get("name", "")) is not None
        if kind == "graphicData":
            return _OF_WORD.match(element.get("uri", "")) is not None
        text = element.get("string")
        return kind not in _REFUSED and (not text or self._texts.stays(text))

    def _font_of_shape(self, style: re.Match[str]) -> str:
        return style[0] if self._texts.is_font(style[1]) else ""

    def font_table(self, part: Any, root: Any) -> None:
        """Keeps the fonts that the other parts use."""

        self._start(root)
        for font in _all(root, "font"):
            if font.get(qn("w:name"), "").casefold() not in self._fonts:
                _remove(font)
        for other in _all(root, "altName"):
            if not _USUAL_FONT.match(other.get(qn("w:val"), "")):
                _remove(other)
        used = {element.get(qn("r:id")) for element in root.iter("*")}
        fonts = [
            relation.target_part
            for key, relation in part.rels.items()
            if key in used and not relation.is_external
        ]
        for number, font in enumerate(fonts, 1):
            font.partname = PackURI(f"/word/fonts/font{number}.odttf")
            font._content_type = _TYPE_OF_FONTS  # noqa: SLF001
            font.rels.clear()
        _refer(root, _keep_relations(part.rels, "/word", dict.fromkeys(fonts, RT.FONT)))
        _drop_unused_namespaces(root)

    def _start(self, root: Any) -> None:
        _drop_unknown(root, self._shown)
        _drop(root, *self._not_shown)

    def _finish(self, root: Any) -> None:
        """Cleans what is in several parts: the names of styles, languages and fonts."""

        for reference in _all(root, *_STYLE_REFERENCES):
            if (style := self._styles.get(reference.get(qn("w:val")))) is None:
                _remove(reference)
            else:
                reference.set(qn("w:val"), style)
        for number in _all(root, "numFmt"):
            if (form := number.get(qn("w:format"))) and not self._texts.is_number_format(form):
                del number.attrib[qn("w:format")]
                number.set(qn("w:val"), "decimal")
        for element in root.iter("*"):
            kind = _local_name(element)
            for name, value in element.attrib.items():
                if kind in ("lang", "themeFontLang"):
                    if not _LANGUAGE.fullmatch(value):
                        del element.attrib[name]
                elif name in _FONT_REFERENCES or kind == "mathFont":
                    if self._texts.is_font(value):
                        self._fonts.add(value.casefold())
                    elif name == "typeface":
                        element.set(name, "")
                    else:
                        del element.attrib[name]
        _drop_unused_namespaces(root)


# -- XML --------------------------------------------------------------------


def _drop_unknown(root: Any, shown: Collection[Any]) -> None:
    """Removes notes, XML of other programs, and every text outside of these runs."""

    for choice in tuple(root.iter(f"{_COMPATIBILITY}Choice")):
        if len(_known_prefixes(choice, "Requires")) != len(choice.get("Requires", "").split()):
            _remove(choice.getparent())
    for element in tuple(root.iter()):
        parent = element.getparent()
        if parent is not None and not _is_known(element):
            parent.remove(element)
            continue
        element.tail = None
        if _hidden_text(element, shown):
            _XML_TEXT.__set__(element, None)
        for name in element.attrib:
            if not _is_known_attribute(element, name):
                del element.attrib[name]


def _is_known(element: Any) -> bool:
    if not isinstance(element.tag, str) or not _OF_WORD.match(element.tag):
        return False
    return _local_name(element) != "extLst"


def _hidden_text(element: Any, shown: Collection[Any]) -> str:
    """The text in an element, unless it is in one of these runs or the place of a shape."""

    if not isinstance(element.tag, str):
        # A comment. It has another "text" as well.
        return element.text or ""
    text = _XML_TEXT.__get__(element) or ""
    if _local_name(element) == "t" and element.getparent() in shown:
        return ""
    if "/wordprocessingDrawing}" in element.tag and _PLACE_OF_SHAPE.fullmatch(text.strip()):
        return ""
    return text


def _is_known_attribute(element: Any, name: str) -> bool:
    space, _, short = name.rpartition("}")
    if not space:
        return not element.tag.startswith(_WORD_XML)
    if name.startswith(_COMPATIBILITY):
        return short == "Ignorable"
    if name == _SPACE:
        return element.get(name) in ("preserve", "default")
    return _OF_WORD.match(space) is not None and not _OF_VERSIONS.fullmatch(short)


def _drop_unused_namespaces(root: Any) -> None:
    """The address of an XML schema can contain the name of a company."""

    needed: set[str] = set()
    for element in root.iter("*"):
        for name in (f"{_COMPATIBILITY}Ignorable", "Requires"):
            if name in element.attrib:
                prefixes = _known_prefixes(element, name)
                needed.update(prefixes)
                element.set(name, " ".join(prefixes))
    etree.cleanup_namespaces(root, keep_ns_prefixes=sorted(needed))


def _known_prefixes(element: Any, attribute: str) -> list[str]:
    """The XML of Word that is named in this attribute."""

    spaces = element.nsmap
    prefixes = element.get(attribute, "").split()
    return [prefix for prefix in prefixes if _OF_WORD.match(spaces.get(prefix, ""))]


def _refer(root: Any, ids: Mapping[str, str]) -> None:
    """Gives the references to other parts their new ids, and removes those to no part."""

    for element in tuple(root.iter("*")):
        for name in element.attrib:
            if not name.startswith(_REFERENCE):
                continue
            if (new := ids.get(element.get(name))) is not None:
                element.set(name, new)
            elif element.tag.startswith(_WORD_XML):
                _remove(element)
            else:
                del element.attrib[name]


def _all(root: Any, *names: str) -> tuple[Any, ...]:
    """All elements of Word with these names, also while some of them get removed."""

    return tuple(root.iter(*(qn(f"w:{name}") for name in names)))


def _drop(root: Any, *names: str) -> None:
    for element in _all(root, *names):
        _remove(element)


def _remove(element: Any) -> None:
    if (parent := element.getparent()) is not None:
        parent.remove(element)


def _local_name(element: Any) -> str:
    return element.tag.rpartition("}")[2]


# -- Texts ------------------------------------------------------------------


class _Texts:
    """Decides which hidden texts stay."""

    def __init__(self, reviewed: ReviewedText) -> None:
        self._reviewed = reviewed
        # Every piece of text in the document can name its font.
        self.is_font = cache(self._is_font)

    def stays(self, text: str) -> bool:
        """Whether a text only has usual words, or the paragraphs of the copy contain it."""

        if all(map(_is_usual, _WORD.findall(text))):
            return not self._reviewed.has_masked_value(text)
        return self._reviewed.shown(text) == text

    def label(self, text: str) -> str:
        """The label of a list, such as "Artikel %1", without the words that cannot stay."""

        if len(text) == 1:
            # A bullet can be a letter, such as "o".
            return text
        parts = re.split(r"(%\d)", text)
        parts[::2] = map(self._part_of_label, parts[::2])
        return "".join(parts)

    def _part_of_label(self, text: str) -> str:
        if self.stays(text):
            return text
        words = _WORD.sub(lambda word: word[0] if self.stays(word[0]) else "", text)
        return "" if self._reviewed.has_masked_value(words) else re.sub(r"\s+", " ", words)

    def is_number_format(self, text: str) -> bool:
        """Whether a format such as "001, 002, 003, ..." only has numbers."""

        return not re.search(r"[^\W\d_]{3}", text) and not self._reviewed.has_masked_value(text)

    def _is_font(self, name: str) -> bool:
        """Whether the name of a font can stay. The text needs it to look the same."""

        name = _USUAL_FONT.sub("", name)
        words = _WORD.findall(name)
        return not self._reviewed.has_masked_value(name) and all(
            self._reviewed.shown(word) in (None, word) for word in words
        )


@cache
def _label_words() -> LabelWords:
    return load_label_words()


def _is_usual(word: str) -> bool:
    return bool(_WORD_OF_LABELS.fullmatch(word.lower())) or _label_words().knows(word)


def _is_from_word(name: str) -> bool:
    words = re.findall(r"[^\W_]+", name.lower())
    # Several numbers in a row can be a phone number.
    is_number = re.search(r"\d[\W_]+\d", name)
    return bool(words) and not is_number and all(map(_WORD_OF_STYLES.fullmatch, words))


def _is_compatibility_setting(setting: Any) -> bool:
    return (
        setting.get(qn("w:name")) in _COMPATIBILITY_SETTINGS
        and setting.get(qn("w:uri")) == "http://schemas.microsoft.com/office/word"
        and setting.get(qn("w:val"), "").isdigit()
    )


# -- Check of the saved file ------------------------------------------------

#: Where the schemas of Word allow any text. All other values are numbers, or one of a few
#: words such as "center".
_FREE_ELEMENTS: Final = frozenset(
    {
        *("aliases", "altName", "attachedSchema", "clickAndTypeStyle", "compatSetting"),
        *("decimalSymbol", "defaultTableStyle", "header", "listSeparator", "lvlText", "mathFont"),
        *("name", "tblCaption", "tblDescription", *_STYLE_REFERENCES),
    }
)
_FREE_ATTRIBUTES: Final = _ABOUT_SHAPES | {
    *("ascii", "author", "cs", "displayText", "eastAsia", "ed", "element", "font", "format"),
    *("hAnsi", "id", "initials", "instr", "name", "original", "string", "style", "styleId"),
    *("tgtFrame", "typeface", "uri", "userId"),
}
_NEUTRAL_NAME: Final = re.compile(r"(?:Shape|Style|Theme|rId)\d+")


def hidden_docx_texts(document: Document) -> Iterator[str]:
    """All texts of a Word file that are not in its paragraphs, without the names of Word."""

    shown = _shown_runs(document)
    for part in document.part.package.iter_parts():
        try:
            root = _xml_of(part)
        except etree.XMLSyntaxError:
            # The letters of a font.
            continue
        for element in root.iter():
            yield _hidden_text(element, shown)
            yield element.tail or ""
            if isinstance(element.tag, str):
                yield from _free_values(element)


def _free_values(element: Any) -> Iterator[str]:
    kind = _local_name(element)
    for key, value in element.attrib.items():
        name = key.rpartition("}")[2]
        is_free = name in _FREE_ATTRIBUTES or (name == "val" and kind in _FREE_ELEMENTS)
        if name == "style":
            # Next to the font, it only has sizes and places.
            value = " ".join(_FONT_OF_SHAPE.findall(value))
        elif name == "type" and element.tag == _SHAPE:
            # The id of another shape. All other types are words such as "auto".
            name, value, is_free = "id", value.removeprefix("#"), True
        if is_free and not _is_neutral(element, kind, name, value):
            yield re.sub(r"%\d", "", _USUAL_FONT.sub("", value))


def _is_neutral(element: Any, kind: str, name: str, value: str) -> bool:
    """Whether every copy can have this value, even if someone marked a single letter."""

    if _NEUTRAL_NAME.fullmatch(value):
        return True
    if name == "styleId" or kind in _STYLE_REFERENCES:
        return _ID_OF_STYLE.fullmatch(value.lower()) is not None
    if kind in ("lang", "themeFontLang"):
        return _LANGUAGE.fullmatch(value) is not None
    if kind == "compatSetting":
        return _is_compatibility_setting(element)
    if kind == "gd":
        return _POINT_OF_SHAPE.fullmatch(value) is not None
    if name == "id":
        return _ID_OF_SHAPE.fullmatch(value) is not None
    if name == "uri":
        return _OF_WORD.match(value) is not None
    return len(value) == 1 or _is_from_word(value)


__all__ = ["hidden_docx_texts", "keep_only_paragraphs"]
