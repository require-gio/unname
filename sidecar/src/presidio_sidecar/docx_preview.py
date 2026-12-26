"""Create a preview copy of a DOCX file for the review view.

The view renders Word files in a WebView using docx-preview, but never the
original file; instead, it uses this copy:

- **Anchor:** At the start of each text unit in the extraction, there is a
  bookmark ``unn_u{n}`` (``w:bookmarkStart`` + ``w:bookmarkEnd``); docx-preview
  converts this to ``<span id="unn_u{n}">``. ``n`` counts the units in the
  order defined by :func:`docx_units` – the same order from which the
  extraction derives the source text and the export derives its targets.
- **Sanitized like the export:** No hyperlinks or external relationships
  (no network access during rendering), no metadata, no field codes, no
  hidden text (``docx_hidden.py``). The copy thus shows the structure that
  the saved file also has.

The copy is created only in memory. If the file no longer matches the
extraction (different units, different text), no copy is created; the view
then falls back to "Text" instead of showing replacements in the wrong place.
"""

from __future__ import annotations

from collections.abc import Sequence
from io import BytesIO
from pathlib import Path
from typing import Final

from docx.oxml.ns import qn
from lxml import etree

from .extraction.docx_units import docx_units
from .hidden_text import ReviewedText
from .layout import LayoutError

#: Prefix for the bookmarks; a leading ``_`` would make it a hidden bookmark in Word.
ANCHOR_PREFIX: Final = "unn_u"


def anchor_name(index: int) -> str:
    return f"{ANCHOR_PREFIX}{index}"


def build_docx_preview(source: Path | str, expected_texts: Sequence[str] | None = None) -> bytes:
    """Preview copy with anchors as DOCX bytes.

    ``expected_texts`` are the texts of the extraction segments in their
    order. If the file deviates from this, the function raises
    :class:`LayoutError`.
    """

    from docx import Document

    from .exporting import ExportError, docx_preview_bytes

    reviewed = ReviewedText("\n".join(expected_texts or ()))
    try:
        copy = docx_preview_bytes(source, (), reviewed, expected_texts)
        document = Document(BytesIO(copy))
        units = docx_units(document)
    except ExportError as error:
        raise LayoutError(str(error)) from error
    except Exception as error:
        raise LayoutError("Die DOCX-Datei laesst sich nicht mehr oeffnen.") from error

    # The copy has no other bookmarks.
    for index, unit in enumerate(units):
        _insert_anchor(unit.paragraph._p, anchor_name(index), index)  # noqa: SLF001

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _insert_anchor(paragraph: etree._Element, name: str, bookmark_id: int) -> None:
    """Lesezeichen als erste Kinder des Absatzes, hinter ``w:pPr``."""

    start = etree.Element(qn("w:bookmarkStart"))
    start.set(qn("w:id"), str(bookmark_id))
    start.set(qn("w:name"), name)
    end = etree.Element(qn("w:bookmarkEnd"))
    end.set(qn("w:id"), str(bookmark_id))
    properties = paragraph.find(qn("w:pPr"))
    position = 0 if properties is None else paragraph.index(properties) + 1
    paragraph.insert(position, start)
    paragraph.insert(position + 1, end)


__all__ = ["ANCHOR_PREFIX", "anchor_name", "build_docx_preview"]
