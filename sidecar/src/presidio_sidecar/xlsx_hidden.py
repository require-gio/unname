"""Keep out of a saved workbook what is not in its cells.

A workbook contains more text than its cells: the values of a filter, rules that color a cell,
names of tables and styles, and the data behind a pivot table. The review shows none of it, so
nobody could check it for names. The saved copy only keeps such a text if the cells contain it
as well. Otherwise it gets a neutral one, so that the workbook still looks the same.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from io import BytesIO
from itertools import count
from pathlib import Path
from typing import Any, Final
from zipfile import ZIP_DEFLATED, ZipFile

from lxml import etree
from openpyxl import load_workbook
from openpyxl.descriptors import MatchPattern, Set
from openpyxl.descriptors.serialisable import Serialisable
from openpyxl.formatting.rule import Rule
from openpyxl.styles.colors import Color
from openpyxl.styles.fonts import Font
from openpyxl.styles.numbers import NumberFormat
from openpyxl.utils.cell import range_boundaries
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.filters import AutoFilter
from openpyxl.worksheet.scenario import ScenarioList
from openpyxl.worksheet.table import Table
from openpyxl.worksheet.worksheet import Worksheet

from .extraction.xlsx_cells import xlsx_cell_text
from .hidden_text import ReviewedText

#: The names that this module gives, and those of the table styles that Excel has itself.
_NEUTRAL: Final = re.compile(
    r"\b(?:(?:Text|Style|Table)\d+|(?:Table|Pivot)Style(?:Light|Medium|Dark)\d+)\b"
)
_TABLE_STYLE: Final = re.compile(r"TableStyle(?:Light|Medium|Dark)\d+")
#: A formula can have texts, and names of sheets in single quotes.
_QUOTED: Final = re.compile(r"""'(?:[^']|'')*'|"((?:[^"]|"")*)\"""")
#: What a number format adds to the number: "text", \t or the currency in [$EUR-407].
_LITERAL: Final = re.compile(r'"([^"]*)"|\\(.)|\[\$([^\]-]*)[^\]]*\]|.', re.DOTALL)
#: Shorter texts of a formula are no names, but signs, formats and conditions like ">5".
_WORD: Final = re.compile(r"[^\W\d_]{3}")

#: What openpyxl reads next to the cells, although the saved copy never contains it.
_NEVER_SAVED: Final = frozenset({"comments", "drawing", "hyperlinks", "pivotCaches", "pivotTable"})
_DECORATION: Final = frozenset({"autoFilter", "conditionalFormatting", "tableParts"})


def open_workbook(path: Path, *, data_only: bool = False, only_cells: bool = False) -> Workbook:
    """Opens a workbook, if need be without a damaged part that is not in its cells.

    The import only reads the cells. So a missing comment or a table with an invalid name would
    not turn up before saving, and then only a text file could be saved. ``only_cells`` leaves
    out everything that can be damaged.
    """

    options = {"data_only": data_only, "keep_links": False}
    if not only_cells:
        try:
            return load_workbook(path, **options)
        except Exception:
            try:
                return load_workbook(_without_parts(path, _NEVER_SAVED), **options)
            except Exception:
                pass
    return load_workbook(_without_parts(path, _NEVER_SAVED | _DECORATION), **options)


def _without_parts(path: Path, unwanted: frozenset[str]) -> BytesIO:
    """The file without these parts of its sheets, and without the relationships to them."""

    result = BytesIO()
    with ZipFile(path) as source, ZipFile(result, "w", ZIP_DEFLATED) as target:
        for name in source.namelist():
            data = source.read(name)
            if name.endswith((".xml", ".rels")) and (root := _parsed(data)) is not None:
                for part in root.xpath("/*/*"):
                    relationship = part.get("Type", "").rpartition("/")[2]
                    if (relationship or etree.QName(part).localname) in unwanted:
                        root.remove(part)
                data = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
            target.writestr(name, data)
    result.seek(0)
    return result


def keep_only_cells(workbook: Workbook, reviewed: ReviewedText) -> None:
    """Removes or replaces every text that is not in the cells as well."""

    texts = _Texts(reviewed)
    # Nobody checked what charts and pictures show. The review says that they are left out.
    for chart in workbook.chartsheets:
        workbook.remove(chart)
    workbook.defined_names.clear()
    workbook.code_name = None
    workbook.loaded_theme = _without_names(workbook.loaded_theme)
    formats = workbook._number_formats  # noqa: SLF001 – openpyxl has no public access.
    formats[:] = [_shown_format(code, reviewed) for code in formats]
    for style in workbook._differential_styles.styles:  # noqa: SLF001
        if style.numFmt is not None:
            style.numFmt.formatCode = _shown_format(style.numFmt.formatCode, reviewed)
    table_styles = _rename_styles(workbook, reviewed)
    for worksheet in workbook.worksheets:
        worksheet.defined_names.clear()
        worksheet.sheet_properties.codeName = None
        worksheet.scenarios = ScenarioList()
        # It has a copy of all its data. The cells that show its result stay.
        for parts in (worksheet._pivots, worksheet._charts, worksheet._images):  # noqa: SLF001
            parts.clear()
        _keep_shown_filters(worksheet.auto_filter, reviewed)
        for formatting in tuple(worksheet.conditional_formatting):
            rules = [rule for rule in formatting.rules if _keep_shown_rule(rule, texts)]
            del worksheet.conditional_formatting[formatting.sqref]
            for rule in rules:
                worksheet.conditional_formatting.add(formatting, rule)
    _keep_shown_tables(workbook.worksheets, reviewed, table_styles)


class _Texts:
    """The texts of formulas as the cells show them, or a neutral text for all others."""

    def __init__(self, reviewed: ReviewedText) -> None:
        self._reviewed = reviewed
        self._others: dict[str, str] = {}

    def shown(self, text: str) -> str:
        if not _WORD.search(text) and not self._reviewed.has_masked_value(text):
            return text
        # An empty text would be true for all empty cells.
        if shown := self._reviewed.shown(text):
            return shown
        if text not in self._others:
            names = (f"Text{number}" for number in count(len(self._others) + 1))
            self._others[text] = next(name for name in names if self._reviewed.shown(name) is None)
        return self._others[text]

    def formula(self, formula: str) -> str | None:
        """The formula with other texts, or None if the rest of it has a masked value."""

        def replace(match: re.Match[str]) -> str:
            if match[1] is None:
                return match[0]
            text = self.shown(match[1].replace('""', '"'))
            return '"' + text.replace('"', '""') + '"'

        rest = _QUOTED.sub(lambda match: match[0] if match[1] is None else "\0", formula)
        return None if self._reviewed.has_masked_value(rest) else _QUOTED.sub(replace, formula)


def _keep_shown_rule(rule: Rule, texts: _Texts) -> bool:
    """Whether a rule for the look of cells can stay, with the texts that they show."""

    limits = [
        limit
        for scale in (rule.colorScale, rule.dataBar, rule.iconSet)
        if scale is not None
        for limit in scale.cfvo
        if isinstance(limit.val, str)
    ]
    formulas = [texts.formula(formula) for formula in (*rule.formula, *(it.val for it in limits))]
    if None in formulas:
        return False
    rule.formula = formulas[: len(rule.formula)]
    for limit, formula in zip(limits, formulas[len(rule.formula) :], strict=True):
        limit.val = formula
    if rule.text is not None:
        rule.text = texts.shown(rule.text)
    return True


def _keep_shown_filters(criteria: AutoFilter, reviewed: ReviewedText) -> None:
    """Keeps lists of values that the cells show. The rows that are hidden stay hidden."""

    criteria.sortState = None
    columns = criteria.filterColumn or ()
    for column in columns:
        for key in ("top10", "customFilters", "dynamicFilter", "colorFilter", "iconFilter"):
            setattr(column, key, None)
        if (chosen := column.filters) is not None:
            # A date is in three numbers.
            values = () if chosen.dateGroupItem else map(reviewed.shown, chosen.filter)
            chosen.filter = list(dict.fromkeys(value for value in values if value))
            chosen.dateGroupItem = ()
            if not chosen.filter and not chosen.blank:
                column.filters = None
    # A column can also be in the list because it has no button.
    criteria.filterColumn = [
        column
        for column in columns
        if column.filters is not None or column.hiddenButton or not column.showButton
    ]


def _shown_format(code: str, reviewed: ReviewedText) -> str:
    """Units such as "kg" stay, although the review does not show them."""

    return "General" if reviewed.has_masked_value(_literal_text(code)) else code


def _literal_text(code: str) -> str:
    return _LITERAL.sub(lambda match: match[1] or match[2] or match[3] or "\0", code)


def _rename_styles(workbook: Workbook, reviewed: ReviewedText) -> dict[str, str]:
    """Gives all styles neutral names. Excel often makes them from the name of a file.

    Returns the new names of the styles for tables.
    """

    names = (f"Style{number}" for number in count(1))
    for style in workbook._named_styles:  # noqa: SLF001
        # Excel knows its own styles by their number.
        if style.builtinId is None or reviewed.has_masked_value(style.name):
            style.name = next(names)
    renamed: dict[str, str] = {}
    table_styles = workbook._table_styles  # noqa: SLF001
    if table_styles is not None:
        for style in table_styles.tableStyle or ():
            renamed[style.name] = style.name = next(names)
        for key in ("defaultTableStyle", "defaultPivotStyle"):
            name = getattr(table_styles, key)
            if name is not None and not _NEUTRAL.fullmatch(name):
                setattr(table_styles, key, renamed.get(name))
    return renamed


def _keep_shown_tables(
    worksheets: Iterable[Worksheet], reviewed: ReviewedText, styles: dict[str, str]
) -> None:
    tables = [(sheet, table) for sheet in worksheets for table in sheet.tables.values()]
    # A formula in a cell can contain the name of a table.
    taken = {
        table.displayName.casefold()
        for _sheet, table in tables
        if reviewed.shown(table.displayName) == table.displayName
    }
    names = (name for number in count(1) if (name := f"Table{number}").casefold() not in taken)
    for sheet in worksheets:
        sheet.tables.clear()
    for sheet, table in tables:
        if not _keep_shown_columns(sheet, table, reviewed):
            continue
        if table.displayName.casefold() not in taken:
            table.displayName = next(names)
        table.name = table.displayName
        # The connection to a database is not in the saved copy either.
        for key in ("comment", "tableType", "connectionId", "sortState"):
            setattr(table, key, None)
        if table.autoFilter is not None:
            _keep_shown_filters(table.autoFilter, reviewed)
        if (look := table.tableStyleInfo) is not None and look.name is not None:
            is_known = _TABLE_STYLE.fullmatch(look.name)
            look.name = look.name if is_known else styles.get(look.name)
        sheet.tables.add(table)


def _keep_shown_columns(sheet: Worksheet, table: Table, reviewed: ReviewedText) -> bool:
    """Whether the table can stay, with columns that are called as its cells say.

    Excel repairs a file where these names are different, missing or not unique. Without the
    table, its cells stay as they are.
    """

    left, top, right, bottom = range_boundaries(table.ref)
    columns = table.tableColumns
    if table.headerRowCount != 0:
        names = [xlsx_cell_text(value) for value in _row(sheet, top, left, right)]
    else:
        # Nobody sees them, but a formula can use them.
        names = [
            column.name if reviewed.shown(column.name) == column.name else f"Text{number}"
            for number, column in enumerate(columns, 1)
        ]
    if len(names) != len(columns) or len({name.casefold() for name in names} - {""}) < len(names):
        return False
    totals = _row(sheet, bottom, left, right) if table.totalsRowCount else [None] * len(names)
    for column, name, total in zip(columns, names, totals, strict=True):
        column.name = name
        if column.totalsRowLabel is not None:
            column.totalsRowLabel = total if isinstance(total, str) else None
        for key in ("calculatedColumnFormula", "totalsRowFormula"):
            formula = getattr(column, key)
            if formula is not None and reviewed.shown(formula.attr_text) != formula.attr_text:
                setattr(column, key, None)
        if column.totalsRowFunction == "custom" and column.totalsRowFormula is None:
            column.totalsRowFunction = None
        for key in ("uniqueName", "queryTableFieldId", "xmlColumnPr"):
            setattr(column, key, None)
    for part in (table, *columns):
        for key in ("headerRowCellStyle", "dataCellStyle", "totalsRowCellStyle"):
            setattr(part, key, None)
    return True


def _row(sheet: Worksheet, row: int, left: int, right: int) -> list[object]:
    cells = sheet.iter_rows(min_row=row, max_row=row, min_col=left, max_col=right, values_only=True)
    return list(next(cells))


def _without_names(theme: bytes | None) -> bytes | None:
    """The colors and fonts of a workbook, which are often called like a company."""

    root = _parsed(theme)
    if root is None:
        # openpyxl then writes the usual one.
        return None
    etree.strip_tags(root, etree.Comment, etree.ProcessingInstruction)
    for part in root.iter():
        if "name" in part.attrib:
            part.set("name", "Style1")
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def _parsed(data: bytes | None) -> Any:
    if data is None:
        return None
    try:
        return etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        return None


# -- Check of the saved file ------------------------------------------------


def hidden_workbook_texts(workbook: Workbook) -> Iterator[str]:
    """All texts of a workbook that are not in its cells, without neutral names."""

    yield from map(_literal_text, workbook._number_formats)  # noqa: SLF001
    names = [style.name for style in workbook._named_styles]  # noqa: SLF001
    if (theme := _parsed(workbook.loaded_theme)) is not None:
        names += [part.get("name", "") for part in theme.iter("{*}*")]
    yield from (_NEUTRAL.sub("", name) for name in (*names, workbook.code_name or ""))
    parts: list[Any] = [workbook._table_styles, *workbook._differential_styles.styles]  # noqa: SLF001
    for part in (workbook, *workbook.worksheets):
        parts += part.defined_names.values()
    for sheet in workbook.worksheets:
        parts += [sheet.sheet_properties, sheet.auto_filter, sheet.scenarios]
        parts += [rule for formatting in sheet.conditional_formatting for rule in formatting.rules]
        parts += [*sheet.tables.values(), *sheet._pivots, *sheet._charts]  # noqa: SLF001
    for part in parts:
        yield from (_NEUTRAL.sub("", text) for text in _free_texts(part))


def _free_texts(part: Any) -> Iterator[str]:
    """The fields of an openpyxl object that can contain anything.

    All others are numbers, places, or one of a few words such as "equal".
    """

    if isinstance(part, NumberFormat):
        yield _literal_text(part.formatCode)
    elif isinstance(part, Serialisable) and not isinstance(part, Font | Color):
        for name in dict.fromkeys((*part.__attrs__, *part.__elements__)):
            kind, value = getattr(type(part), name, None), getattr(part, name, None)
            if isinstance(value, str):
                if not isinstance(kind, Set | MatchPattern):
                    yield value
            elif isinstance(value, list | tuple):
                for item in value:
                    yield from [item] if isinstance(item, str) else _free_texts(item)
            else:
                yield from _free_texts(value)


__all__ = ["hidden_workbook_texts", "keep_only_cells", "open_workbook"]
