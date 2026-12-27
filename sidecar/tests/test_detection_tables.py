"""Tables of workbooks and CSV files, read by cell and by column heading."""

from __future__ import annotations

import re
from collections.abc import Sequence
from io import BytesIO

import pytest
from faker import Faker
from openpyxl import Workbook

from presidio_sidecar.analysis import PlainTextAnalyzer
from presidio_sidecar.base_profile import base_profile
from presidio_sidecar.detection import DetectionPipeline, DetectionResult, Finding, FindingSource
from presidio_sidecar.detection.models import ONLY_HERE_DETECTOR
from presidio_sidecar.deterministic_recognizers import create_deterministic_recognizers
from presidio_sidecar.extraction import ExtractedDocument, extract_bytes
from presidio_sidecar.surrogates import invented_address
from presidio_sidecar.value_matching import Repetition, repetition_rule

type Row = Sequence[object]


class _NoMasterData:
    def recognizers(self) -> tuple[()]:
        return ()


class _Model:
    """Finds the given values wherever they stand, like a model that ignores the cells."""

    detector_name = "test-model"

    def __init__(self, *found: tuple[str, str]) -> None:
        self._found = found

    def detect(self, text: str) -> tuple[Finding, ...]:
        return tuple(
            Finding(entity_type, start, start + len(value), 0.99, FindingSource.NER, value)
            for entity_type, value in self._found
            if (start := text.find(value)) >= 0
        )


def _workbook(*rows: Row) -> ExtractedDocument:
    workbook = Workbook()
    for row in rows:
        workbook.active.append(row)
    payload = BytesIO()
    workbook.save(payload)
    return extract_bytes(payload.getvalue(), filename="kunden.xlsx")


def _csv(*rows: Row) -> ExtractedDocument:
    lines = (";".join("" if value is None else str(value) for value in row) for row in rows)
    return extract_bytes(("\n".join(lines) + "\n").encode(), filename="kunden.csv")


def _analyze(document: ExtractedDocument, *found: tuple[str, str]) -> DetectionResult:
    analyzer = PlainTextAnalyzer(
        _NoMasterData(),  # type: ignore[arg-type]
        deterministic_recognizers=create_deterministic_recognizers(),
        semantic_pipeline=DetectionPipeline(ner=_Model(*found)),
    )
    return analyzer.analyze(document.text, progress=lambda _phase: None, layout=document.segments)


def _profiled(document: ExtractedDocument, *found: tuple[str, str]) -> DetectionResult:
    analyzer = PlainTextAnalyzer(
        _NoMasterData(),  # type: ignore[arg-type]
        deterministic_recognizers=create_deterministic_recognizers(),
        semantic_pipeline=DetectionPipeline(ner=_Model(*found)),
    )
    return analyzer.analyze_for_profile(
        document.text, base_profile(), progress=lambda _phase: None, layout=document.segments
    )


def _values(document: ExtractedDocument, *found: tuple[str, str]) -> list[tuple[str, str]]:
    return [
        (finding.entity_type, document.text[finding.start : finding.end])
        for finding in _analyze(document, *found).confirmed
    ]


@pytest.mark.parametrize("read", [_workbook, _csv])
def test_street_postcode_and_town_are_masked_in_their_own_cells(read) -> None:  # type: ignore[no-untyped-def]
    document = read(
        ("Firma", "Typ", "Straße und Hausnummer", "PLZ", "Stadt"),
        ("Muster GmbH", "Lieferant", "Dorfstraße 5", "30159", "Hannover"),
        # Nothing in the form of this street tells that it is one.
        ("Beispiel AG", "Kunde", "Neue Welt 3", "29221", "Celle"),
    )

    assert _values(document) == [
        ("STREET_ADDRESS", value)
        for value in ("Dorfstraße 5", "30159", "Hannover", "Neue Welt 3", "29221", "Celle")
    ]


def test_an_address_without_headings_ends_at_its_cells() -> None:
    document = _workbook(("Unternehmer", "Dorfstraße 5", "30159", "Hannover", "Aktiv"))

    assert _values(document) == [
        ("STREET_ADDRESS", "Dorfstraße 5"),
        ("STREET_ADDRESS", "30159"),
        ("STREET_ADDRESS", "Hannover"),
    ]


def test_postcode_and_town_without_a_street_stay_places() -> None:
    document = _workbook(("Filiale", "PLZ", "Ort"), ("Nord", "30159", "Hannover"))

    assert _values(document) == []


def test_parts_of_an_address_are_not_looked_for_elsewhere() -> None:
    document = _workbook(
        ("Straße", "Hausnummer", "PLZ", "Ort", "Notiz"),
        ("Dorfstraße", 12, 30159, "Hannover", "12 Kartons aus Hannover, Beleg 30159"),
    )
    result = _analyze(document)

    assert {finding.detector for finding in result.confirmed} == {ONLY_HERE_DETECTOR}
    assert not result.suspicious
    assert repetition_rule("Hannover", "STREET_ADDRESS", only_here=True) is Repetition.NOWHERE


def test_a_street_with_its_number_is_asked_about_elsewhere() -> None:
    document = _workbook(("Name", "Straße", "Notiz"), ("Nord", "Siedlung 3", "Tor an Siedlung 3"))

    assert [
        document.text[finding.start : finding.end] for finding in _analyze(document).suspicious
    ] == ["Siedlung 3"]


def test_headings_confirm_phone_and_tax_numbers() -> None:
    document = _workbook(
        ("Firma", "USt-IdNr.", "E-Mail Adresse", "Telefonnummer", "Mobil"),
        ("Muster", "151/815/08156", "info@example.de", "511-123456", 1701234567),
    )

    findings = {
        document.text[finding.start : finding.end]: finding
        for finding in _analyze(document).confirmed
    }
    # The end of the mail address and the phone number look like the VAT ID "DE 511 123456".
    assert {value: finding.entity_type for value, finding in findings.items()} == {
        "151/815/08156": "DE_TAX_NUMBER",
        "info@example.de": "EMAIL_ADDRESS",
        "511-123456": "PHONE_NUMBER",
        "1701234567": "PHONE_NUMBER",
    }
    assert all(finding.score >= 0.9 for finding in findings.values())


def test_short_customer_numbers_count_below_their_heading_only() -> None:
    document = _workbook(("Name", "Kundennummer", "Menge"), ("Nord", 7, 7), ("Süd", 12, 12))
    result = _analyze(document)

    assert [finding.text for finding in result.confirmed] == ["7", "12"]
    assert not result.suspicious


def test_names_below_a_heading_do_not_need_the_model() -> None:
    document = _workbook(
        ("Nr.", "Vorname", "Nachname", "Ansprechpartner"),
        (1, "Anna", "Berger", "Ben Huber"),
        (2, "Clara", "Novak", None),
    )

    assert _values(document) == [
        ("PERSON", value) for value in ("Anna", "Berger", "Ben Huber", "Clara", "Novak")
    ]


def test_what_the_model_finds_ends_at_the_cell() -> None:
    document = _workbook(
        ("Petra", "Novak", "Linz"),
    )

    assert _values(document, ("PERSON", "Petra\tNovak")) == [
        ("PERSON", "Petra"),
        ("PERSON", "Novak"),
    ]


def test_labels_of_a_form_are_no_values() -> None:
    document = _workbook(
        ("Straße", "Dorfstraße 5", "Ort", "Celle"),
        ("Telefon", "05141 123456", "Status", "aktiv"),
        ("Bemerkung", "keine", "Betreuung", "Innendienst"),
    )

    assert _values(document) == [
        ("STREET_ADDRESS", "Dorfstraße 5"),
        ("PHONE_NUMBER", "05141 123456"),
    ]


def test_a_second_table_on_the_sheet_has_its_own_headings() -> None:
    document = _workbook(
        ("Name", "Straße"),
        ("Nord", "Neue Welt 3"),
        (),
        ("Artikel", "Farbe"),
        ("Stuhl", "Eiche 2"),
        ("Tisch", "Buche 4"),
    )

    assert _values(document) == [("STREET_ADDRESS", "Neue Welt 3")]


@pytest.mark.parametrize("heading", ["E-Mail-Adresse", "IP-Adresse", "Strecke", "Ortszeit"])
def test_similar_headings_are_not_taken_for_an_address(heading: str) -> None:
    document = _workbook(("Name", heading), ("Nord", "Wert 1"), ("Süd", "Wert 2"))

    assert _values(document) == []


@pytest.mark.parametrize(
    ("value", "locale", "pattern"),
    [
        ("30159", "de_DE", r"D-\d{5}"),
        ("1040", "de_AT", r"A-\d{4}"),
        ("12a", "de_DE", r"\d+[a-z]"),
        ("Hannover", "de_DE", r"\D+"),
        ("Dorfstraße 5", "de_DE", r"[^,]+ \S*\d\S*"),
        ("Dorfstraße 5, 30159 Hannover", "de_DE", r".+, \d{5} .+"),
    ],
)
def test_invented_part_of_an_address_fits_its_cell(value: str, locale: str, pattern: str) -> None:
    fake = Faker(locale)
    for seed in range(20):
        fake.seed_instance(seed)
        assert re.fullmatch(pattern, invented_address(value, locale, fake))


def test_a_name_beside_an_amount_is_no_street() -> None:
    document = _workbook(
        ("Betreuung", "Betrag"), ("Eva Siering", 3626.77), ("Fridolin Haering", 187)
    )

    assert _values(document) == []


def test_titles_and_degrees_stay_in_the_cell() -> None:
    document = _workbook(
        ("Nr.", "Ansprechpartner"), (1, "Frau Dr. Anna Berger"), (2, "Dipl.-Ing. Ben Huber, B.Sc.")
    )

    assert _values(document) == [("PERSON", "Anna Berger"), ("PERSON", "Ben Huber")]


def test_a_name_column_asks_about_cells_without_a_finding() -> None:
    document = _workbook(
        ("Name des Geschäftspartners", "Typ"),
        ("Muster GmbH", "Kunde"),
        ("Bauer", "Kunde"),
        ("Eva Novak", "Kunde"),
        (4711, "Kunde"),
    )
    result = _profiled(document, ("ORGANIZATION", "Muster GmbH"), ("PERSON", "Eva Novak"))

    assert [(finding.entity_type, finding.text) for finding in result.suspicious] == [
        ("PERSON", "Bauer")
    ]


def test_a_column_of_products_does_not_ask_about_names() -> None:
    document = _workbook(("Name", "Menge"), ("Stuhl", 1), ("Tisch", 2), ("Eva", 3))

    assert not _profiled(document, ("PERSON", "Eva")).suspicious
