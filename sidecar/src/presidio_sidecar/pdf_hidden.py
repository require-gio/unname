"""Keep out of a saved PDF what is not on its pages.

A PDF contains more text than its pages: bookmarks, tags for screen readers, layers that are
switched off, and notes of the program that wrote the file. The review shows none of it, so
nobody could check it for names. The saved copy only keeps what is needed to show its pages,
and the bookmarks that repeat text of the document.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import Any, Final, NamedTuple

import fitz

from .pdf_content import has_marks, without_marks
from .pdf_jpeg import forget_picture_notes, without_inline_notes
from .pdf_unseen import OnPage

mupdf = fitz.mupdf

_LANGUAGE: Final = re.compile(r"[a-zA-Z]{2}(-[a-zA-Z]{2})?")

# What is needed to show the pages. Everything else in these parts of a file is about them.
_CATALOG_KEYS: Final = frozenset(
    {"Type", "Pages", "Version", "PageLayout", "PageMode", "PageLabels"}
    | {"ViewerPreferences", "OutputIntents"}
)
_PAGE_KEYS: Final = frozenset(
    {"Type", "Parent", "Kids", "Count", "Contents", "Resources", "Group", "Rotate", "UserUnit"}
    | {"MediaBox", "CropBox", "BleedBox", "TrimBox", "ArtBox"}
)
#: Notes about a form or an image. Layers and marks are gone from the content.
_NOTES: Final = frozenset(
    {"Metadata", "PieceInfo", "OPI", "Alternates", "AF", "Measure", "PtData", "Ref"}
    | {"StructParent", "StructParents", "OC", "Properties"}
)
#: Their strings are about letters. The glyphs of a Type3 font can be anything.
_FONTS: Final = frozenset({"Type0", "Type1", "MMType1", "TrueType"})
_VIEWS: Final = frozenset({"XYZ", "Fit", "FitH", "FitV", "FitR", "FitB", "FitBH", "FitBV"})


# -- Everything around the pages --------------------------------------------


class Bookmark(NamedTuple):
    level: int
    title: str
    page: int
    #: Where on the page it leads, as the PDF spells it, such as ``/XYZ 40 200 0``.
    view: str
    look: dict[str, Any]
    is_closed: bool


def shown_bookmarks(document: fitz.Document, shown: Callable[[str], str | None]) -> list[Bookmark]:
    """The bookmarks whose title is in the document as well.

    ``shown`` returns how the document shows a title after masking.
    """

    pdf = mupdf.PdfDocument(document.this)
    bookmarks: list[Bookmark] = []
    levels: list[int] = []
    try:
        for level, title, number, target in document.get_toc(simple=False):
            while levels and levels[-1] >= level:
                levels.pop()
            text = shown(title) if 1 <= number <= document.page_count else None
            # Half an emoji at the end of a title that was too long cannot be saved.
            text = (text or "").encode(errors="ignore").decode()
            if not text.strip():
                # The bookmarks below this one move up.
                continue
            levels.append(level)
            item = pdf.pdf_new_indirect(target["xref"], 0)
            bookmarks.append(
                Bookmark(
                    len(levels),
                    text,
                    number,
                    _view(pdf, item),
                    {key: target[key] for key in ("color", "bold", "italic") if key in target},
                    item.pdf_dict_gets("Count").pdf_to_int() < 0,
                )
            )
    except Exception:
        # A damaged list of bookmarks must not prevent saving.
        return []
    return bookmarks


def _view(pdf: Any, bookmark: Any) -> str:
    target = bookmark.pdf_dict_gets("Dest")
    if target.pdf_is_null():
        target = bookmark.pdf_dict_gets("A").pdf_dict_gets("D")
    if target.pdf_is_name() or target.pdf_is_string():
        target = pdf.pdf_lookup_dest(target)
    if target.pdf_is_dict():
        target = target.pdf_dict_gets("D")
    if (kind := _name(target.pdf_array_get(1))) not in _VIEWS:
        return "/Fit"
    values = [target.pdf_array_get(index) for index in range(2, target.pdf_array_len())]
    numbers = [f"{v.pdf_to_real():.3f}" if v.pdf_is_number() else "null" for v in values]
    return " ".join((f"/{kind}", *numbers))


def write_bookmarks(document: fitz.Document, bookmarks: Sequence[Bookmark]) -> None:
    try:
        _write(document, bookmarks)
    except Exception:
        # The document is complete without them, so they must not prevent saving.
        document.xref_set_key(document.pdf_catalog(), "Outlines", "null")
        bookmarks = ()
    if not bookmarks and document.pagemode == "UseOutlines":
        # The place for them would open without any.
        document.set_pagemode("UseNone")


def _write(document: fitz.Document, bookmarks: Sequence[Bookmark]) -> None:
    if not bookmarks:
        return
    document.set_toc([[item.level, item.title, item.page, item.look] for item in bookmarks], 0)
    # PyMuPDF writes another position if the page is cropped.
    for item, (*_row, target) in zip(bookmarks, document.get_toc(simple=False), strict=True):
        xref, page = target["xref"], document.page_xref(item.page - 1)
        document.xref_set_key(xref, "A", "null")
        document.xref_set_key(xref, "Dest", f"[{page} 0 R {item.view}]")
        kind, count = document.xref_get_key(xref, "Count")
        if item.is_closed and kind == "int":
            document.xref_set_key(xref, "Count", str(-abs(int(count))))


def has_layers(document: fitz.Document) -> bool:
    return document.xref_get_key(document.pdf_catalog(), "OCProperties")[0] != "null"


def remove_marks(document: fitz.Document, pages: Iterable[int], on_page: OnPage) -> list[Any]:
    """Rewrites the content of these pages without hidden layers and marks.

    If a layer is not closed properly, MuPDF shows it as soon as it edits the page. So a file
    that :func:`has_layers` needs this before anything else. Returns what the pages use.
    ``on_page`` surrounds everything that can fail because of a page.
    """

    pdf = mupdf.PdfDocument(document.this)
    everything: list[Any] = []
    known: set[int] = set()
    for number in pages:
        with on_page(number):
            page = document.load_page(number)
            resources = pdf.pdf_lookup_page_obj(number).pdf_dict_gets_inheritable("Resources")
            content = page.read_contents()
            if (flat := _flat(document, content, resources)) != content:
                xref = document.get_new_xref()
                document.update_object(xref, "<<>>")
                document.update_stream(xref, flat, new=True)
                document.xref_set_key(page.xref, "Contents", f"{xref} 0 R")
            for item, own in _used_objects((resources,), known):
                everything.append(item)
                is_pattern = item.pdf_dict_gets("PatternType").pdf_to_int() == 1
                if is_pattern or _name(item.pdf_dict_gets("Subtype")) == "Form":
                    content = document.xref_stream(item.pdf_to_num())
                    if (flat := _flat(document, content, own)) != content:
                        document.update_stream(item.pdf_to_num(), flat)
    return everything


def keep_only_pages(document: fitz.Document, on_page: OnPage) -> None:
    """Removes everything that is not needed to show the pages.

    The pages must have been cleaned, so that each one has its own list of what it uses.
    """

    pdf = mupdf.PdfDocument(document.this)
    catalog = pdf.pdf_trailer().pdf_dict_gets("Root")
    # Several forms can share a list of their layers. So first come all marks, then the lists.
    used = remove_marks(document, range(document.page_count), on_page)
    around = [catalog.pdf_dict_gets(key) for key in _CATALOG_KEYS - {"Pages"}]
    for item in (*used, *(item for item, _resources in _used_objects(around, set()))):
        if _name(item.pdf_dict_gets("Subtype")) == "Image":
            forget_picture_notes(document, item.pdf_to_num())
        _forget_notes(item)
    for number in range(document.page_count):
        page = pdf.pdf_lookup_page_obj(number)
        resources = page.pdf_dict_gets_inheritable("Resources")
        page.pdf_dict_puts(
            "Resources", resources if resources.pdf_is_dict() else pdf.pdf_new_dict(0)
        )
        _keep(page, _PAGE_KEYS)
        group = page.pdf_dict_gets("Parent")
        while group.pdf_is_dict():
            _keep(group, _PAGE_KEYS - {"Resources"})
            group = group.pdf_dict_gets("Parent")
    language = catalog.pdf_dict_gets("Lang").pdf_to_text_string()
    _keep(catalog, _CATALOG_KEYS)
    if _LANGUAGE.fullmatch(language):
        catalog.pdf_dict_puts("Lang", mupdf.pdf_new_text_string(language))


def _used_objects(starts: Iterable[Any], known: set[int]) -> list[tuple[Any, Any]]:
    """All dictionaries and arrays that these objects use, except for fonts and the ``known``.

    Next to each one stands the list of what it can use. A form without a list of its own
    takes that of the page.
    """

    used: list[tuple[Any, Any]] = []
    waiting = [(start, start) for start in starts]
    while waiting:
        item, resources = waiting.pop()
        if xref := item.pdf_to_num():
            if xref in known:
                continue
            known.add(xref)
        if item.pdf_is_array():
            # The colors of a palette can be a string.
            if not _is_palette(item):
                used.append((item, resources))
                values = [item.pdf_array_get(index) for index in range(item.pdf_array_len())]
                waiting += [(value, resources) for value in values if _has_parts(value)]
        elif item.pdf_is_dict() and _name(item.pdf_dict_gets("Subtype")) not in _FONTS:
            own = item.pdf_dict_gets("Resources")
            resources = own if own.pdf_is_dict() else resources
            used.append((item, resources))
            values = [item.pdf_dict_get_val(index) for index in range(item.pdf_dict_len())]
            waiting += [(value, resources) for value in values if _has_parts(value)]
    return used


def _forget_notes(item: Any) -> None:
    """Removes notes, layers and all strings. Nothing that is left of a page needs any."""

    if item.pdf_is_array():
        for index in range(item.pdf_array_len()):
            if item.pdf_array_get(index).pdf_is_string():
                item.pdf_array_put(index, mupdf.pdf_new_text_string(""))
        return
    for index in reversed(range(item.pdf_dict_len())):
        key = item.pdf_dict_get_key(index)
        if _name(key) in _NOTES or item.pdf_dict_get_val(index).pdf_is_string():
            item.pdf_dict_del(key)


def _flat(document: fitz.Document, content: bytes, resources: Any) -> bytes:
    """The content without hidden layers, marks and the notes of small pictures."""

    content = without_inline_notes(content)
    pdf = mupdf.PdfDocument(document.this)
    forms = resources.pdf_dict_gets("XObject")
    layers = [
        forms.pdf_dict_get_val(index).pdf_dict_gets("OC") for index in range(forms.pdf_dict_len())
    ]

    def is_off(layer: Any) -> bool:
        return layer.pdf_is_dict() and bool(
            pdf.pdf_is_ocg_hidden(mupdf.PdfResourceStack(), "View", layer)
        )

    def mark(operands: Sequence[bytes]) -> tuple[bool, bytes | None]:
        if b"/ActualText" in operands:
            return False, operands[operands.index(b"/ActualText") + 1]
        entry = resources.pdf_dict_gets("Properties").pdf_dict_gets(_resource(operands[-1]))
        text = entry.pdf_dict_gets("ActualText")
        encoded = b"<%b>" % f"\ufeff{text.pdf_to_text_string()}".encode("utf-16-be").hex().encode()
        return operands[0] == b"/OC" and is_off(entry), encoded if text.pdf_is_string() else None

    if not has_marks(content) and not any(map(is_off, layers)):
        return content
    return without_marks(
        content, mark, lambda name: is_off(forms.pdf_dict_gets(_resource(name)).pdf_dict_gets("OC"))
    )


def _keep(item: Any, keys: frozenset[str]) -> None:
    for index in reversed(range(item.pdf_dict_len())):
        key = item.pdf_dict_get_key(index)
        if _name(key) not in keys:
            item.pdf_dict_del(key)


def _name(item: Any) -> str:
    return item.pdf_to_name() if item.pdf_is_name() else ""


def _resource(token: bytes) -> str:
    """The name of a resource as the content spells it."""

    name = re.sub(rb"#([0-9A-Fa-f]{2})", lambda match: bytes([int(match[1], 16)]), token[1:])
    return name.decode(errors="surrogateescape")


def _has_parts(item: Any) -> bool:
    return item.pdf_is_dict() or item.pdf_is_array()


def _is_palette(item: Any) -> bool:
    return _name(item.pdf_array_get(0)) in ("Indexed", "I")


# -- Check of the saved file ------------------------------------------------


def hidden_texts(document: fitz.Document) -> Iterator[str]:
    """The strings of a PDF that belong neither to the content of a page nor to a font."""

    pdf = mupdf.PdfDocument(document.this)
    for xref in range(1, document.xref_length()):
        item = pdf.pdf_new_indirect(xref, 0)
        is_font = _name(item.pdf_dict_gets("Type")) in ("Font", "FontDescriptor")
        # The letters of a font, such as "Adobe" and "Japan1", and the number of the file.
        is_font = is_font or item.pdf_dict_gets("Ordering").pdf_is_string()
        if _has_parts(item) and not is_font and _name(item.pdf_dict_gets("Type")) != "XRef":
            yield from _strings(item)


def _strings(item: Any) -> Iterator[str]:
    if item.pdf_is_string():
        yield item.pdf_to_text_string()
        return
    if item.pdf_is_dict():
        values = [item.pdf_dict_get_val(index) for index in range(item.pdf_dict_len())]
    elif _is_palette(item):
        return
    else:
        values = [item.pdf_array_get(index) for index in range(item.pdf_array_len())]
    for value in values:
        # Other objects of the file have their own turn, except for a string.
        if value.pdf_is_string() or not value.pdf_is_indirect():
            yield from _strings(value)


__all__ = [
    "Bookmark",
    "has_layers",
    "hidden_texts",
    "keep_only_pages",
    "remove_marks",
    "shown_bookmarks",
    "write_bookmarks",
]
