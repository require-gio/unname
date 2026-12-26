"""What the repetition search leaves readable on purpose must not stop the PDF export.

Detection finds only the listed places; everything else is up to the search for
repetitions, the review and the residual-text check.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import fitz
import pytest

from presidio_sidecar.catalog import CATEGORY_IDS, default_category_ids
from presidio_sidecar.detection import DetectionPipeline, Finding, FindingSource
from presidio_sidecar.document_workflow import export_processed_document, pdf_retained_spans
from presidio_sidecar.extraction import DocumentExtractor
from presidio_sidecar.masking import MaskingSpec, processing_request
from presidio_sidecar.processing import (
    FindingKind,
    ManualFinding,
    ReviewAction,
    ReviewDecision,
    TextProcessor,
    finding_id,
)
from presidio_sidecar.redactions import RedactionArea, plan_redactions
from presidio_sidecar.vault import TokenVault


@dataclass(frozen=True)
class Case:
    #: Places in brackets are recognized: ``[value|type]``.
    lines: tuple[str, ...]
    readable: tuple[str, ...]
    masked: tuple[str, ...]
    #: Beginnings of the lines in which the user keeps every finding.
    kept: tuple[str, ...] = ()
    marked: str | None = None
    #: Word under a drawn black area.
    blacked: str | None = None
    categories: tuple[str, ...] = CATEGORY_IDS


BOTH_TYPES = (
    "Unterschrift [Weber|PERSON]",
    "Kunde [Weber|ORGANIZATION] liefert",
    "Lieferung an Weber erfolgt",
)

CASES = {
    "rest of a product name": Case(
        ("[Kronkraft S|ORGANIZATION] liefert", "Kunde [Kronkraft|ORGANIZATION] S", "Saldo Zinsen"),
        readable=("Saldo Zinsen",),
        masked=("Kronkraft",),
    ),
    "short name in ordinary words": Case(
        ("Hallo [Ben|PERSON]", "Bens Tickets", "Wir haben Benutzer"),
        readable=("Wir haben Benutzer",),
        masked=("Hallo Ben", "Bens"),
    ),
    "value kept in parts": Case(
        ("[Kronkraft S|ORGANIZATION] liefert", "Kunde [Kronkraft|ORGANIZATION] S"),
        kept=("Kunde",),
        readable=("Kunde Kronkraft S",),
        masked=("Kronkraft S liefert",),
    ),
    "two kept names in one word": Case(
        ("Frau [Huber|PERSON]", "Herr [Maier|PERSON]", "Team [Huber|PERSON]/[Maier|PERSON]"),
        kept=("Team",),
        readable=("Team Huber/Maier",),
        masked=("Frau Huber", "Herr Maier"),
    ),
    "one of two names in a word kept": Case(
        ("Frau [Huber|PERSON]", "Herr [Maier|PERSON]", "Team [Huber|PERSON]/[Maier|ORGANIZATION]"),
        categories=default_category_ids(),
        readable=("Team", "/Maier"),
        masked=("Frau Huber", "Herr Maier", "Team Huber"),
    ),
    "kept name twice in one word": Case(
        ("Frau [Ben|PERSON]", "Team [Ben|PERSON]-[Ben|PERSON]"),
        kept=("Team",),
        readable=("Team Ben-Ben",),
        masked=("Frau Ben",),
    ),
    # Without "maier", "ben" stands there twice as a word of its own.
    "kept name beside a masked one": Case(
        (
            "Frau [Ben|PERSON]",
            "Herr [maier|PERSON]",
            "Team [ben|ORGANIZATION]/[ben|ORGANIZATION][maier|PERSON]",
        ),
        categories=default_category_ids(),
        readable=("Team ben/ben",),
        masked=("Frau Ben", "maier"),
    ),
    # Beside the kept name, "annahuber" looks like part of a web address. Nobody asked about it.
    "kept name before a dot": Case(
        ("Frau [Huber|PERSON]", "Herr [Maier|PERSON]", "Team [Maier|PERSON].annahuber"),
        kept=("Team",),
        readable=("Team Maier.annahuber",),
        masked=("Frau Huber", "Herr Maier"),
    ),
    "rest of a kept name beside a mark": Case(
        ("Ort Linz", "Firma [Huber|ORGANIZATION]", "Kunde [Linz Huber|PERSON]"),
        marked="Linz",
        categories=("organizations",),
        readable=("Kunde", "Huber"),
        masked=("Linz", "Firma Huber"),
    ),
    "rest of a kept name beside a drawn area": Case(
        ("Frau [Huber|PERSON]", "Kunde [Anna Huber|PERSON]"),
        kept=("Kunde",),
        blacked="Anna",
        readable=("Kunde", "Huber"),
        masked=("Frau Huber", "Anna"),
    ),
    "neighbours after removal": Case(
        ("[Café Eva|ORGANIZATION]", "Café [Maier|PERSON] evahof"),
        readable=("evahof",),
        masked=("Café Eva", "Maier"),
    ),
    # What stood between "Anna" and "Huber" is masked. Now they follow each other in the text.
    "parts of a name around a masked word": Case(
        ("Frau [Anna Huber|PERSON]", "Zuerst rief Anna [Kronkraft|ORGANIZATION] Huber an"),
        readable=("Zuerst rief Anna", "Huber an"),
        masked=("Frau Anna", "Kronkraft"),
    ),
    "parts of a name around a masked end of a line": Case(
        ("Frau [Anna Huber|PERSON]", "Zuerst rief Anna [Kronkraft|ORGANIZATION]", "Huber war da"),
        readable=("Zuerst rief Anna", "Huber war da"),
        masked=("Frau Anna", "Kronkraft"),
    ),
    "parts of a name around a masked start of a line": Case(
        ("Frau [Anna Huber|PERSON]", "Zuerst rief Anna", "[Kronkraft|ORGANIZATION] Huber war da"),
        readable=("Zuerst rief Anna", "Huber war da"),
        masked=("Frau Anna", "Kronkraft"),
    ),
    "parts of a name around a masked line": Case(
        (
            "Frau [Anna Huber|PERSON]",
            "Zuerst rief Anna",
            "[Kronkraft Bau|ORGANIZATION]",
            "Huber war da",
        ),
        readable=("Zuerst rief Anna", "Huber war da"),
        masked=("Frau Anna", "Kronkraft"),
    ),
    "parts of a name around a kept word": Case(
        (
            "Frau [Anna Huber|PERSON]",
            "Herr [Reich|PERSON]",
            "Zuerst rief Anna [Reich|PERSON] Huber an",
        ),
        kept=("Zuerst",),
        readable=("Zuerst rief Anna Reich Huber an",),
        masked=("Frau Anna", "Herr Reich"),
    ),
    "parts of a name around a drawn area": Case(
        ("Frau [Anna Huber|PERSON]", "Zuerst rief Anna Kronkraft Huber an"),
        blacked="Kronkraft",
        readable=("Zuerst rief Anna", "Huber an"),
        masked=("Frau Anna", "Kronkraft"),
    ),
    "parts of a number around a masked word": Case(
        (
            "Telefon [0664 1234567|PHONE_NUMBER]",
            "Zuerst 0664 [Kronkraft|ORGANIZATION] 1234567 Stück",
        ),
        readable=("Zuerst 0664", "1234567 Stück"),
        masked=("Telefon 0664", "Kronkraft"),
    ),
    "replacement wider than the value": Case(
        ("[LG|ORGANIZATION]-Folgeauftrag",),
        readable=("Folgeauftrag",),
        masked=("LG-",),
    ),
    "mark that cuts a word": Case(
        ("Frau [Huber|PERSON]", "Benutzer annahuber", "Anna zahlt"),
        marked="Anna",
        readable=("Benutzer", "zahlt"),
        masked=("huber", "Anna"),
    ),
    "name that is also a company": Case(
        BOTH_TYPES, readable=("Lieferung an", "erfolgt"), masked=("Weber",)
    ),
    "name that is also a company, only names": Case(
        BOTH_TYPES,
        categories=default_category_ids(),
        readable=("Kunde Weber liefert",),
        masked=("Unterschrift Weber", "an Weber"),
    ),
    "name that is also a company, only companies": Case(
        BOTH_TYPES,
        categories=("organizations",),
        readable=("Unterschrift Weber",),
        masked=("Kunde Weber", "an Weber"),
    ),
}


class BracketNer:
    def __init__(self, findings: tuple[Finding, ...]) -> None:
        self.findings = findings

    def detect(self, _text: str) -> tuple[Finding, ...]:
        return self.findings


@pytest.fixture
def processor(tmp_path: Path) -> Iterator[TextProcessor]:
    state = tmp_path / "vault"
    state.mkdir(mode=0o700)
    # A fixed secret always invents the same surrogates.
    secret = state / "token-vault.secret"
    secret.write_bytes(bytes(range(32)))
    secret.chmod(0o600)
    vault = TokenVault(state)
    try:
        yield TextProcessor(vault)
    finally:
        vault.close()


def _spec(case: Case, style: str) -> MaskingSpec:
    reversible = style in {"codes", "surrogates"}
    return MaskingSpec(
        method="reversible" if reversible else "irreversible",
        style=style,  # type: ignore[arg-type]
        categories=case.categories,
        anonymize=not reversible and case.categories == CATEGORY_IDS,
    )


def _saved_text(tmp_path: Path, processor: TextProcessor, case: Case, style: str) -> str:
    source, destination = tmp_path / "original.pdf", tmp_path / "export.pdf"
    seeds: list[tuple[int, int, str]] = []
    with fitz.open() as pdf:
        page, offset = pdf.new_page(), 0
        for number, line in enumerate(case.lines):
            before, *marked = line.replace("]", "[").split("[")
            plain = before
            for value, after in zip(marked[::2], marked[1::2], strict=True):
                name, entity_type = value.split("|")
                start = offset + len(plain)
                seeds.append((start, start + len(name), entity_type))
                plain += name + after
            page.insert_text((72, 72 + number * 30), plain, fontsize=12)
            offset += len(plain) + 1
        pdf.save(source)
    document = DocumentExtractor().extract_path(source, ocr="never")
    text = document.text
    detection = DetectionPipeline(
        BracketNer(
            tuple(
                Finding(entity_type, start, end, 0.95, FindingSource.NER, text=text[start:end])
                for start, end, entity_type in seeds
            )
        )
    ).analyze(text, suspicion_enabled=False)

    decisions = tuple(
        ReviewDecision(finding_id(finding, kind=kind), ReviewAction.REJECT)
        for kind, findings in (
            (FindingKind.CONFIRMED, detection.confirmed),
            (FindingKind.SUSPICIOUS, detection.suspicious),
        )
        for finding in findings
        if text[: finding.start].split("\n")[-1].startswith(case.kept or ("\0",))
    )
    marks: tuple[ManualFinding, ...] = ()
    if case.marked:
        start = text.index(case.marked)
        marks = (ManualFinding("PERSON", start, start + len(case.marked)),)
    areas: list[RedactionArea] = []
    if case.blacked:
        with fitz.open(source) as pdf:
            box, (width, height) = pdf[0].search_for(case.blacked)[0], pdf[0].rect.br
        x0, x1 = box.x0 / width, box.x1 / width
        areas.append(RedactionArea(page=0, x0=x0, y0=box.y0 / height, x1=x1, y1=box.y1 / height))
    processing = processor.apply(
        text,
        detection,
        processing_request(_spec(case, style), decisions=decisions, manual_findings=marks),
        commit=False,
        redactions=plan_redactions(areas, document, source),
    )
    export_processed_document(
        source,
        destination,
        document=document,
        source_text=text,
        processing=processing,
        pdf_retained_spans=pdf_retained_spans(text, detection, processing),
    )

    with fitz.open(destination) as exported:
        return " ".join(exported[0].get_text().split())


@pytest.mark.parametrize("style", ["codes", "surrogates", "placeholder", "mask", "remove"])
@pytest.mark.parametrize("case", CASES.values(), ids=CASES)
def test_pdf_saves_what_the_review_shows(
    tmp_path: Path, processor: TextProcessor, case: Case, style: str
) -> None:
    result = _saved_text(tmp_path, processor, case, style)
    assert all(value in result for value in case.readable), result
    assert not any(value in result for value in case.masked), result


def test_pdf_saves_an_invented_name_that_contains_a_masked_one(
    tmp_path: Path, processor: TextProcessor
) -> None:
    # "Anna Weber" has the same invented name in every document, even in one that is about
    # a person of that name.
    name = "Anna Weber"
    person = Finding("PERSON", 0, len(name), 0.95, FindingSource.NER, text=name)
    earlier = DetectionPipeline(BracketNer((person,))).analyze(name, suspicion_enabled=False)
    case = Case(("Frau [Anna Weber|PERSON]",), readable=(), masked=())
    invented = processor.apply(name, earlier, processing_request(_spec(case, "surrogates"))).text
    surname = invented.split()[-1]
    assert surname not in name

    case = replace(case, lines=(*case.lines, f"Herr [{surname}|PERSON]", "Ende"))
    result = _saved_text(tmp_path, processor, case, "surrogates")

    # What is left of the surname is part of the invented name.
    assert invented in result and result.count(surname) == 1, result
