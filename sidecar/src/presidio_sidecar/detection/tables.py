"""Tables of a workbook or CSV file, read by row and column.

The text of such a file has one line per row, so the rules and models see "Trader",
"Dorfstraße 5", "30159" and "Hannover" as one sentence. Two things get lost that a reader
sees at once: where a cell ends, and which heading the column has.

- ``split_at_cells`` ends each value at its cell. One replacement for several cells
  would leave the others empty, also after translating back.
- ``heading_findings`` masks the columns whose heading leaves no doubt, such as "Straße".
  Streets like "Neue Welt 3" have no form that a rule could recognize.
- ``Tables.with_heading`` confirms a finding of the rules whose heading names its type.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final

from ..extraction.models import SegmentKind, TextSegment
from .columns import cell_position
from .context import LABEL_SCORE, names_type
from .models import ONLY_HERE_DETECTOR, Finding, FindingSource
from .pipeline import FORM_OF_ADDRESS

_TABLE_KINDS: Final = frozenset(
    {SegmentKind.CSV_CELL, SegmentKind.XLSX_CELL, SegmentKind.XLSX_FORMULA}
)
#: Longer cells are prose, not a heading.
_MAX_HEADING: Final = 60
#: At least this share of a column has to look like its heading says. In a form, the cell
#: below "Straße" is the next label.
_TYPICAL_SHARE: Final = 0.5
_LETTER = re.compile(r"[^\W\d_]")
_DIGIT = re.compile(r"\d")
_HEADING_END = " \t\r\n:*"
#: A cell of a name column in which neither a rule nor a model found anything.
NAME_COLUMN_DETECTOR: Final = "name_column"
_NAME_TYPES: Final = frozenset({"PERSON", "ORGANIZATION"})
#: Headings of columns with people, companies or both.
_NAMES: Final = re.compile(
    r"(?:(?:kunden|partner|lieferanten|mitarbeiter|mandanten|patienten|empfänger)?namen?"
    r"|name (?:des|der) \w+|(?:customer|client|employee|supplier|patient|partner) name"
    r"|kunden?|geschäftspartner|mandant|patient|mitarbeiter|kontoinhaber|empfänger|absender"
    r"|auftraggeber|lieferant|debitor|kreditor|customer|client|employee|supplier)"
    r"(?:/?-?in(?:nen)?)?",
    re.IGNORECASE,
)
_DEGREES: Final = re.compile(
    r"(?:,?\s+(?:[BM]\.?\s?(?:Sc|A|Eng|Ed)|MBA|LL\.?\s?[BM]|Ph\.?\s?D|MSc|BSc)\.?)+$"
)


@dataclass(frozen=True, slots=True)
class HeadingField:
    """A column heading that says what stands below it.

    ``heading`` has to match the whole heading: "E-Mail-Adresse" is no address.
    ``typical`` describes what most values look like, ``accepts`` every value to mask.
    ``beside`` names a type that another column of the table must have: a postcode belongs
    to an address only next to a street.
    """

    entity_type: str
    heading: re.Pattern[str]
    accepts: Callable[[str], bool]
    typical: Callable[[str], bool]
    detector: str
    beside: str | None = None


@dataclass(frozen=True, slots=True)
class _Table:
    headings: Mapping[str, str]
    #: The cells below each heading.
    columns: Mapping[str, Sequence[TextSegment]]


type _Row = dict[str, TextSegment]


class Tables:
    """The tables of all sheets, or none for other kinds of documents."""

    def __init__(
        self, text: str, layout: Sequence[TextSegment], fields: Iterable[HeadingField] = ()
    ) -> None:
        self._text = text
        self._fields = tuple(fields)
        self._cells = sorted(
            (segment for segment in layout if segment.kind in _TABLE_KINDS),
            key=lambda segment: segment.start,
        )
        self._starts = [cell.start for cell in self._cells]
        self._tables = tuple(self._read())
        self._heading_of = {
            cell.start: table.headings[column]
            for table in self._tables
            for column, cells in table.columns.items()
            for cell in cells
        }

    def __bool__(self) -> bool:
        return bool(self._cells)

    def split_at_cells(self, finding: Finding) -> Iterator[Finding]:
        """One finding per cell, or the unchanged finding if it stays within one."""

        cells = self._cells_of(finding)
        if len(cells) < 2:
            yield finding
            return
        for cell in cells:
            start, end = max(finding.start, cell.start), min(finding.end, cell.end)
            value = self._text[start:end]
            # Punctuation that ends up on its own says nothing.
            if any(character.isalnum() for character in value):
                yield replace(
                    finding,
                    start=start,
                    end=end,
                    text=value,
                    detector=_detector(finding.entity_type, value, finding.detector),
                )

    def joined_by_chance(self, finding: Finding) -> bool:
        """Whether a rule took the end of one cell and the start of the next for a value.

        "info@example.de" beside "511 123456" reads like the VAT ID "DE 511 123456", and
        "Eva Siering" beside "3626.77" like a street with its number. A value that really has
        several cells fills them. Only an address with a postcode may stand behind a name.
        """

        cells = self._cells_of(finding)
        if len(cells) < 2:
            return False
        rest = self._text[finding.end : cells[-1].end]
        if finding.entity_type != "STREET_ADDRESS" or finding.score < LABEL_SCORE:
            rest += self._text[cells[0].start : finding.start]
        return any(character.isalnum() for character in rest)

    def with_heading(self, finding: Finding, context: Iterable[str]) -> Finding:
        """Confirms a finding if the heading of its column names the type."""

        cells = self._cells_of(finding)
        heading = self._heading_of.get(cells[0].start) if len(cells) == 1 else None
        if (
            heading is None
            or finding.score >= LABEL_SCORE
            or not names_type(heading, finding.entity_type, context)
        ):
            return finding
        return replace(finding, score=LABEL_SCORE)

    def heading_findings(self) -> Iterator[Finding]:
        """The values of all columns whose heading says what they are."""

        for table in self._tables:
            found = {
                column: field
                for column, heading in table.headings.items()
                if (field := self._field(heading, table.columns.get(column, ()))) is not None
            }
            types = {field.entity_type for field in found.values() if field.beside is None}
            for column, field in found.items():
                if field.beside is not None and field.beside not in types:
                    continue
                for cell in table.columns[column]:
                    value, start = self._value(cell)
                    if field.entity_type == "PERSON":
                        value, start = _name_only(value, start)
                    if value and field.accepts(value):
                        yield Finding(
                            entity_type=field.entity_type,
                            start=start,
                            end=start + len(value),
                            # Above every model, which could take part of a street for a name.
                            score=1.0,
                            source=FindingSource.RULE,
                            text=value,
                            detector=_detector(field.entity_type, value, field.detector),
                        )

    def overlooked_names(self, findings: Iterable[Finding]) -> Iterator[Finding]:
        """Questions about the cells of a name column in which nothing was found.

        A model that sees "Bauer" between two numbers has nothing to go by. If it found a
        person or company in most other cells of the column, this one has a name as well.
        """

        found: dict[int, set[str]] = defaultdict(set)
        for finding in findings:
            for cell in self._cells_of(finding):
                found[cell.start].add(finding.entity_type)
        for table in self._tables:
            for column, heading in table.headings.items():
                cells = [cell for cell in table.columns.get(column, ()) if self._value(cell)[0]]
                if not _NAMES.fullmatch(heading):
                    continue
                names = sum(bool(found[cell.start] & _NAME_TYPES) for cell in cells)
                if names < _TYPICAL_SHARE * len(cells):
                    continue
                for cell in cells:
                    value, start = self._value(cell)
                    if not found[cell.start] and _LETTER.search(value):
                        yield Finding(
                            entity_type="PERSON",
                            start=start,
                            end=start + len(value),
                            score=0.25,
                            source=FindingSource.SUSPICION,
                            text=value,
                            detector=NAME_COLUMN_DETECTOR,
                        )

    def _field(self, heading: str, cells: Sequence[TextSegment]) -> HeadingField | None:
        values = [value for cell in cells if (value := self._value(cell)[0])]
        for field in self._fields:
            if values and field.heading.fullmatch(heading):
                typical = sum(field.typical(value) for value in values)
                if typical >= _TYPICAL_SHARE * len(values):
                    return field
        return None

    def _value(self, cell: TextSegment) -> tuple[str, int]:
        """The text of a cell without surrounding spaces and quotation marks, and its start.

        A formula has no value of its own: its text is the calculation.
        """

        if cell.kind is SegmentKind.XLSX_FORMULA:
            return "", cell.start
        raw = self._text[cell.start : cell.end]
        value = raw.strip(' \t\r\n"')
        return value, cell.start + (raw.index(value) if value else 0)

    def _cells_of(self, finding: Finding) -> list[TextSegment]:
        index = max(bisect_right(self._starts, finding.start) - 1, 0)
        cells: list[TextSegment] = []
        while index < len(self._cells) and self._cells[index].start < finding.end:
            if self._cells[index].end > finding.start:
                cells.append(self._cells[index])
            index += 1
        return cells

    def _read(self) -> Iterator[_Table]:
        sheets: dict[str, dict[int, _Row]] = defaultdict(lambda: defaultdict(dict))
        for cell in self._cells:
            if (position := cell_position(cell)) is not None:
                sheet, row, column = position
                sheets[sheet][row][column] = cell
        for rows in sheets.values():
            headings: dict[str, str] = {}
            columns: dict[str, list[TextSegment]] = defaultdict(list)
            previous = 0
            for number, row in sorted(rows.items()):
                if self._starts_table(
                    row, after_gap=number > previous + 1, has_table=bool(headings)
                ):
                    if headings:
                        yield _Table(headings, columns)
                    headings = {column: self._heading(cell) for column, cell in row.items()}
                    columns = defaultdict(list)
                else:
                    for column in headings.keys() & row.keys():
                        columns[column].append(row[column])
                previous = number
            if headings:
                yield _Table(headings, columns)

    def _heading(self, cell: TextSegment) -> str:
        value = " ".join(self._value(cell)[0].split()).rstrip(_HEADING_END)
        return value if len(value) <= _MAX_HEADING else ""

    def _starts_table(self, row: _Row, *, after_gap: bool, has_table: bool) -> bool:
        """Whether a row has the headings of a new table.

        Words without digits fill a normal row too. Below a table, they only count after a
        blank row or if one of them is a known heading.
        """

        values = [self._heading(cell) for cell in row.values()]
        words = sum(bool(_LETTER.search(value) and not _DIGIT.search(value)) for value in values)
        if len(values) < 2 or words * 2 <= len(values):
            return False
        return (
            not has_table
            or after_gap
            or any(field.heading.fullmatch(value) for value in values for field in self._fields)
        )


def _detector(entity_type: str, value: str, detector: str | None) -> str | None:
    """Keeps parts that say nothing on their own from being looked for elsewhere.

    The postcode and town of one row stand in many others, and the house number "12" in any
    amount. A street with its number, on the other hand, is the address wherever it stands.
    """

    has_letter, has_digit = _LETTER.search(value), _DIGIT.search(value)
    alone = {
        "STREET_ADDRESS": not (has_letter and has_digit),
        "CUSTOMER_NUMBER": sum(map(str.isalnum, value)) < 3,
        "LOCATION": not has_letter,
    }
    return ONLY_HERE_DETECTOR if alone.get(entity_type, False) else detector


def _name_only(value: str, start: int) -> tuple[str, int]:
    """A name without "Frau Dr." and "MBA", as the models find it in other places."""

    if (address := FORM_OF_ADDRESS.match(value)) is not None:
        value, start = value[address.end() :], start + address.end()
    return _DEGREES.sub("", value), start


def _heading_pattern(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


_NUMBER_WORD = r"(?:[ .-]*(?:nummer|nr\.?|number|no\.?))?"
_COUNTER = r"(?:[ ]?\(?\d\)?)?"
_AND = r"(?:[ ]?(?:[/,&+-]|und|u\.|and)[ ]?|[ ])"
_STREET = (
    r"(?:(?:liefer|rechnungs|wohn|post|firmen|privat|geschäfts|kunden|haus)?"
    r"(?:stra(?:ß|ss)en?(?:name)?|str\.?|adresse|anschrift)"
    r"|(?:(?:home|postal|mailing|billing|shipping|street)[ ])?address(?:[ ]line)?"
    r"|street(?:[ ]name)?)"
)
_HOUSE_NUMBER = r"(?:haus[ -]?(?:nummer|nr\.?)|house[ ]number)"
_POSTCODE = r"(?:plz|postleitzahl|post(?:al[ ])?code|zip(?:[ -]?code)?)"
_TOWN = r"(?:ort|wohnort|ortschaft|stadt|city|town)"
_PERSON = (
    r"(?:vorname|nachname|familienname|zuname|geburtsname|rufname"
    r"|ansprech(?:partner(?:in)?|person)|kontaktperson|sachbearbeiter(?:in)?"
    r"|(?:first|last|middle|family|given|full)[ ]?name|surname|contact[ ]person)"
)
_PHONE = (
    r"(?:(?:privat|geschäftlich|dienstlich|work|home|business)[ ])?"
    r"(?:tel\.?|telefon|telephone|mobil(?:telefon|funk)?|handy|(?:tele)?fax|festnetz|ruf|durchwahl"
    r"|phone|mobile(?:[ ]phone)?|cell(?:[ ]phone)?)"
)
_PHONE_VALUE = re.compile(r"[+(]?[\d\s()/.\u2010-\u2013-]{5,40}")


def _has_letter(value: str) -> bool:
    return _LETTER.search(value) is not None


def _has_digit(value: str) -> bool:
    return _DIGIT.search(value) is not None


def _is_phone(value: str) -> bool:
    return _PHONE_VALUE.fullmatch(value) is not None and sum(map(str.isdigit, value)) >= 5


#: Headings that leave no doubt, whatever the values look like.
HEADING_FIELDS: Final = (
    HeadingField(
        entity_type="STREET_ADDRESS",
        heading=_heading_pattern(
            rf"{_STREET}{_COUNTER}(?:{_AND}(?:{_STREET}|{_HOUSE_NUMBER}|nr\.?){_COUNTER})*"
        ),
        accepts=_has_letter,
        typical=lambda value: _has_letter(value) and _has_digit(value),
        detector="StreetHeading",
    ),
    HeadingField(
        entity_type="STREET_ADDRESS",
        heading=_heading_pattern(_HOUSE_NUMBER),
        accepts=_has_digit,
        typical=_has_digit,
        detector="StreetHeading",
        beside="STREET_ADDRESS",
    ),
    HeadingField(
        entity_type="STREET_ADDRESS",
        heading=_heading_pattern(rf"(?:{_POSTCODE}|{_TOWN})(?:{_AND}(?:{_POSTCODE}|{_TOWN}))?"),
        accepts=lambda value: _has_letter(value) or _has_digit(value),
        typical=lambda value: _has_letter(value) or _has_digit(value),
        detector="StreetHeading",
        beside="STREET_ADDRESS",
    ),
    HeadingField(
        entity_type="PHONE_NUMBER",
        heading=_heading_pattern(rf"{_PHONE}{_NUMBER_WORD}{_COUNTER}"),
        accepts=_is_phone,
        typical=_is_phone,
        detector="PhoneHeading",
    ),
    HeadingField(
        entity_type="PERSON",
        heading=_heading_pattern(rf"{_PERSON}{_COUNTER}(?:{_AND}{_PERSON})?"),
        accepts=lambda value: _has_letter(value) and not _has_digit(value) and "@" not in value,
        typical=lambda value: _has_letter(value) and not _has_digit(value),
        detector="PersonHeading",
    ),
    HeadingField(
        entity_type="CUSTOMER_NUMBER",
        heading=_heading_pattern(
            r"(?:kunden|debitoren?)[ _-]?(?:nummer|nr\.?)|customer[ _-]?(?:number|no\.?|id)"
        ),
        # The rule for labels asks for three characters, because a "12" in a text can be
        # anything. Below this heading it is the number of a customer.
        accepts=lambda value: len(value) <= 32 and _has_digit(value),
        typical=_has_digit,
        detector="CustomerNumberHeading",
    ),
)


__all__ = ["HEADING_FIELDS", "HeadingField", "Tables"]
