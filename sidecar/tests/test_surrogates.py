"""Invented numbers and dates keep their shape and can be restored safely."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from random import Random

import pytest
from faker.providers.person.de_DE import Provider as GermanNames
from presidio_analyzer.predefined_recognizers import CreditCardRecognizer, IbanRecognizer

from presidio_sidecar.detection import DetectionResult, Finding, FindingSource
from presidio_sidecar.entry_surrogates import SharedSurrogates
from presidio_sidecar.processing import (
    FindingKind,
    ProcessingMode,
    ProcessingRequest,
    ProtectionLevel,
    ReviewAction,
    ReviewDecision,
    TextProcessor,
    finding_id,
)
from presidio_sidecar.surrogates import (
    MIN_RANDOM_CHARACTERS,
    invented_date,
    invented_number,
    surrogate_locale,
)
from presidio_sidecar.vault import TokenVault

SEEDS = range(200)
#: Dates are indirect details and stay readable at the default level.
INVENT_DATES = ProcessingRequest(
    mode=ProcessingMode.SURROGATE, protection_level=ProtectionLevel.INDIRECT
)


def _vault(state: Path, secret_byte: int) -> TokenVault:
    state.mkdir(mode=0o700)
    secret = state / "token-vault.secret"
    secret.write_bytes(bytes([secret_byte]) * 32)
    secret.chmod(0o600)
    return TokenVault(state)


def _finding(text: str, value: str, entity_type: str, start: int = 0) -> Finding:
    position = text.index(value, start)
    return Finding(
        entity_type, position, position + len(value), 0.9, FindingSource.RULE, text=value
    )


@pytest.mark.parametrize(
    ("entity_type", "value", "expected"),
    [
        ("IBAN_CODE", "DE89 3704 0044 0532 0130 00", r"DE00 \d{4} \d{4} \d{4} \d{4} \d{2}"),
        ("IBAN_CODE", "GB29NWBK60161331926819", r"GB00[A-Z]{4}\d{14}"),
        ("BIC", "BYLADEM1001", r"[A-Z]{4}DE[A-Z]\d{4}"),
        ("BIC", "HLBKDEBBXXX", r"[A-Z]{4}DE[A-Z]{2}XXX"),
        ("DE_VAT_ID", "DE136695976", r"DE\d{9}"),
        ("AT_UID", "ATU13585627", r"ATU\d{8}"),
        ("AT_TAX_NUMBER", "12 345/6789", r"\d{2} \d{3}/\d{4}"),
        ("DE_TAX_NUMBER", "165/213/12345", r"\d{3}/\d{3}/\d{5}"),
        ("DE_HANDELSREGISTER", "HRB 123456", r"HRB \d{6}"),
        ("AT_FIRMENBUCH", "FN 123456a", r"FN \d{6}[a-z]"),
        ("CUSTOMER_NUMBER", "000048217396", r"\d{12}"),
        ("CUSTOMER_NUMBER", "nb-40718", r"[a-z]{2}-\d{5}"),
        ("CASE_NUMBER", "FL-2026-0893", r"[A-Z]{2}-\d{4}-\d{4}"),
        ("OTHER", "PRJ-1234", r"[A-Z]{3}-\d{4}"),
    ],
)
def test_numbers_keep_their_shape(entity_type: str, value: str, expected: str) -> None:
    for seed in SEEDS:
        invented = invented_number(entity_type, value, Random(seed))
        assert invented is not None and re.fullmatch(expected, invented), invented
        assert invented != value


@pytest.mark.parametrize("value", ["4711", "123", "A12", "12/24", "B-AB 12"])
def test_short_numbers_become_distinctive(value: str) -> None:
    """Restoring would otherwise turn an equal amount in the reply into the original."""

    for seed in SEEDS:
        invented = invented_number("CUSTOMER_NUMBER", value, Random(seed))
        assert invented is not None
        assert sum(character.isalnum() for character in invented) >= MIN_RANDOM_CHARACTERS


def test_invented_payment_details_are_never_valid() -> None:
    iban, card = IbanRecognizer(), CreditCardRecognizer()
    assert iban.validate_result("DE89 3704 0044 0532 0130 00")
    assert card.validate_result("4111 1111 1111 1111")
    for seed in SEEDS:
        random = Random(seed)
        assert not iban.validate_result(
            invented_number("IBAN_CODE", "DE89 3704 0044 0532 0130 00", random)
        )
        assert not card.validate_result(
            invented_number("CREDIT_CARD", "4111 1111 1111 1111", random)
        )


@pytest.mark.parametrize(
    "entity_type", ["IBAN_CODE", "BIC", "DE_VAT_ID", "AT_UID", "DE_HANDELSREGISTER"]
)
def test_marked_name_does_not_survive_in_a_number_type(entity_type: str) -> None:
    """The kept country or register prefix applies to real numbers only."""

    for value in ("DE Musterfrau 12", "HRB Musterfrau 12", "ATU Musterfrau 12"):
        invented = invented_number(entity_type, value, Random(1))
        assert invented is not None
        assert "muster" not in invented.casefold()
        assert not invented.startswith(value.split()[0])


def test_credentials_do_not_reveal_their_structure() -> None:
    short = invented_number("PASSWORD", "geheim!", Random(1))
    long = invented_number("PASSWORD", "Sommer-2026-in-Wien!", Random(2))
    assert short is not None and long is not None
    assert len(short) == len(long) == 20
    assert short.isalnum() and long.isalnum()


def test_ip_addresses_come_from_reserved_test_ranges() -> None:
    for seed in SEEDS:
        four = invented_number("IP_ADDRESS", "84.12.3.4", Random(seed))
        six = invented_number("IP_ADDRESS", "2a02:8388::1", Random(seed))
        assert ipaddress.ip_address(four) in ipaddress.ip_network("198.18.0.0/15")
        assert ipaddress.ip_address(six) in ipaddress.ip_network("2001:db8::/32")


def test_words_are_left_to_the_name_generator() -> None:
    for entity_type, value in (("OTHER", "Falke"), ("JOB_TITLE", "Arzt")):
        assert invented_number(entity_type, value, Random(1)) is None


def test_invented_numbers_are_stable_and_restorable(tmp_path: Path) -> None:
    vault = TokenVault(tmp_path / "state")
    try:
        for entity_type, value, expected in (
            ("IBAN_CODE", "DE89 3704 0044 0532 0130 00", r"DE00( \d{4}){4} \d{2}"),
            ("CUSTOMER_NUMBER", "4711", r"\d{6}"),
            ("IP_ADDRESS", "84.12.3.4", r"198\.1[89]\.\d+\.\d+"),
            ("URL", "https://musterfrau.example/ich", r"https://example\.com/\w{8}"),
            ("PASSWORD", "geheim!", r"\w{20}"),
        ):
            pending = vault.prepare_surrogate(entity_type, value)
            assert pending.surrogate is not None
            assert re.fullmatch(expected, pending.surrogate), pending.surrogate
            assert vault.surrogate_for(entity_type, value)[1] == pending.surrogate
            assert vault.prepare_surrogate(entity_type, value).surrogate == pending.surrogate
            vault.commit([pending])
            reply = f"Verwendet wurde {pending.surrogate}."
            assert vault.deanonymize_surrogates(reply).text == f"Verwendet wurde {value}."
    finally:
        vault.close()


def test_one_value_gets_one_surrogate_per_run(tmp_path: Path) -> None:
    """A second surrogate for the same value would not be stored or restorable."""

    german = "Sabine Hofer, Kundennummer nb-40718.\n"
    text = german + "Sabine Hofer, customer number NB-40718.\n"
    cut = len(german)
    detection = DetectionResult(
        confirmed=(
            _finding(text, "Sabine Hofer", "PERSON"),
            _finding(text, "nb-40718", "CUSTOMER_NUMBER"),
            _finding(text, "Sabine Hofer", "PERSON", cut),
            _finding(text, "NB-40718", "CUSTOMER_NUMBER", cut),
        )
    )
    request = ProcessingRequest(mode=ProcessingMode.SURROGATE)
    vault = TokenVault(tmp_path / "state")
    try:
        result = TextProcessor(vault).apply(text, detection, request, commit=False)
        vault.commit(result.pending_mappings)
        restored = vault.deanonymize_surrogates(result.text)
        assert restored.resolved == 4
        assert restored.text.casefold() == text.casefold()
    finally:
        vault.close()


@pytest.mark.parametrize("secret", [1, 2, 3])
def test_invented_name_shows_no_name_of_the_document(tmp_path: Path, secret: int) -> None:
    # Real surnames are also among the invented ones: "Peter Schneider" for "Eva Schneider".
    surnames = sorted({name for name in GermanNames.last_names if len(name) >= 7})[::5]
    names = [name if index % 2 else f"Eva {name}" for index, name in enumerate(surnames)]
    text = "\n".join(names)
    detection = DetectionResult(confirmed=tuple(_finding(text, name, "PERSON") for name in names))
    vault = _vault(tmp_path / "state", secret)
    try:
        request = ProcessingRequest(mode=ProcessingMode.SURROGATE)
        result = TextProcessor(vault).apply(text, detection, request, commit=False)
    finally:
        vault.close()
    invented = {word for item in result.pending_mappings for word in str(item.surrogate).split()}
    assert len(result.pending_mappings) == len(names)
    assert not invented & {"Eva", *surnames}


def test_invented_name_never_repeats_the_name_it_stands_for(tmp_path: Path) -> None:
    vault = _vault(tmp_path / "state", 1)
    try:
        for surname in sorted(set(GermanNames.last_names)):
            # In a long table, almost every candidate shows some name of the document.
            pending = vault.prepare_surrogate("PERSON", f"Eva {surname}", clashes=lambda _: True)
            assert not {"Eva", surname} & set(str(pending.surrogate).split())
            _, surrogate = vault.surrogate_for("PERSON", f"{surname}-Nordlicht")
            assert surname not in surrogate.split()
    finally:
        vault.close()


def test_stored_name_that_contains_the_original_becomes_a_code(tmp_path: Path) -> None:
    vault = _vault(tmp_path / "state", 1)
    try:
        pending = vault.prepare_token("PERSON", "Schneider")
        vault.commit([replace(pending, surrogate="Erika Schneider")])
        text = "Herr Schneider zahlt."
        detection = DetectionResult(confirmed=(_finding(text, "Schneider", "PERSON"),))
        request = ProcessingRequest(mode=ProcessingMode.SURROGATE)
        result = TextProcessor(vault).apply(text, detection, request, commit=False)
        assert result.text == f"Herr {pending.token} zahlt."
    finally:
        vault.close()


def test_agreed_name_applies_until_another_value_has_it(tmp_path: Path) -> None:
    vault = _vault(tmp_path / "state", 1)
    try:
        max_mustermann = vault.prepare_token("PERSON", "Max Mustermann")

        def choice() -> str | None:
            return vault.prepare_surrogate(
                "PERSON", "Max Mustermann", agreed={max_mustermann.token: "Eva Huber"}
            ).surrogate

        assert choice() == "Eva Huber"
        hans_meier = vault.prepare_token("PERSON", "Hans Meier")
        vault.commit([replace(hans_meier, surrogate="Eva Huber")])
        assert choice() != "Eva Huber"
        vault.commit([replace(max_mustermann, surrogate="Ina Vogel")])
        assert choice() == "Ina Vogel"
    finally:
        vault.close()


def test_invented_names_do_not_depend_on_the_order(tmp_path: Path) -> None:
    names = ["Eva Huber", "Max Reich", "Ines Maier"]
    invented = []
    for index, order in enumerate((names, names[::-1])):
        vault = _vault(tmp_path / str(index), 1)
        try:
            invented.append({n: vault.prepare_surrogate("PERSON", n).surrogate for n in order})
        finally:
            vault.close()
    assert invented[0] == invented[1]


def test_invented_number_does_not_contain_a_short_original(tmp_path: Path) -> None:
    """The export check searches for originals as substrings and would block saving."""

    text = "Kundennummer 47, IBAN DE89 3704 0044 0532 0130 00"
    detection = DetectionResult(
        confirmed=(
            _finding(text, "47", "CUSTOMER_NUMBER"),
            _finding(text, "DE89 3704 0044 0532 0130 00", "IBAN_CODE"),
        )
    )
    for secret_byte in range(40):
        vault = _vault(tmp_path / f"state-{secret_byte}", secret_byte)
        try:
            result = TextProcessor(vault).apply(
                text, detection, ProcessingRequest(mode=ProcessingMode.SURROGATE), commit=False
            )
            assert "47" not in "".join(result.text.split())
        finally:
            vault.close()


# -- Dates ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "layout"),
    [
        ("03.04.2026", "%d.%m.%Y"),
        ("25/12/2026", "%d/%m/%Y"),
        ("12/25/26", "%m/%d/%y"),
        ("2026-03-27", "%Y-%m-%d"),
        ("2026-03-27T20:15:30+02:00", "%Y-%m-%dT%H:%M:%S%z"),
        ("04/2027", "%m/%Y"),
        ("December 4, 2026", "%B %d, %Y"),
        ("Dec. 4, 2026", "%b. %d, %Y"),
        ("4 December 2026", "%d %B %Y"),
        ("12-MAY-26", "%d-%b-%y"),
        ("MAY-2026", "%b-%Y"),
    ],
)
def test_dates_keep_their_format_and_exist(value: str, layout: str) -> None:
    original = datetime.strptime(value, layout)
    for seed in SEEDS:
        invented = invented_date(value, Random(seed), language="en")
        # Real dates of a document lie close together; an invented one stays clear of them.
        assert 3 <= abs(datetime.strptime(invented, layout).year - original.year) <= 10
        assert invented.isupper() == value.isupper()
        if value[0] == "0" or value[:2].isdigit():
            assert len(invented.split("-")[0]) <= len(value.split("-")[0])


def test_ambiguous_dates_stay_valid_in_both_readings() -> None:
    for seed in SEEDS:
        invented = invented_date("11/05/26", Random(seed))
        assert datetime.strptime(invented, "%d/%m/%y") and datetime.strptime(invented, "%m/%d/%y")


@pytest.mark.parametrize(
    ("value", "language", "expected"),
    [
        ("3. April 2026", "de", r"\d{1,2}\. [A-Z][a-zä]+ 20\d\d"),
        (
            "3. Dez. 2024",
            "de",
            r"\d{1,2}\. (?:Jan|Feb|Mär|Apr|Jun|Jul|Aug|Sep|Okt|Nov|Dez)\. 20\d\d",
        ),
        ("3. Jänner", "en", r"\d{1,2}\. (?:Januar|Februar|März|April|Mai|Ju[nl]i|[A-Z]\w+)"),
        ("3rd of March 2024", "en", r"(?:\d?1st|\d?2nd|\d?3rd|\d{1,2}th) of [A-Z][a-z]+ 20\d\d"),
    ],
)
def test_dates_with_month_names(value: str, language: str, expected: str) -> None:
    for seed in SEEDS:
        invented = invented_date(value, Random(seed), language=language)
        assert re.fullmatch(expected, invented), invented
        assert not re.search(r"\b1[123](?:st|nd|rd)", invented)


def test_unknown_date_text_does_not_survive() -> None:
    assert re.fullmatch(r"\d+\. \w+ 20\d\d", invented_date("Ostern in Wien 2026", Random(1)))
    assert re.fullmatch(
        r"\d+ [A-Z][a-z]+ 20\d\d", invented_date("Easter", Random(1), language="en")
    )


def test_vault_invents_dates_for_dates(tmp_path: Path) -> None:
    vault = _vault(tmp_path / "state", 1)
    try:
        pending = vault.prepare_surrogate("DATE_TIME", "3 April 2026", language="en")
        assert pending.surrogate is not None
        assert datetime.strptime(pending.surrogate, "%d %B %Y")
        _, direct = vault.surrogate_for("DATE_TIME", "03.04.2026")
        assert datetime.strptime(direct, "%d.%m.%Y")
    finally:
        vault.close()


def test_years_widen_when_all_nearby_dates_are_taken(tmp_path: Path) -> None:
    taken = {
        f"{month:02d}/{year}": "<<DATE_TIME_00000000>>"
        for year in range(2016, 2037)
        for month in range(1, 13)
    }
    vault = _vault(tmp_path / "state", 1)
    try:
        pending = vault.prepare_surrogate("DATE_TIME", "04/2026", reserved=dict(taken))
        assert pending.surrogate is not None and pending.surrogate not in taken
        assert datetime.strptime(pending.surrogate, "%m/%Y")
    finally:
        vault.close()


def test_many_dates_never_exhaust_the_vault(tmp_path: Path) -> None:
    """Month and year alone leave few combinations; saving must still work."""

    text = " ".join(f"{month:02d}/{year}" for year in range(1990, 2030) for month in range(1, 13))
    values = text.split(" ")
    detection = DetectionResult(
        confirmed=tuple(_finding(text, value, "DATE_TIME") for value in values)
    )
    vault = _vault(tmp_path / "state", 1)
    try:
        result = TextProcessor(vault).apply(text, detection, INVENT_DATES, commit=False)
        surrogates = [item.surrogate for item in result.pending_mappings]
        assert len(set(surrogates)) == len(values)
    finally:
        vault.close()


def test_invented_date_is_no_other_date_of_the_document(tmp_path: Path) -> None:
    """Also not one the user keeps readable: restoring would change it."""

    kept = [f"{day:02d}.{month:02d}.{year}" for year in (2020, 2021, 2022, 2030, 2031, 2032)
            for month in range(1, 13) for day in range(1, 29)]  # fmt: skip
    text = "04.05.2026 " + " ".join(kept)
    masked = _finding(text, "04.05.2026", "DATE_TIME")
    others = tuple(_finding(text, value, "DATE_TIME") for value in kept)
    detection = DetectionResult(confirmed=(masked, *others))
    decisions = tuple(
        ReviewDecision(finding_id(item, kind=FindingKind.CONFIRMED), ReviewAction.REJECT)
        for item in others
    )
    for secret_byte in range(5):
        vault = _vault(tmp_path / f"state-{secret_byte}", secret_byte)
        try:
            result = TextProcessor(vault).apply(
                text,
                detection,
                replace(INVENT_DATES, decisions=decisions),
                commit=False,
            )
            (pending,) = result.pending_mappings
            assert pending.surrogate not in kept
        finally:
            vault.close()


def test_stored_date_that_is_real_in_a_later_document_becomes_a_code(tmp_path: Path) -> None:
    vault = _vault(tmp_path / "state", 1)
    try:
        stored = vault.prepare_surrogate("DATE_TIME", "04.05.2026")
        vault.commit([stored])
        text = f"Am 04.05.2026 und am {stored.surrogate}."
        detection = DetectionResult(
            confirmed=(
                _finding(text, "04.05.2026", "DATE_TIME"),
                _finding(text, str(stored.surrogate), "DATE_TIME"),
            )
        )
        result = TextProcessor(vault).apply(text, detection, INVENT_DATES, commit=False)
        assert stored.token in result.text
        assert "04.05.2026" not in result.text and str(stored.surrogate) not in result.text
    finally:
        vault.close()


def test_date_of_another_file_that_is_real_in_this_one_becomes_a_code(tmp_path: Path) -> None:
    text = "Am 04.05.2026 und am 11.06.2031."
    detection = DetectionResult(
        confirmed=(
            _finding(text, "04.05.2026", "DATE_TIME"),
            _finding(text, "11.06.2031", "DATE_TIME"),
        )
    )
    vault = _vault(tmp_path / "state", 1)
    try:
        token = vault.prepare_token("DATE_TIME", "04.05.2026").token
        result = TextProcessor(vault).apply(
            text,
            detection,
            INVENT_DATES,
            commit=False,
            shared=SharedSurrogates(fixed={token: "11.06.2031"}),
        )
        assert result.text.startswith(f"Am {token} und am ")
        assert "11.06.2031" not in result.text
        # The other file still shows the date, so it has to be stored for restoring that one.
        stored = {item.token: item.surrogate for item in result.pending_mappings}
        assert stored[token] == "11.06.2031"
    finally:
        vault.close()


@pytest.mark.parametrize(
    ("entity_type", "value", "locale"),
    [
        ("ADDRESS", "Mozartgasse 7/3, 1040 Wien", "de_AT"),
        ("ADDRESS", "Hauptstraße 5, 80331 München", "de_DE"),
        ("ADDRESS", "Hauptstraße 5", "de_DE"),
        ("ADDRESS", "12 Main Street, Boston, MA 02116", "en_US"),
        ("ADDRESS", "10 High Street, Oxford OX1 4DB", "en_GB"),
        ("LOCATION", "Wien", "de_AT"),
        ("LOCATION", "Berlin", "de_DE"),
        ("LOCATION", "Oxford", "en_GB"),
        ("DE_PLZ", "4020", "de_AT"),
        ("PHONE_NUMBER", "+43 664 1234567", "de_AT"),
        ("PHONE_NUMBER", "+49 30 901820", "de_DE"),
        ("PHONE_NUMBER", "+44 20 7946 0958", "en_GB"),
        ("PERSON", "Sabine Hofer", "en_GB"),
    ],
)
def test_invented_value_comes_from_the_country_of_the_original(
    entity_type: str, value: str, locale: str
) -> None:
    assert surrogate_locale(entity_type, value, "en") == locale
