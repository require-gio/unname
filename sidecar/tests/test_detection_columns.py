"""Values that stand below their field label in forms and tables."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from io import BytesIO

import fitz
import pytest
from docx import Document
from openpyxl import Workbook

from presidio_sidecar.analysis import PlainTextAnalyzer
from presidio_sidecar.base_profile import base_profile
from presidio_sidecar.detection import DetectionPipeline, Finding, FindingSource
from presidio_sidecar.detection.columns import column_findings
from presidio_sidecar.deterministic_recognizers import (
    AtTaxNumberRecognizer,
    BicRecognizer,
    BirthDateRecognizer,
    CaseNumberRecognizer,
    CustomerNumberRecognizer,
    RegionalPhoneRecognizer,
    StreetAddressRecognizer,
    create_deterministic_recognizers,
)
from presidio_sidecar.extraction import ExtractedDocument, extract_bytes

FIELDS = (
    CustomerNumberRecognizer().column_field(),
    BicRecognizer().column_field(),
    CaseNumberRecognizer().column_field(),
    AtTaxNumberRecognizer().column_field(),
    BirthDateRecognizer({"mai": 5}).column_field(),
    RegionalPhoneRecognizer(supported_language="de").column_field(),
    StreetAddressRecognizer().column_field(),
)


def _pdf(lines: Sequence[tuple[float, float, str]], rotation: int = 0) -> ExtractedDocument:
    """One page with each text placed at its own position (x, baseline).

    With a ``rotation``, the file stores the page sideways, but shows it just the same.
    """

    document = fitz.open()
    size = (842, 595) if rotation in (90, 270) else (595, 842)
    page = document.new_page(width=size[0], height=size[1])
    page.set_rotation(rotation)
    for x, y, value in lines:
        point = fitz.Point(x, y) * page.derotation_matrix
        page.insert_text(point, value, fontsize=9, fontname="helv", rotate=rotation)
    return extract_bytes(document.tobytes(), filename="formular.pdf", ocr="never")


def _found(document: ExtractedDocument) -> list[tuple[str, str]]:
    findings = column_findings(document.text, document.segments, FIELDS)
    return sorted(
        (finding.entity_type, document.text[finding.start : finding.end]) for finding in findings
    )


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_values_below_side_by_side_labels(rotation: int) -> None:
    document = _pdf(
        [
            (57, 200, "Kundennummer / Customer No."),
            (300, 200, "Verrechnungskonto / IBAN"),
            (57, 213, "40718265"),
            (300, 213, "AT61 1904 3002 3457 3201"),
            (57, 240, "BIC / SWIFT"),
            (300, 240, "Rechnungsnummer"),
            (57, 253, "KAHLATWWXXX"),
            (300, 253, "2026-11"),
        ],
        rotation,
    )
    # Read row by row, the next label stands between label and value.
    assert CustomerNumberRecognizer().analyze(document.text, ["CUSTOMER_NUMBER"]) == []

    assert _found(document) == [("BIC", "KAHLATWWXXX"), ("CUSTOMER_NUMBER", "40718265")]


def test_a_label_in_the_margin_has_no_value_on_the_page() -> None:
    # As seen from the label, which runs downwards, the number would stand below it.
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((4, 20), "Kundennummer", fontsize=9, rotate=270)
        page.insert_text((30, 14), "40718265", fontsize=9)
        document = extract_bytes(pdf.tobytes(), filename="formular.pdf", ocr="never")

    assert document.text.splitlines() == ["Kundennummer", "40718265"]
    assert _found(document) == []


def test_only_the_value_below_the_label_counts() -> None:
    document = _pdf(
        [
            (57, 200, "Rechnungsnummer"),
            (250, 200, "Kundennummer"),
            (57, 213, "2026-11"),
            (250, 213, "40718265"),
        ]
    )

    assert _found(document) == [("CUSTOMER_NUMBER", "40718265")]


def test_a_table_column_ends_at_the_first_row_without_a_value() -> None:
    document = _pdf(
        [
            (57, 200, "Name"),
            (250, 200, "Kundennummer"),
            (57, 213, "Anna Berger"),
            (250, 213, "40718265"),
            (57, 226, "Ben Huber"),
            (250, 226, "40718266"),
            (250, 239, "Gesamt"),
            (250, 252, "40718267"),
        ]
    )

    assert _found(document) == [
        ("CUSTOMER_NUMBER", "40718265"),
        ("CUSTOMER_NUMBER", "40718266"),
    ]


def test_a_blank_line_separates_the_label_from_unrelated_values() -> None:
    document = _pdf([(57, 200, "Kundennummer"), (57, 250, "40718265")])

    assert _found(document) == []


def test_a_value_on_the_label_line_stays_with_the_inline_rule() -> None:
    # Below the label stands the next form field; its date is no customer number.
    document = _pdf([(57, 200, "Kundennummer: 123456"), (57, 213, "Datum: 25.11.2026")])

    assert _found(document) == []


def test_csv_column_under_its_heading() -> None:
    content = (
        "Name;Kundennummer;BIC\nAnna Berger;40718265;COBADEFFXXX\nBen Huber;40718266;GENODEF1M04\n"
    )
    document = extract_bytes(content.encode(), filename="kunden.csv")

    assert _found(document) == [
        ("BIC", "COBADEFFXXX"),
        ("BIC", "GENODEF1M04"),
        ("CUSTOMER_NUMBER", "40718265"),
        ("CUSTOMER_NUMBER", "40718266"),
    ]


def test_spreadsheet_column_under_its_heading() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Kunden"
    sheet.append(["Name", "Kunden-Nr.", "Betrag"])
    sheet.append(["Anna Berger", 40718265, 120])
    sheet.append(["Ben Huber", "K-40718266", 80])
    payload = BytesIO()
    workbook.save(payload)
    document = extract_bytes(payload.getvalue(), filename="kunden.xlsx")

    assert _found(document) == [
        ("CUSTOMER_NUMBER", "40718265"),
        ("CUSTOMER_NUMBER", "K-40718266"),
    ]


def test_word_table_column_under_its_heading() -> None:
    word = Document()
    table = word.add_table(rows=2, cols=3)
    rows = (("Rechnungsnummer", "Kundennummer", "BIC"), ("2026-11", "40718265", "COBADEFFXXX"))
    for row, values in zip(table.rows, rows, strict=True):
        for cell, value in zip(row.cells, values, strict=True):
            cell.text = value
    payload = BytesIO()
    word.save(payload)
    document = extract_bytes(payload.getvalue(), filename="rechnung.docx")

    assert _found(document) == [("BIC", "COBADEFFXXX"), ("CUSTOMER_NUMBER", "40718265")]


def test_prose_in_a_cell_is_no_heading() -> None:
    content = (
        "Hinweis\n"
        "Bitte geben Sie bei jeder Zahlung Ihre Kundennummer und das Rechnungsdatum an.\n"
        "25.11.2026\n"
    )
    document = extract_bytes(content.encode(), filename="hinweis.csv")

    assert _found(document) == []


def test_case_number_below_its_label() -> None:
    document = _pdf(
        [
            (57, 200, "Aktenzeichen"),
            (250, 200, "Kundennummer"),
            (57, 213, "FL-2026-0893"),
            (250, 213, "40718265"),
        ]
    )

    assert _found(document) == [("CASE_NUMBER", "FL-2026-0893"), ("CUSTOMER_NUMBER", "40718265")]


@pytest.mark.parametrize(
    "number",
    ["3 O 123/24", "VIII ZR 12/20", "L 3 AS 5/21", "123 Js 4567/23", "4 Ob 12/24x", "1 BvR 7/21"],
)
def test_court_file_number_is_found_whole_below_a_short_label(number: str) -> None:
    # The label is narrower than the value, and a date follows in the next column.
    document = _pdf(
        [
            (57, 200, "Az."),
            (200, 200, "Datum"),
            (57, 213, number),
            (200, 213, "25.11.2026"),
        ]
    )

    assert _found(document) == [("CASE_NUMBER", number)]


def test_court_file_number_on_the_label_line_does_not_reach_the_next_row() -> None:
    document = _pdf([(57, 200, "Aktenzeichen: 3 O 123/24"), (57, 213, "Datum: 25.11.2026")])

    assert _found(document) == []


def test_case_number_column_in_a_table_file() -> None:
    content = "Gericht;Aktenzeichen\nLG Berlin;3 O 123/24\nLG Bonn;FL-2026-0893\nAG Köln;offen\n"
    document = extract_bytes(content.encode(), filename="akten.csv")

    assert _found(document) == [("CASE_NUMBER", "3 O 123/24"), ("CASE_NUMBER", "FL-2026-0893")]


class _NoMasterData:
    def recognizers(self) -> tuple[()]:
        return ()


class _NoNer:
    detector_name = "test-empty"

    def detect(self, text: str) -> tuple[Finding, ...]:
        return ()


def test_analysis_confirms_column_values_from_the_layout() -> None:
    document = _pdf(
        [
            (57, 200, "Kundennummer"),
            (250, 200, "Rechnungsnummer"),
            (57, 213, "40718265"),
            (250, 213, "2026-11"),
        ]
    )
    analyzer = PlainTextAnalyzer(
        _NoMasterData(),  # type: ignore[arg-type]
        deterministic_recognizers=create_deterministic_recognizers(),
        semantic_pipeline=DetectionPipeline(ner=_NoNer()),
    )

    without_layout = analyzer.analyze(document.text, progress=lambda _phase: None)
    with_layout = analyzer.analyze(
        document.text, progress=lambda _phase: None, layout=document.segments
    )

    def customer_numbers(findings: Sequence[Finding]) -> list[str]:
        return [
            document.text[finding.start : finding.end]
            for finding in findings
            if finding.entity_type == "CUSTOMER_NUMBER"
        ]

    assert customer_numbers(without_layout.confirmed) == []
    assert customer_numbers(with_layout.confirmed) == ["40718265"]


def _analyzed(document: ExtractedDocument) -> list[tuple[str, str]]:
    analyzer = PlainTextAnalyzer(
        _NoMasterData(),  # type: ignore[arg-type]
        deterministic_recognizers=create_deterministic_recognizers(),
        semantic_pipeline=DetectionPipeline(ner=_NoNer()),
    )
    result = analyzer.analyze(document.text, progress=lambda _phase: None, layout=document.segments)
    return sorted(
        (finding.entity_type, document.text[finding.start : finding.end])
        for finding in result.confirmed
        if finding.entity_type in {"CUSTOMER_NUMBER", "CASE_NUMBER", "BIC"}
    )


def test_last_label_of_a_row_does_not_take_the_first_value_of_the_next() -> None:
    # In reading order "Az." is followed directly by the customer number.
    document = _pdf(
        [
            (57, 200, "Kundennummer"),
            (250, 200, "Az."),
            (57, 213, "40718265"),
            (250, 213, "3 O 123/24"),
        ]
    )

    assert _analyzed(document) == [("CASE_NUMBER", "3 O 123/24"), ("CUSTOMER_NUMBER", "40718265")]


def test_last_heading_of_a_table_does_not_take_the_first_cell_of_the_next_row() -> None:
    content = "Rechnungsnummer\tKundennummer\n2026-11\t40718265\n2026-12\t40718266\n"
    workbook = Workbook()
    for line in content.splitlines():
        workbook.active.append(line.split("\t"))
    payload = BytesIO()
    workbook.save(payload)
    document = extract_bytes(payload.getvalue(), filename="kunden.xlsx")

    assert _analyzed(document) == [
        ("CUSTOMER_NUMBER", "40718265"),
        ("CUSTOMER_NUMBER", "40718266"),
    ]


def test_value_after_a_line_break_stays_without_a_column_value() -> None:
    # Label left, value right on the same row: nothing stands below the label.
    document = _pdf([(57, 200, "Kundennummer"), (250, 200, "40718265")])

    assert _analyzed(document) == [("CUSTOMER_NUMBER", "40718265")]


def test_austrian_tax_number_below_its_label() -> None:
    document = _pdf(
        [
            (57, 200, "Steuernummer"),
            (300, 200, "Zeichen"),
            (57, 213, "12 345/6789"),
            (300, 213, "WE"),
        ]
    )
    assert _found(document) == [("AT_TAX_NUMBER", "12 345/6789")]


def test_birth_dates_below_a_column_heading() -> None:
    workbook = Workbook()
    sheet = workbook.active
    for row in (
        ("Name", "Geburtsdatum", "Eintritt"),
        ("Maria Muster", datetime(1984, 5, 12), datetime(2020, 3, 1)),
        ("Max Muster", "3. Mai 1990", "01.04.2021"),
    ):
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    document = extract_bytes(output.getvalue(), filename="personal.xlsx", ocr="never")
    assert _found(document) == [
        ("BIRTH_DATE", "1984-05-12T00:00:00"),
        ("BIRTH_DATE", "3. Mai 1990"),
    ]


def test_a_form_asks_for_the_parts_of_an_address_one_by_one() -> None:
    document = _pdf(
        [
            (50, 100, "Ausgeübter Beruf"),
            (400, 100, "Geburtsdatum"),
            (50, 114, "Datenpflege"),
            (400, 114, "0 1.0.5.1997"),
            (50, 160, "Straße"),
            (50, 174, "Beispielstraße"),
            (50, 200, "Hausnummer"),
            (150, 200, "Hausnummerzusatz"),
            (50, 214, "8"),
            (50, 260, "Vorwahl national"),
            (250, 260, "Rufnummer"),
            (50, 274, "0157"),
            (250, 274, "5550 1234"),
        ]
    )
    assert _found(document) == [
        ("BIRTH_DATE", "0 1.0.5.1997"),
        ("PHONE_NUMBER", "5550 1234"),
        ("STREET_ADDRESS", "Beispielstraße"),
    ]


def test_an_empty_form_has_no_values() -> None:
    document = _pdf(
        [
            (50, 100, "Straße"),
            (400, 100, "Rufnummer"),
            (50, 114, "Hausnummer"),
            (150, 114, "Platz"),
            (400, 114, "01.02.2026"),
        ]
    )
    assert _found(document) == []


def test_a_birth_date_is_recognized_again_without_its_label() -> None:
    text = "Geburtsdatum: 12.05.1984\nRechnung vom 01.02.2026\nPatient 12.05.1984 erschienen"
    result = PlainTextAnalyzer(
        _NoMasterData(),  # type: ignore[arg-type]
        deterministic_recognizers=create_deterministic_recognizers(),
        semantic_pipeline=DetectionPipeline(ner=_NoNer()),
    ).analyze(text, progress=lambda _phase: None)
    found = [(f.entity_type, text[f.start : f.end]) for f in result.confirmed]
    assert found == [
        ("BIRTH_DATE", "12.05.1984"),
        ("DATE_TIME", "01.02.2026"),
        ("BIRTH_DATE", "12.05.1984"),
    ]


def test_default_sheet_names_are_no_findings() -> None:
    workbook = Workbook()
    for title in ("Sheet1", "Tabelle2", "Meier"):
        workbook.create_sheet(title).append(["Sheet", "Meier"])
    output = BytesIO()
    workbook.save(output)
    document = extract_bytes(output.getvalue(), filename="liste.xlsx")

    class CapitalizedNer:
        def detect(self, text: str) -> tuple[Finding, ...]:
            return tuple(
                Finding("PERSON", match.start(), match.end(), 0.9, FindingSource.NER)
                for match in re.finditer(r"Sheet\b|Meier", text)
            )

    analyzer = PlainTextAnalyzer(
        _NoMasterData(),  # type: ignore[arg-type]
        semantic_pipeline=DetectionPipeline(ner=CapitalizedNer()),
    )
    result = analyzer.analyze_for_profile(
        document.text,
        base_profile(),
        progress=lambda _phase: None,
        layout=document.segments,
    )
    names = [document.text[item.start : item.end] for item in result.confirmed]
    # The names in the cells stay, and so does a sheet that is named after a person.
    assert (names.count("Meier"), names.count("Sheet")) == (4, 3)
    assert not any(document.text[item.start : item.end] == "Sheet" for item in result.suspicious)
