"""Text of an XLSX cell, the same for extraction and export, and what stands beside the cells.

The extraction reads a workbook as a stream, the export loads all of it to change it. Both
have to see the same text in the same cell. Otherwise a place that is masked in the review
cannot be found when the file is saved.
"""

from __future__ import annotations

import zipfile
from datetime import date, datetime, time
from io import BytesIO
from typing import Final

from lxml import etree
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula


def xlsx_cell_text(value: object) -> str:
    # A data table consists of references to other cells. It has no text of its own.
    if value is None or isinstance(value, DataTableFormula):
        return ""
    if isinstance(value, ArrayFormula):
        return value.text or ""
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value)


#: What places a picture, a chart or a text box on a sheet.
_ANCHORS: Final = frozenset({"twoCellAnchor", "oneCellAnchor", "absoluteAnchor"})


def xlsx_picture_count(payload: bytes) -> int:
    """How many pictures, charts and text boxes a workbook has.

    The saved copy leaves them out (``xlsx_hidden.py``): nobody checked what they show.
    """

    placed = stored = 0
    with zipfile.ZipFile(BytesIO(payload)) as archive:
        for name in archive.namelist():
            folder = name.casefold()
            stored += folder.startswith(("xl/media/", "xl/charts/chart"))
            if folder.startswith("xl/drawings/") and folder.endswith(".xml"):
                placed += _anchors(archive.read(name))
    # A picture within a cell has no place of its own.
    return placed or stored


def _anchors(data: bytes) -> int:
    try:
        root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return 1
    return sum(
        etree.QName(element).localname in _ANCHORS
        # The fallback is the same chart once more, for older programs.
        and next(element.iterancestors("{*}Fallback"), None) is None
        for element in root.iter("{*}*")
    )


__all__ = ["xlsx_cell_text", "xlsx_picture_count"]
