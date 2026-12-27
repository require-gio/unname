"""Nothing stays in a saved workbook that its cells do not show.

Filters, rules for colors, tables, styles and pivot tables repeat text of the cells, or contain
text that nobody saw in the review. The saved copy masks the first and forgets the second.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.comments import Comment
from openpyxl.drawing.image import Image as Picture
from openpyxl.formatting.rule import CellIsRule, ColorScaleRule, FormulaRule, Rule
from openpyxl.pivot.cache import CacheDefinition, CacheField, CacheSource, WorksheetSource
from openpyxl.pivot.fields import Text
from openpyxl.pivot.record import Record, RecordList
from openpyxl.pivot.table import Location, TableDefinition
from openpyxl.styles import Font, NamedStyle, PatternFill
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.styles.numbers import NumberFormat
from openpyxl.styles.table import TableStyle, TableStyleElement, TableStyleList
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.filters import (
    CustomFilter,
    CustomFilters,
    DateGroupItem,
    FilterColumn,
    Filters,
    SortCondition,
    SortState,
)
from openpyxl.worksheet.scenario import InputCells, Scenario
from openpyxl.worksheet.table import Table, TableColumn, TableFormula, TableStyleInfo
from openpyxl.worksheet.worksheet import Worksheet
from openpyxl.writer.excel import ExcelWriter
from PIL import Image

from presidio_sidecar import exporting
from presidio_sidecar.document_workflow import DocumentEdits, export_processed_document
from presidio_sidecar.exporting import ExportError, _verify_xlsx_targets
from presidio_sidecar.grid_model import build_grid
from presidio_sidecar.hidden_text import MaskedPlace, ReviewedText
from presidio_sidecar.processing import AppliedFinding, FindingKind, ProcessingMode, Reversibility
from presidio_sidecar.value_matching import Repetition
from presidio_sidecar.xlsx_hidden import keep_only_cells
from test_turned_text import _extract

VALUE = "Hans Meier"
CODE = "<<PERSON_1>>"
SECRET = "Geheim"
BOTH = f"{VALUE} {SECRET}"
RED = PatternFill(bgColor="FF0000")
Change = Callable[[Workbook, Worksheet], object]


def _workbook(path: Path, *changes: Change) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Liste"
    for row in (
        ("Name", "Ort", "Betrag"),
        (VALUE, "Wien", 10),
        ("Eva Huber", "Graz", 20),
        (VALUE, "Linz", 30),
    ):
        sheet.append(row)
    for change in changes:
        change(workbook, sheet)
    workbook.save(path)
    return path


def _export(source: Path, *values: str, code: str = CODE) -> Path:
    """Masks these values in all cells, as the app does."""

    document = _extract(source)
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
                output_end=len(output) + len(code),
            )
        )
        output, cursor = output + code, match.end()
    result = export_processed_document(
        source,
        source.with_name("saved.xlsx"),
        document=document,
        source_text=document.text,
        processing=DocumentEdits(output + document.text[cursor:], tuple(applied)),
    )
    return result.path


def _all_xml(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        return "\n".join(name + archive.read(name).decode() for name in archive.namelist())


def _rule(rule: Rule, where: str = "A2:A4") -> Change:
    return lambda _workbook, sheet: sheet.conditional_formatting.add(where, rule)


def _filter(*columns: FilterColumn, sort: SortState | None = None) -> Change:
    def change(_workbook: Workbook, sheet: Worksheet) -> None:
        sheet.auto_filter.ref = "A1:C4"
        sheet.auto_filter.filterColumn = list(columns)
        sheet.auto_filter.sortState = sort

    return change


def _table(
    name: str = "Tabelle1",
    columns: Callable[[list[TableColumn]], object] | None = None,
    **options: object,
) -> Change:
    def change(_workbook: Workbook, sheet: Worksheet) -> None:
        table = Table(displayName=name, ref="A1:C4", **options)
        table._initialise_columns()
        for column, cell in zip(table.tableColumns, sheet[1][:3], strict=True):
            column.name = cell.value
        if columns:
            columns(table.tableColumns)
        sheet.add_table(table)

    return change


def _pivot(_workbook: Workbook, sheet: Worksheet) -> None:
    pivot = TableDefinition(
        name=BOTH, cacheId=1, dataCaption="Werte", location=Location("H1:H3", 1, 1, 1)
    )
    source = CacheSource(type="worksheet", worksheetSource=WorksheetSource("A1:B2", sheet="Liste"))
    pivot.cache = CacheDefinition(
        cacheSource=source, cacheFields=[CacheField(name="Name")], refreshedBy=BOTH
    )
    pivot.cache.records = RecordList(r=[Record(_fields=[Text(v=BOTH)])])
    sheet.add_pivot(pivot)


def _named(kind: str) -> Change:
    name = DefinedName(f"Kunde_{SECRET}", attr_text=f'"{BOTH}"', comment=BOTH)
    return lambda workbook, sheet: {"book": workbook, "sheet": sheet}[kind].defined_names.add(name)


def _style(workbook: Workbook, sheet: Worksheet) -> None:
    workbook.add_named_style(NamedStyle(name=BOTH, font=Font(bold=True)))
    sheet["B2"].style = BOTH


def _table_style(workbook: Workbook, sheet: Worksheet) -> None:
    red = workbook._differential_styles.add(DifferentialStyle(fill=RED))
    style = TableStyle(name=BOTH, tableStyleElement=[TableStyleElement("headerRow", dxfId=red)])
    workbook._table_styles = TableStyleList(defaultTableStyle=BOTH, tableStyle=[style])
    _table(tableStyleInfo=TableStyleInfo(name=BOTH))(workbook, sheet)


def _theme(name: str) -> bytes:
    colors = f'<a:clrScheme name="{name}"><a:dk1><a:srgbClr val="123456"/></a:dk1></a:clrScheme>'
    fonts = f'<a:fontScheme name="{name}"><a:latin typeface="Calibri"/></a:fontScheme>'
    space = "http://schemas.openxmlformats.org/drawingml/2006/main"
    parts = f"<a:themeElements>{colors}{fonts}</a:themeElements><!-- {name} -->"
    return f'<a:theme xmlns:a="{space}" name="{name}">{parts}</a:theme>'.encode()


#: Places of a workbook that the review does not show.
PLACES: dict[str, Change] = {
    "filter": _filter(FilterColumn(colId=0, filters=Filters(filter=[BOTH]))),
    "filter with a condition": _filter(
        FilterColumn(
            colId=0, customFilters=CustomFilters(customFilter=[CustomFilter(val=f"*{BOTH}*")])
        )
    ),
    "own order": _filter(
        sort=SortState(ref="A2:C4", sortCondition=[SortCondition("A2:A4", customList=BOTH)])
    ),
    "rule with a formula": _rule(FormulaRule(formula=[f'$A2="{BOTH}"'], fill=RED)),
    "rule with a value": _rule(CellIsRule(operator="equal", formula=[f'"{BOTH}"'], fill=RED)),
    "rule with a text": _rule(
        Rule(type="containsText", operator="containsText", text=BOTH, formula=[f'"{BOTH}"=A2'])
    ),
    "rule with a scale": _rule(
        ColorScaleRule("formula", f'LEN("{BOTH}")', "FF0000", end_type="max", end_color="00FF00")
    ),
    "name in the workbook": _named("book"),
    "name in the sheet": _named("sheet"),
    "number format": lambda _workbook, sheet: setattr(sheet["C2"], "number_format", f'"{BOTH}" 0'),
    "number format of a rule": _rule(
        Rule(
            type="expression",
            formula=["$C2>5"],
            dxf=DifferentialStyle(numFmt=NumberFormat(170, f'"{BOTH}" 0')),
        )
    ),
    "style": _style,
    "style of a table": _table_style,
    "table": _table(comment=BOTH),
    "column of a table": _table(columns=lambda columns: setattr(columns[0], "uniqueName", BOTH)),
    "formula of a table": _table(
        columns=lambda columns: setattr(
            columns[2], "calculatedColumnFormula", TableFormula(attr_text=f'"{BOTH}"')
        )
    ),
    "pivot table": _pivot,
    "scenario": lambda _workbook, sheet: sheet.scenarios.append(
        Scenario(name=BOTH, user=BOTH, comment=BOTH, inputCells=[InputCells(r="A2", val=BOTH)])
    ),
    "name for a program": lambda _workbook, sheet: setattr(
        sheet.sheet_properties, "codeName", BOTH
    ),
    "name of the workbook for a program": lambda workbook, _sheet: setattr(
        workbook, "code_name", BOTH
    ),
    "theme": lambda workbook, _sheet: setattr(workbook, "loaded_theme", _theme(BOTH)),
}


@pytest.mark.parametrize("place", PLACES)
def test_text_outside_of_the_cells_does_not_stay(tmp_path: Path, place: str) -> None:
    source = _workbook(tmp_path / "source.xlsx", PLACES[place])
    assert SECRET in _all_xml(source)
    saved = _export(source)
    assert SECRET not in _all_xml(saved)
    assert "Meier" not in _all_xml(saved)
    rows = list(load_workbook(saved).active.values)
    assert [row[:3] for row in rows] == [
        ("Name", "Ort", "Betrag"),
        (CODE, "Wien", 10),
        ("Eva Huber", "Graz", 20),
        (CODE, "Linz", 30),
    ]


@pytest.mark.parametrize("place", PLACES)
def test_the_check_finds_a_masked_value_that_is_left(tmp_path: Path, place: str) -> None:
    path = _workbook(tmp_path / "saved.xlsx", PLACES[place])
    masked = MaskedPlace(0, len(VALUE), CODE, Repetition.WORD)
    with pytest.raises(ExportError, match="versteckten Text"):
        _verify_xlsx_targets(path, {}, {}, ReviewedText(VALUE, [masked]))


def test_only_the_cells_are_saved_if_something_around_them_cannot_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts = []

    def fail(workbook: Workbook, reviewed: ReviewedText) -> None:
        attempts.append([len(sheet.tables) for sheet in workbook.worksheets])
        if any(sheet.tables for sheet in workbook.worksheets):
            raise ValueError("not possible")
        keep_only_cells(workbook, reviewed)

    monkeypatch.setattr(exporting, "keep_only_cells", fail)
    saved = load_workbook(_export(_workbook(tmp_path / "source.xlsx", _table()))).active
    assert attempts == [[1], [0]]
    assert (saved["A2"].value, saved["B2"].value) == (CODE, "Wien")


def test_a_failed_attempt_cannot_damage_the_next_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real, archives = ExcelWriter.save, []

    def fail(writer: ExcelWriter) -> None:
        archives.append(writer._archive)
        if len(archives) > 1:
            return real(writer)
        writer._archive.writestr("half.xml", SECRET * 999)
        raise ValueError("not possible")

    source = _workbook(tmp_path / "source.xlsx", _table())
    monkeypatch.setattr(ExcelWriter, "save", fail)
    result = _export(source)
    saved = result.read_bytes()
    # Python does this as soon as nothing uses the archive any more.
    archives[0].close()
    assert len(archives) == 2
    assert result.read_bytes() == saved
    assert load_workbook(result).active["A2"].value == CODE


@pytest.mark.parametrize(
    "value",
    ["Style", "Table", "Text", "Theme", "Normal", "Medium", "General", "Office", "Solid", "Equal"],
)
def test_words_of_the_file_format_raise_no_false_alarm(tmp_path: Path, value: str) -> None:
    source = _workbook(
        tmp_path / "source.xlsx",
        lambda _workbook, sheet: setattr(sheet["D2"], "value", value),
        lambda _workbook, sheet: setattr(sheet["C2"], "number_format", "DD.MM.YYYY"),
        _rule(FormulaRule(formula=[f'$A2="{SECRET}"'], fill=RED)),
        _style,
        _table(comment=BOTH),
    )
    saved = load_workbook(_export(source, value, VALUE)).active
    assert saved["D2"].value == CODE
    assert saved["C2"].number_format == "DD.MM.YYYY"


# -- Rules for the look of cells -------------------------------------------------------


@pytest.mark.parametrize(
    ("formula", "saved"),
    [
        (f'$A2="{VALUE}"', f'$A2="{CODE}"'),
        ('OR($B2="Wien",$B2="WIEN")', 'OR($B2="Wien",$B2="WIEN")'),
        # Not in the cells, so it is false for all of them, just as the neutral text.
        (f'OR(B2="{SECRET}",B2="Paris",B2="{SECRET}")', 'OR(B2="Text1",B2="Text2",B2="Text1")'),
        ('ISNUMBER(SEARCH("*Hans Meier*",A2))', f'ISNUMBER(SEARCH("*{CODE}*",A2))'),
        # An empty text is true for all empty cells, and these are no names.
        ('OR($A2="",$A2="-",COUNTIF(C:C,">5")>1,$B2="x")', None),
        ('$A2="sagt ""Hans Meier"""', '$A2="Text1"'),
        ("'Liste'!$C2>5", None),
        # A sheet that is called like the masked name.
        ("'Hans Meier'!$C2>5", ""),
    ],
)
def test_a_rule_works_as_before(tmp_path: Path, formula: str, saved: str | None) -> None:
    rule = FormulaRule(formula=[formula], fill=RED, stopIfTrue=True)
    sheet = load_workbook(_export(_workbook(tmp_path / "source.xlsx", _rule(rule)))).active
    rules = [rule for formatting in sheet.conditional_formatting for rule in formatting.rules]
    expected = formula if saved is None else saved
    assert [rule.formula for rule in rules] == ([[expected]] if expected else [])
    assert all(rule.dxf.fill.bgColor.rgb == "00FF0000" and rule.stopIfTrue for rule in rules)


def test_rules_keep_their_order(tmp_path: Path) -> None:
    def rules(sheet: Worksheet) -> list[tuple[str, int, str | None]]:
        return [
            (str(found.sqref), rule.priority, rule.text)
            for found in sheet.conditional_formatting
            for rule in found.rules
        ]

    def text(value: str) -> Rule:
        return Rule(type="containsText", operator="containsText", text=value, formula=["TRUE"])

    source = _workbook(
        tmp_path / "source.xlsx",
        _rule(text("Wien"), "B2:B4"),
        _rule(text(VALUE), "A2:A4 C2"),
        _rule(ColorScaleRule("num", 5, "FF0000", end_type="max", end_color="00FF00"), "C2:C4"),
        _rule(text("Graz"), "B2:B4"),
    )
    before = rules(load_workbook(source).active)
    assert [text for _place, _order, text in before].count(VALUE) == 1
    after = rules(load_workbook(_export(source)).active)
    assert after == [(*place, CODE if text == VALUE else text) for *place, text in before]


# -- Filters ---------------------------------------------------------------------------


def test_a_filter_keeps_the_values_that_the_cells_show(tmp_path: Path) -> None:
    def hide(_workbook: Workbook, sheet: Worksheet) -> None:
        sheet.row_dimensions[3].hidden = True

    columns = [
        FilterColumn(colId=0, filters=Filters(filter=[VALUE, SECRET, "Hans  Meier"], blank=True)),
        FilterColumn(colId=1, hiddenButton=True),
        FilterColumn(
            colId=2,
            filters=Filters(
                filter=["10"], dateGroupItem=[DateGroupItem(2024, 5, 17, dateTimeGrouping="day")]
            ),
        ),
    ]
    saved = load_workbook(_export(_workbook(tmp_path / "a.xlsx", _filter(*columns), hide))).active
    assert saved.auto_filter.ref == "A1:C4"
    first, second = saved.auto_filter.filterColumn
    assert (first.colId, first.filters.filter, first.filters.blank) == (0, [CODE], True)
    assert (second.colId, second.hiddenButton, second.filters) == (1, True, None)
    assert saved.row_dimensions[3].hidden


# -- Tables ----------------------------------------------------------------------------


def _formula(formula: str, cell: str = "E2") -> Change:
    return lambda _workbook, sheet: setattr(sheet[cell], "value", formula)


def test_a_table_keeps_its_name_if_a_formula_uses_it(tmp_path: Path) -> None:
    source = _workbook(tmp_path / "a.xlsx", _formula("=SUM(Umsatz[Betrag])"), _table(name="Umsatz"))
    assert list(load_workbook(_export(source)).active.tables) == ["Umsatz"]


def test_other_tables_get_a_neutral_name(tmp_path: Path) -> None:
    def second(workbook: Workbook, _sheet: Worksheet) -> None:
        sheet = workbook.create_sheet("Orte")
        sheet.append(("Ort", "Land"))
        sheet.append(("Wien", "Table1"))
        table = Table(displayName=f"Orte{SECRET}", ref="A1:B2")
        sheet.add_table(table)

    source = _workbook(tmp_path / "a.xlsx", _table(name="Kunden_Meier"), second)
    saved = load_workbook(_export(source))
    assert [name for sheet in saved.worksheets for name in sheet.tables] == ["Table1", "Table2"]
    assert SECRET not in _all_xml(tmp_path / "saved.xlsx")


def test_the_columns_of_a_table_are_called_like_its_cells(tmp_path: Path) -> None:
    """Excel repairs a file in which they are different."""

    def headers(_workbook: Workbook, sheet: Worksheet) -> None:
        sheet["A1"], sheet["B1"], sheet["A4"] = VALUE, "Ort\nLand", "Summe"

    def total(columns: list[TableColumn]) -> None:
        columns[0].totalsRowLabel = BOTH
        columns[2].totalsRowFunction = "custom"
        columns[2].totalsRowFormula = TableFormula(attr_text=f'"{SECRET}"')

    source = _workbook(tmp_path / "a.xlsx", headers, _table(columns=total, totalsRowCount=1))
    (table,) = load_workbook(_export(source)).active.tables.values()
    assert [column.name for column in table.tableColumns] == [CODE, "Ort\nLand", "Betrag"]
    assert 'name="Ort_x000a_Land"' in _all_xml(tmp_path / "saved.xlsx")
    assert table.tableColumns[0].totalsRowLabel == "Summe"
    assert table.tableColumns[2].totalsRowFunction is None


def test_a_table_without_a_clear_header_becomes_normal_cells(tmp_path: Path) -> None:
    def headers(_workbook: Workbook, sheet: Worksheet) -> None:
        sheet["A1"], sheet["B1"] = VALUE, "Eva Huber"

    source = _workbook(tmp_path / "a.xlsx", headers, _table())
    saved = load_workbook(_export(source, VALUE, "Eva Huber")).active
    assert not saved.tables
    assert [cell.value for cell in saved[1]] == [CODE, CODE, "Betrag"]


def test_a_table_without_a_header_can_stay(tmp_path: Path) -> None:
    def names(columns: list[TableColumn]) -> None:
        for column, name in zip(columns, (SECRET, "Stadt", "Preis"), strict=True):
            column.name = name

    source = _workbook(
        tmp_path / "a.xlsx",
        _formula("=SUM(Umsatz[Preis])"),
        _table(name="Umsatz", columns=names, headerRowCount=0),
    )
    (table,) = load_workbook(_export(source)).active.tables.values()
    assert [column.name for column in table.tableColumns] == ["Text1", "Text2", "Preis"]


def test_a_table_keeps_a_formula_that_its_cells_show(tmp_path: Path) -> None:
    formula = "Umsatz[[#This Row],[Betrag]]*0.19"

    def column(columns: list[TableColumn]) -> None:
        columns[2].calculatedColumnFormula = TableFormula(attr_text=formula)

    source = _workbook(
        tmp_path / "a.xlsx", _formula(f"={formula}", "C2"), _table(name="Umsatz", columns=column)
    )
    (table,) = load_workbook(_export(source)).active.tables.values()
    assert table.tableColumns[2].calculatedColumnFormula.attr_text == formula


# -- Styles ----------------------------------------------------------------------------


def test_cells_and_tables_keep_their_look(tmp_path: Path) -> None:
    source = _workbook(tmp_path / "a.xlsx", _style, _table_style)
    saved = load_workbook(_export(source))
    assert saved.active["B2"].font.bold
    assert saved.active["B2"].style == "Style1"
    (style,) = saved._table_styles.tableStyle
    (table,) = saved.active.tables.values()
    assert table.tableStyleInfo.name == style.name == saved._table_styles.defaultTableStyle
    red = saved._differential_styles.styles[style.tableStyleElement[0].dxfId]
    assert red.fill.bgColor.rgb == "00FF0000"


@pytest.mark.parametrize(
    ("code", "saved"),
    [
        ('0.00" kg"', '0.00" kg"'),
        ("[$€-407] #,##0.00", "[$€-407] #,##0.00"),
        ("DD.MM.YYYY", "DD.MM.YYYY"),
        ('"Hans Meier" 0', "General"),
        (r"\H\a\n\s\ \M\e\i\e\r 0", "General"),
        ("[$Hans Meier-407] 0", "General"),
    ],
)
def test_number_formats_keep_their_units(tmp_path: Path, code: str, saved: str) -> None:
    source = _workbook(
        tmp_path / "a.xlsx", lambda _workbook, sheet: setattr(sheet["C2"], "number_format", code)
    )
    assert load_workbook(_export(source)).active["C2"].number_format == saved


def test_colors_and_fonts_of_the_theme_stay(tmp_path: Path) -> None:
    source = _workbook(tmp_path / "a.xlsx", PLACES["theme"])
    theme = load_workbook(_export(source)).loaded_theme.decode()
    assert 'val="123456"' in theme and 'typeface="Calibri"' in theme
    assert theme.count('name="Style1"') == 3


def test_a_damaged_theme_does_not_prevent_saving(tmp_path: Path) -> None:
    def damage(workbook: Workbook, _sheet: Worksheet) -> None:
        workbook.loaded_theme = b"<a:theme"

    saved = load_workbook(_export(_workbook(tmp_path / "a.xlsx", damage)))
    assert saved.active["A2"].value == CODE


def test_what_is_printed_stays(tmp_path: Path) -> None:
    def printed(_workbook: Workbook, sheet: Worksheet) -> None:
        sheet.print_area, sheet.print_title_rows = "A1:B4", "1:1"

    source = _workbook(tmp_path / "a.xlsx", printed, _named("book"), _named("sheet"))
    saved = load_workbook(_export(source)).active
    assert (saved.print_area, saved.print_title_rows) == ("'Liste'!$A$1:$B$4", "$1:$1")


# -- Parts that the import does not read -----------------------------------------------


def _repacked(path: Path, change: Callable[[str, bytes], tuple[str, bytes] | None]) -> Path:
    """The same file with other parts. ``change`` returns the new name and content, or None."""

    with zipfile.ZipFile(path) as archive:
        parts = [(name, archive.read(name)) for name in archive.namelist()]
    changed = [change(*part) for part in parts]
    assert changed != parts
    with zipfile.ZipFile(path, "w") as archive:
        for part in filter(None, changed):
            archive.writestr(*part)
    return path


def _without(start: str) -> Callable[[Path], Path]:
    return lambda path: _repacked(
        path, lambda name, data: None if name.startswith(start) else (name, data)
    )


def _with_text(start: str, old: str, new: str) -> Callable[[Path], Path]:
    return lambda path: _repacked(
        path,
        lambda name, data: (
            name,
            data.replace(old.encode(), new.encode()) if name.startswith(start) else data,
        ),
    )


def _with_charts(workbook: Workbook, sheet: Worksheet) -> None:
    for parent in (sheet, workbook.create_chartsheet("Diagramm")):
        chart = BarChart()
        chart.title = BOTH
        chart.add_data(Reference(sheet, min_col=3, min_row=1, max_row=4), titles_from_data=True)
        parent.add_chart(chart)
    picture = BytesIO()
    Image.new("RGB", (40, 20), "white").save(picture, "PNG")
    sheet.add_image(Picture(picture), "E9")


def test_the_copy_leaves_out_charts_and_pictures_and_says_so(tmp_path: Path) -> None:
    source = _workbook(tmp_path / "source.xlsx", _with_charts)
    extracted = _extract(source)
    # A chart and a picture on the sheet, and a chart on a sheet of its own.
    assert extracted.removed_pictures == 3
    grid = build_grid("job", extracted, source)
    assert grid is not None and [sheet["name"] for sheet in grid.layout["sheets"]] == ["Liste"]
    saved = _export(source)
    assert SECRET not in _all_xml(saved)
    with zipfile.ZipFile(saved) as archive:
        assert not re.search("chart|media|drawing", " ".join(archive.namelist()))
    workbook = load_workbook(saved)
    assert workbook.sheetnames == ["Liste"] and workbook.active["A2"].value == CODE


def test_charts_and_pictures_in_other_folders_do_not_stay(tmp_path: Path) -> None:
    def move(name: str, data: bytes) -> tuple[str, bytes]:
        # Not every program uses the usual folders.
        for usual, other in (("xl/charts/", "xl/graphs/"), ("xl/media/", "xl/files/")):
            name, data = name.replace(usual, other), data.replace(usual.encode(), other.encode())
        return name, data

    source = _repacked(_workbook(tmp_path / "source.xlsx", _with_charts), move)
    saved = _export(source)
    assert SECRET not in _all_xml(saved)
    with zipfile.ZipFile(saved) as archive:
        assert not re.search("chart|graph|media|files|drawing", " ".join(archive.namelist()))
    assert load_workbook(saved).sheetnames == ["Liste"]


def _commented(_workbook: Workbook, sheet: Worksheet) -> None:
    sheet["B2"].comment = Comment("Notiz", "Test")


def _linked(_workbook: Workbook, sheet: Worksheet) -> None:
    sheet["B2"].hyperlink = "https://example.org"


#: Parts outside of the cells that Excel can repair, but openpyxl cannot read.
DAMAGED: dict[str, tuple[Change, Callable[[Path], Path]]] = {
    "missing comment": (_commented, _without("xl/comments")),
    "damaged comment": (_commented, _with_text("xl/comments", "</authors>", "<authors>")),
    "link without a target": (_linked, _without("xl/worksheets/_rels/")),
    "missing pivot table": (_pivot, _without("xl/pivotTables/pivotTable")),
    "missing data of a pivot table": (_pivot, _without("xl/pivotCache/pivotCacheDefinition")),
    "table with a space in its name": (
        _table("Tabelle1"),
        _with_text("xl/tables/", '"Tabelle1"', '"Tabelle 1"'),
    ),
    "missing table": (_table(), _without("xl/tables/")),
    "rule with an unknown color": (
        _rule(FormulaRule(formula=["$C2>15"], fill=RED), "C2:C4"),
        _with_text("xl/worksheets/sheet1", 'dxfId="0"', 'dxfId="7"'),
    ),
}


@pytest.mark.parametrize("part", DAMAGED)
def test_a_damaged_part_outside_of_the_cells_does_not_prevent_saving(
    tmp_path: Path, part: str
) -> None:
    def bold(_workbook: Workbook, sheet: Worksheet) -> None:
        sheet["B2"].font, sheet.column_dimensions["A"].width = Font(bold=True), 33

    change, damage = DAMAGED[part]
    source = damage(_workbook(tmp_path / "source.xlsx", bold, change))
    with pytest.raises(Exception, match="."):
        load_workbook(source)
    grid = build_grid("job", _extract(source), source)
    saved = load_workbook(_export(source)).active
    assert [row[:3] for row in saved.values][1:3] == [(CODE, "Wien", 10), ("Eva Huber", "Graz", 20)]
    assert (saved["B2"].font.bold, saved.column_dimensions["A"].width) == (True, 33)
    assert grid is not None and grid.layout["sheets"][0]["rows"] == 4


def test_a_damaged_comment_does_not_cost_the_rules_and_tables(tmp_path: Path) -> None:
    changes = (_commented, _rule(FormulaRule(formula=["$C2>15"], fill=RED), "C2:C4"), _table())
    source = _without("xl/comments")(_workbook(tmp_path / "source.xlsx", *changes))
    saved = load_workbook(_export(source)).active
    assert len(saved.tables) == len(saved.conditional_formatting) == 1
