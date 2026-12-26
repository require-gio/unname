"""Findings in Word and Excel files that cover more than one paragraph or cell.

An address in a letter often has a paragraph for each line, and in a table a cell for each
part. The view masks it as one finding, so the export has to do the same.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

from presidio_sidecar.document_workflow import docx_result_bytes, export_processed_document
from presidio_sidecar.extraction.docx_units import docx_units
from presidio_sidecar.extraction.xlsx_cells import xlsx_cell_text
from presidio_sidecar.paged_docx import side_units
from presidio_sidecar.processing import ProcessingMode
from test_turned_text import CODES, REPLACEMENTS, _edits, _extract

SHEET = "xl/worksheets/sheet1.xml"


def _export(source: Path, *values: str, mode: ProcessingMode = CODES) -> Path:
    document = _extract(source)
    target = source.with_name(f"saved{source.suffix}")
    export_processed_document(
        source,
        target,
        document=document,
        source_text=document.text,
        processing=_edits(document.text, values, mode),
    )
    return target


def _letter(path: Path) -> Path:
    letter = Document()
    for line in ("Herrn", "Hans Meier", "Ahornweg 5", "4020 Linz", "Lieber Hans,"):
        letter.add_paragraph(line)
    table = letter.add_table(rows=1, cols=3)
    for cell, text in zip(table.rows[0].cells, ("Kunde", "Petra", "Novak"), strict=True):
        cell.text = text
    letter.save(path)
    return path


ADDRESS = "Hans Meier\nAhornweg 5\n4020 Linz"


@pytest.mark.parametrize("mode", REPLACEMENTS)
def test_letter_with_a_paragraph_for_each_line_of_the_address(
    tmp_path: Path, mode: ProcessingMode
) -> None:
    source = _letter(tmp_path / "letter.docx")
    text = _extract(source).text
    (name,) = re.findall(r"Petra\s+Novak", text)
    saved = Document(_export(source, ADDRESS, name, mode=mode))
    first, second = (REPLACEMENTS[mode].format(number) for number in (0, 1))
    # The first line has the replacement, and the others are empty.
    assert [item.text for item in saved.paragraphs] == ["Herrn", first, "", "", "Lieber Hans,"]
    assert [cell.text for cell in saved.tables[0].rows[0].cells] == ["Kunde", second, ""]


def test_view_shows_the_same_paragraphs_as_the_saved_letter(tmp_path: Path) -> None:
    source = _letter(tmp_path / "letter.docx")
    document = _extract(source)
    # The value starts and ends within a paragraph.
    value = "Meier\nAhornweg 5\n4020"
    edits = _edits(document.text, (value,), CODES)
    saved = [unit.text for unit in docx_units(Document(_export(source, value)))]
    assert saved[:4] == ["Herrn", f"Hans {REPLACEMENTS[CODES].format(0)}", " Linz", "Lieber Hans,"]

    preview = docx_result_bytes(
        source, document=document, source_text=document.text, processing=edits
    )
    assert [unit.text for unit in docx_units(Document(io.BytesIO(preview)))] == saved
    units: Any = side_units(document, document.text, "result", edits)
    assert units[2].text == ""
    assert [unit.text for unit in units if unit.text] == saved
    # Each letter still leads to its place in the original.
    start = document.text.index("Meier")
    assert units[1].sources[5][0] == start and units[1].sources[-1][1] == start + len("Meier")
    assert document.text[units[3].sources[0][0] :].startswith(" Linz")


def _workbook(path: Path, change: Callable[[Any], None]) -> Path:
    workbook = Workbook()
    workbook.active.title = "Kunden"
    change(workbook.active)
    workbook.save(path)
    workbook.close()
    return path


def _patched(path: Path, change: Callable[[str], str]) -> Path:
    """Changes the sheet in a way that other programs do, but openpyxl does not."""

    with zipfile.ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    before = parts[SHEET].decode()
    parts[SHEET] = change(before).encode()
    assert parts[SHEET].decode() != before
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return path


def _raw(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        return "".join(archive.read(name).decode("utf-8", "replace") for name in archive.namelist())


@pytest.mark.parametrize("mode", REPLACEMENTS)
def test_table_with_a_cell_for_each_part_of_a_value(tmp_path: Path, mode: ProcessingMode) -> None:
    def fill(sheet: Any) -> None:
        for row in (("Name", "", "Ort"), ("Hans", "Meier", "Linz"), ("Petra Novak",), ("Wien",)):
            sheet.append(row)

    source = _workbook(tmp_path / "customers.xlsx", fill)
    # One finding goes over two columns, the other over two rows and starts with a full cell.
    saved = load_workbook(_export(source, "Hans\tMeier", "Petra Novak\nWien", mode=mode)).active
    first, second = (REPLACEMENTS[mode].format(number) or None for number in (0, 1))
    assert (
        list(saved.iter_rows(values_only=True))
        == [
            ("Name", None, "Ort"),
            (first, None, "Linz"),
            (second, None, None),
            (None, None, None),
        ][: saved.max_row]
    )
    assert not re.findall("Meier|Novak|Wien", _raw(tmp_path / "saved.xlsx"))


def test_value_from_the_name_of_the_sheet_into_its_first_cell(tmp_path: Path) -> None:
    source = _workbook(tmp_path / "customers.xlsx", lambda sheet: sheet.append(("Meier", "Linz")))
    saved = load_workbook(_export(source, "Kunden\nMeier"))
    assert re.match(r"[<(]+PERSON_00000000", saved.active.title)
    assert (saved.active["A1"].value, saved.active["B1"].value) == (None, "Linz")


def test_array_formula_keeps_its_range(tmp_path: Path) -> None:
    def fill(sheet: Any) -> None:
        sheet["A1"] = ArrayFormula("A1:A3", '=B1:B3&" Meier"')

    source = _workbook(tmp_path / "formula.xlsx", fill)
    assert "Meier" in _extract(source).text
    formula = load_workbook(_export(source, "Meier")).active["A1"].value
    assert isinstance(formula, ArrayFormula)
    assert (formula.ref, formula.text) == ("A1:A3", '=B1:B3&" <<PERSON_00000000>>"')


def test_cell_text_is_the_same_for_reading_and_saving() -> None:
    assert xlsx_cell_text(None) == xlsx_cell_text(DataTableFormula("A1:B2")) == ""
    assert xlsx_cell_text(ArrayFormula("A1:A2", "=B1:B2")) == "=B1:B2"
    assert xlsx_cell_text(12.5) == "12.5"


def test_value_in_a_cell_that_is_covered_by_a_merged_one(tmp_path: Path) -> None:
    # Excel hides such a value, but it is in the file and the view shows it.
    def fill(sheet: Any) -> None:
        sheet["A1"] = "Kunde"
        sheet.merge_cells("A1:B1")

    def cover(xml: str) -> str:
        cell = '<c r="B1" t="inlineStr"><is><t>Hans Meier</t></is></c>'
        return re.sub(r'(<c r="A1".*?</c>)(<c r="B1"[^>]*/>)?', rf"\1{cell}", xml)

    source = _patched(_workbook(tmp_path / "covered.xlsx", fill), cover)
    assert "Hans Meier" in _extract(source).text
    saved = _export(source, "Hans Meier")
    assert load_workbook(saved).active["A1"].value == "Kunde"
    assert "Meier" not in _raw(saved)


def test_cells_outside_of_the_stated_range_are_read(tmp_path: Path) -> None:
    # The export writes these cells, so the user has to see them before.
    def fill(sheet: Any) -> None:
        sheet.append(("Kunde", "Hans Meier"))
        sheet.append(("Ort", "Linz"))

    source = _patched(
        _workbook(tmp_path / "range.xlsx", fill),
        lambda xml: re.sub(r'<dimension ref="[^"]*"', '<dimension ref="A1"', xml),
    )
    assert _extract(source).text == "Kunden\nKunde\tHans Meier\nOrt\tLinz"
    assert "Meier" not in _raw(_export(source, "Hans Meier"))
