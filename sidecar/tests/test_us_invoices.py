"""US invoice regression cases with no statistical models or external data."""

from __future__ import annotations

import re
from pathlib import Path
from random import Random

import pytest
from presidio_analyzer.predefined_recognizers import AbaRoutingRecognizer

from presidio_sidecar.analysis import PlainTextAnalyzer
from presidio_sidecar.api_models import TextCommitRequest, TextMaskRequest
from presidio_sidecar.config import Settings
from presidio_sidecar.detection import DetectionPipeline, Finding, FindingSource
from presidio_sidecar.detection.suspicion import find_name_suspicions
from presidio_sidecar.diagnostics import DiagnosticsRecorder
from presidio_sidecar.masking import MaskingSpec
from presidio_sidecar.registry import MasterDataRegistry
from presidio_sidecar.registry_crypto import generate_registry_key
from presidio_sidecar.services import PhaseOneServices
from presidio_sidecar.surrogates import invented_number
from presidio_sidecar.us_recognizers import UsInvoiceRecognizer, uses_us_format
from presidio_sidecar.workflow import text_commit, text_mask

FIXTURE = Path(__file__).resolve().parents[2] / "testdata" / "regression" / "us-invoice.txt"


def _matches(text: str) -> set[tuple[str, str]]:
    recognizer = UsInvoiceRecognizer()
    return {
        (hit.entity_type, text[hit.start : hit.end])
        for hit in recognizer.analyze(text, recognizer.supported_entities)
    }


@pytest.mark.parametrize(
    ("label", "value", "entity"),
    [
        ("SSN: ", "234-56-7812", "US_SSN"),
        ("Social Security Number: ", "234567812", "US_SSN"),
        ("", "234-56-7812", "US_SSN"),
        ("ITIN #", "912-71-2345", "US_ITIN"),
        ("Individual Taxpayer Identification Number: ", "912712345", "US_ITIN"),
        ("Tax ID: ", "12-3456789", "US_EIN"),
        ("Federal Tax ID (EIN): ", "12-3456789", "US_EIN"),
        ("EIN (Employer Identification Number): ", "12-3456789", "US_EIN"),
        ("Employer Identification Number\n", "123456789", "US_EIN"),
        ("FEIN: ", "12-3456789", "US_EIN"),
        ("TIN: ", "234567812", "US_TIN"),
        ("Bank Account #: ", "004567891234", "US_BANK_NUMBER"),
        ("Checking Acct. No. ", "001122334455", "US_BANK_NUMBER"),
        ("ABA Routing Number: ", "021000021", "ABA_ROUTING_NUMBER"),
        ("Routing #: ", "0210-0002-1", "ABA_ROUTING_NUMBER"),
        ("US Passport No. ", "A12345678", "US_PASSPORT"),
        ("Driver's License #", "D1234567", "US_DRIVER_LICENSE"),
        ("ZIP Code: ", "02108-1234", "US_ZIP"),
        ("ZIP+4: ", "02108-1234", "US_ZIP"),
        ("Boston, MA ", "02108", "US_ZIP"),
    ],
)
def test_identifier_boundaries(label: str, value: str, entity: str) -> None:
    assert _matches(f"{label}{value} for Jordan.") == {(entity, value)}


@pytest.mark.parametrize(
    "address",
    [
        "1600 Pennsylvania Ave NW, Washington, DC 20500",
        "123 W 42nd St., Suite 200, New York, NY 10036-1234",
        "330 N River Road #42\nSan Antonio, TX 78205",
        "500 5th Ave, Suite 12\nNew York, New York 10110",
        "123 Broadway, New York, NY 10006",
        "123 Broadway, Ste 212\nNew York, NY 10006",
        "PO Box 42, Boise, ID 83701",
        "P.O. Box 42\r\nSt. Louis, MO 63101",
        "100 Main Street",
    ],
)
def test_address_keeps_unit_and_city_without_eating_the_next_field(address: str) -> None:
    text = f"Ship To: {address}\nInvoice Date: 07/24/2026"
    assert ("STREET_ADDRESS", address) in _matches(text)


@pytest.mark.parametrize(
    "text",
    [
        "Invoice # 123456789, SKU 12345678, PO 021000021",
        "Customer ID 12345",
        "Routing number: 021000022",
        "Routing number: 000000000",
        "Quantity 12345 at $1,200.00",
        "100 Hard Drive",
        "2 USB Flash Drive",
        "123 Shipping Boxes",
        "SSN 000-12-3456, 666-12-3456, 543-00-0987, 543-26-0000",
        "ITIN 912-93-1234",
        "Tax ID: 12-34567890",
        "Ref. ABC-123-45-6789-42",
        "Account: 1234567890123456789",
        "Für ein 123456789 Stück umfassendes Angebot",
        "Net 30 days. Sales Tax 7.25%",
    ],
)
def test_ambiguous_numbers_and_invalid_ids_are_not_us_identifiers(text: str) -> None:
    assert not _matches(text)


def test_invoice_headings_preserve_real_names() -> None:
    text = (
        "Bill To Bill Rivera\nShip To: Taylor Price\nRemit To: Pine Ridge LLP\n"
        "Driver’s License # D1234567\nUnit Price\n2 USB Flash Drive"
    )
    found = find_name_suspicions(text, language="en")
    assert [(f.entity_type, f.text) for f in found] == [
        ("PERSON", "Bill Rivera"),
        ("PERSON", "Taylor Price"),
        ("ORGANIZATION", "Pine Ridge LLP"),
    ]


class _CityNer:
    def detect(self, text: str) -> tuple[Finding, ...]:
        # A city prediction must not leave the street and postal code visible.
        start = text.index("Portland")
        return (Finding("LOCATION", start, start + len("Portland"), 0.999, FindingSource.NER),)


def test_us_invoice_detection_masking_and_restore(tmp_path: Path) -> None:
    registry = MasterDataRegistry(tmp_path / "registry.enc", generate_registry_key())
    services = PhaseOneServices(
        Settings(state_directory=tmp_path / "state"),
        DiagnosticsRecorder(),
        registry=registry,
        analyzer=PlainTextAnalyzer(registry, semantic_pipeline=DetectionPipeline(ner=_CityNer())),
    )
    services.settings_store().update({"second_opinion": {"enabled": False}})
    text = FIXTURE.read_text(encoding="utf-8")
    try:
        for style in ("codes", "surrogates"):
            spec = MaskingSpec(
                method="reversible", style=style, categories=MaskingSpec.default().categories
            )
            result = text_commit(services, TextCommitRequest(text=text, masking=spec))
            output = result["result"]["text"]
            restore = (
                services.vault().deanonymize_tokens
                if style == "codes"
                else services.vault().deanonymize_surrogates
            )
            assert restore(output).text == text
        spec = MaskingSpec(
            method="irreversible", style="placeholder", categories=MaskingSpec.default().categories
        )
        result = text_mask(services, TextMaskRequest(text=text, masking=spec))
        output = result["result"]["text"]
        assert "Customer #: [Customer number]" in output
        assert "Bill To:\n[Name]\n[Address]\nPhone: [Phone]\nEmail: [Email]" in output
        assert "Ship To:\n[Address]\n" in output
        assert "Federal Tax ID: [EIN]" in output
        assert "ACH Routing Number: [Routing number]" in output
        assert "Bank Account #: [Account number]" in output
        for line in (
            "Invoice #: INV-2026-0815",
            "Purchase Order #: 2125550123",
            "SKU: 123456789",
            "Total Due: $1,296.00",
            "Payment Terms: Net 30",
        ):
            assert line in output
        detection = services.cached_text_detection(text)
        assert detection is not None
        assert [(hit.entity_type, hit.text) for hit in detection.suspicious] == [
            ("ORGANIZATION", "Northwind Outfitters LLC"),
            ("PERSON", "Jordan Rivera"),
        ]
        dates = [hit for hit in detection.confirmed if hit.entity_type == "DATE_TIME"]
        assert [hit.text for hit in dates] == ["07/24/2026", "August 23, 2026"]
        assert all(hit.score >= 0.92 for hit in dates)
    finally:
        services.close()


def test_invented_routing_numbers_fail_the_checksum() -> None:
    validator = AbaRoutingRecognizer()
    for seed in range(100):
        value = invented_number("ABA_ROUTING_NUMBER", "0210-0002-1", Random(seed))
        assert value and not validator.validate_result(value)


def test_us_surrogates_keep_the_format_and_avoid_plausible_tax_ids() -> None:
    random = Random(42)
    assert uses_us_format("STREET_ADDRESS", "100 Main Street\nBoston, MA 02108")
    assert not uses_us_format("STREET_ADDRESS", "Hauptstraße 12")
    assert uses_us_format("PHONE_NUMBER", "(503) 555-0142")
    assert not uses_us_format("PHONE_NUMBER", "+49 30 123456")
    assert not uses_us_format("PHONE_NUMBER", "manually marked")
    assert re.fullmatch(r"\d{5}-\d{4}", invented_number("US_ZIP", "02108", random) or "")
    for entity in ("US_SSN", "US_ITIN", "US_TIN"):
        assert re.fullmatch(
            r"000-\d{2}-\d{4}", invented_number(entity, "234-56-7812", random) or ""
        )
    assert re.fullmatch(r"00-\d{7}", invented_number("US_EIN", "12-3456789", random) or "")
