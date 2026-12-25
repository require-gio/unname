"""Text of an XLSX cell, the same for extraction and export.

The extraction reads a workbook as a stream, the export loads all of it to change it. Both
have to see the same text in the same cell. Otherwise a place that is masked in the review
cannot be found when the file is saved.
"""

from __future__ import annotations

from datetime import date, datetime, time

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


__all__ = ["xlsx_cell_text"]
