"""Field values in the column below their label.

Forms and tables often put a label above its value ("Kundennummer" over
"40718265") and several fields side by side. Text extraction reads row by
row, so a label is followed by the next field's label instead of its value,
and rules that need the value right after the label miss it. Word boxes (PDF,
OCR) and table cells (Word, Excel, CSV) still show which value stands below
which label.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass

from ..extraction.models import BoundingBox, SegmentKind, TextSegment
from .context import LABEL_SCORE
from .models import Finding, FindingSource

#: The next row may start at most this many label heights below the previous
#: one; a blank line in between ends the column.
_ROW_REACH = 2.0
#: Words further apart than this many text heights belong to different columns.
_WORD_GAP = 0.7
#: Longer cells are prose that mentions the label, not a column heading.
_MAX_LABEL_CELL = 60
_WORD_KINDS = frozenset({SegmentKind.PDF_WORD, SegmentKind.OCR_WORD})
_CELL_KINDS = frozenset(
    {
        SegmentKind.CSV_CELL,
        SegmentKind.XLSX_CELL,
        SegmentKind.XLSX_FORMULA,
        SegmentKind.DOCX_TABLE_CELL,
    }
)
#: Between a label and a value on the same line, as the inline rules allow it.
_INLINE_GAP = re.compile(r"[ \t]*(?:[:#=][ \t]*)?")
_LINE_END = re.compile(r"[\r\n]\s*|\Z")
_TRAILING_PUNCTUATION = ",;:"

_CSV_CELL = re.compile(r"row:(?P<row>\d+)/column:(?P<column>\d+)")
_XLSX_CELL = re.compile(r"(?P<table>.*)!(?P<column>[A-Z]+)(?P<row>\d+)")
_DOCX_CELL = re.compile(r"(?P<table>.*)/r:(?P<row>\d+)/c:(?P<column>\d+)/p:\d+")


@dataclass(frozen=True, slots=True)
class ColumnField:
    """A field label and a test for the values that may stand below it.

    ``accepts`` tests a single word; ``phrase`` finds values that contain
    spaces, such as the file number "3 O 123/24".
    """

    entity_type: str
    label: re.Pattern[str]
    accepts: Callable[[str], bool]
    detector: str
    phrase: re.Pattern[str] | None = None


def column_findings(
    text: str,
    layout: Sequence[TextSegment],
    fields: Iterable[ColumnField],
) -> tuple[Finding, ...]:
    """Values below their field label, as confirmed rule findings."""

    return with_column_findings(text, (), layout, fields)


def with_column_findings(
    text: str,
    findings: Iterable[Finding],
    layout: Sequence[TextSegment],
    fields: Iterable[ColumnField],
) -> tuple[Finding, ...]:
    """Add the values below field labels to the ``findings`` of the text rules.

    In reading order, the last label of a row is followed by the first value
    of the next row, which belongs to another field. The text rules take that
    value; where the label's own column holds one, the column wins.
    """

    findings = tuple(findings)
    fields = tuple(fields)
    if not fields or not layout:
        return findings
    words = [
        segment for segment in layout if segment.kind in _WORD_KINDS and segment.bbox is not None
    ]
    cells = [segment for segment in layout if segment.kind in _CELL_KINDS]
    columns = (
        *_below_word_labels(text, words, fields),
        *_below_cell_labels(text, cells, fields),
    )
    # Bilingual labels ("BIC / SWIFT") reach the same value twice.
    unique = {
        (finding.entity_type, finding.start, finding.end): finding
        for _label_end, finding in columns
    }
    misread = {
        (finding.entity_type, _next_line_value(text, label_end)) for label_end, finding in columns
    } - {(entity_type, start) for entity_type, start, _end in unique}
    return (
        *(finding for finding in findings if (finding.entity_type, finding.start) not in misread),
        *unique.values(),
    )


def _next_line_value(text: str, label_end: int) -> int:
    """Where the first word after the label's line starts."""

    line_end = _LINE_END.search(text, label_end)
    assert line_end is not None  # The pattern also matches the end of the text.
    return line_end.end()


def _below_word_labels(
    text: str,
    words: Sequence[TextSegment],
    fields: Sequence[ColumnField],
) -> Iterator[tuple[int, Finding]]:
    """The end of each label with a value from its column."""

    if not words:
        return
    pages: dict[int, list[TextSegment]] = defaultdict(list)
    for word in words:
        pages[_box(word).page_index].append(word)
    starts = [word.start for word in words]
    for field in fields:
        for match in field.label.finditer(text):
            if _value_on_same_line(text, match.end(), field):
                continue  # The inline rule already finds it.
            label = _label_box(_words_in(words, starts, match.start(), match.end()))
            if label is not None:
                for finding in _column_below(text, label, pages[label.page_index], field):
                    yield match.end(), finding


def _words_in(
    words: Sequence[TextSegment],
    starts: Sequence[int],
    start: int,
    end: int,
) -> list[TextSegment]:
    """The words that overlap ``[start, end)``; ``starts`` lists their offsets in order."""

    index = max(bisect_right(starts, start) - 1, 0)
    found: list[TextSegment] = []
    while index < len(words) and words[index].start < end:
        if words[index].end > start:
            found.append(words[index])
        index += 1
    return found


def _value_on_same_line(text: str, offset: int, field: ColumnField) -> bool:
    gap = _INLINE_GAP.match(text, offset)
    start = gap.end() if gap else offset
    if field.phrase is not None and field.phrase.match(text, start):
        return True
    end = start
    while end < len(text) and not text[end].isspace():
        end += 1
    return end > start and field.accepts(text[start:end].rstrip(_TRAILING_PUNCTUATION))


def _label_box(words: Sequence[TextSegment]) -> BoundingBox | None:
    """The words of one label, provided they sit side by side on one page."""

    if not words:
        return None
    boxes = [_box(word) for word in words]
    first = boxes[0]
    if any(
        box.page_index != first.page_index or box.y0 >= first.y1 or box.y1 <= first.y0
        for box in boxes
    ):
        return None
    return BoundingBox(
        x0=min(box.x0 for box in boxes),
        y0=min(box.y0 for box in boxes),
        x1=max(box.x1 for box in boxes),
        y1=max(box.y1 for box in boxes),
        page_index=first.page_index,
        coordinate_space=first.coordinate_space,
    )


def _column_below(
    text: str,
    label: BoundingBox,
    page: Sequence[TextSegment],
    field: ColumnField,
) -> Iterator[Finding]:
    """Follow the label's column down for as long as each row holds a value.

    One value is a form field; several in a row are a table column.
    """

    reach = _ROW_REACH * label.height
    bottom = label.y1
    while True:
        below = [
            word
            for word in page
            if _center_y(_box(word)) > bottom
            and _box(word).y0 - bottom <= reach
            and min(label.x1, _box(word).x1) > max(label.x0, _box(word).x0)
        ]
        if not below:
            return
        top = min(below, key=lambda word: _box(word).y0)
        row = [word for word in below if _box(top).y0 <= _center_y(_box(word)) <= _box(top).y1]
        values = _row_values(text, row, page, field)
        if not values:
            return
        yield from values
        bottom = max(_box(word).y1 for word in row)


def _row_values(
    text: str,
    row: Sequence[TextSegment],
    page: Sequence[TextSegment],
    field: ColumnField,
) -> list[Finding]:
    values: list[Finding] = []
    for word in row:
        if any(finding.start < word.end and finding.end > word.start for finding in values):
            continue  # Part of a phrase found from an earlier word.
        phrase = _phrase_around(text, word, page, field)
        finding = phrase if phrase is not None else _value(text, word, field)
        if finding is not None:
            values.append(finding)
    return values


def _phrase_around(
    text: str,
    word: TextSegment,
    page: Sequence[TextSegment],
    field: ColumnField,
) -> Finding | None:
    """A value with spaces that includes ``word``.

    A short label ("Az.") covers only the first word of its value, so the
    words next to it count as well, up to the gap before the next column.
    """

    if field.phrase is None:
        return None
    first = last = page.index(word)
    while first > 0 and _adjacent(text, page[first - 1], page[first]):
        first -= 1
    while last + 1 < len(page) and _adjacent(text, page[last], page[last + 1]):
        last += 1
    for match in field.phrase.finditer(text, page[first].start, page[last].end):
        if match.start() < word.end and match.end() > word.start:
            return _finding(field, match.start(), match.group())
    return None


def _adjacent(text: str, left: TextSegment, right: TextSegment) -> bool:
    gap = _box(right).x0 - _box(left).x1
    return text[left.end : right.start] == " " and gap <= _WORD_GAP * _box(left).height


def _below_cell_labels(
    text: str,
    cells: Sequence[TextSegment],
    fields: Sequence[ColumnField],
) -> Iterator[tuple[int, Finding]]:
    """The end of each label with a value from its column."""

    columns: dict[tuple[str, str], list[tuple[int, TextSegment]]] = defaultdict(list)
    for cell in cells:
        position = _cell_position(cell)
        if position is not None:
            table, row, column = position
            columns[(table, column)].append((row, cell))
    for column in columns.values():
        column.sort(key=lambda item: item[0])
        for field in fields:
            labels = [(row, cell) for row, cell in column if _is_label_cell(text, cell, field)]
            if not labels:
                continue
            label_row, label = labels[0]
            for row, cell in column:
                if row > label_row:
                    finding = _cell_value(text, cell, field)
                    if finding is not None:
                        yield label.end, finding


def _cell_position(cell: TextSegment) -> tuple[str, int, str] | None:
    """Table, row and column of a cell, from its reference into the source."""

    if cell.kind is SegmentKind.CSV_CELL:
        match = _CSV_CELL.fullmatch(cell.source_ref)
        table = ""
    elif cell.kind is SegmentKind.DOCX_TABLE_CELL:
        match = _DOCX_CELL.fullmatch(cell.source_ref)
        table = match["table"] if match else ""
    else:
        match = _XLSX_CELL.fullmatch(cell.source_ref)
        table = match["table"] if match else ""
    if match is None:
        return None
    return table, int(match["row"]), match["column"]


def _is_label_cell(text: str, cell: TextSegment, field: ColumnField) -> bool:
    value = text[cell.start : cell.end].strip()
    if len(value) > _MAX_LABEL_CELL:
        return False
    match = field.label.search(value)
    return match is not None and not _value_on_same_line(value, match.end(), field)


def _cell_value(text: str, cell: TextSegment, field: ColumnField) -> Finding | None:
    if field.phrase is not None:
        match = field.phrase.search(text, cell.start, cell.end)
        if match is not None:
            return _finding(field, match.start(), match.group())
    return _value(text, cell, field)


def _value(text: str, segment: TextSegment, field: ColumnField) -> Finding | None:
    raw = text[segment.start : segment.end]
    value = raw.strip().rstrip(_TRAILING_PUNCTUATION)
    if not value or not field.accepts(value):
        return None
    return _finding(field, segment.start + raw.index(value), value)


def _finding(field: ColumnField, start: int, value: str) -> Finding:
    return Finding(
        entity_type=field.entity_type,
        start=start,
        end=start + len(value),
        score=LABEL_SCORE,
        source=FindingSource.RULE,
        text=value,
        detector=field.detector,
    )


def _box(segment: TextSegment) -> BoundingBox:
    assert segment.bbox is not None
    return segment.bbox


def _center_y(box: BoundingBox) -> float:
    return (box.y0 + box.y1) / 2


__all__ = ["ColumnField", "column_findings", "with_column_findings"]
