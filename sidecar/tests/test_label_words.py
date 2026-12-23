"""Field labels raise no name suspicion, and no name gets lost on the way.

On a card statement the suspicion check asked about "Ihr Kartenlimit", "Card
Product" and "Karten-Hotline Tel". Without a second opinion such labels were
masked like names. ``stopwords/*_label_words.txt`` lists the words of field
labels; what consists of them alone stays readable. Most tests here therefore
guard the lists: a careless entry must fail before it hides a name.
"""

from __future__ import annotations

import importlib
import json
import pkgutil
import re
from collections.abc import Callable, Iterable, Iterator
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from faker.providers import address, person
from phonenumbers import geodata

from presidio_sidecar.detection import (
    DetectionPipeline,
    Finding,
    FindingSource,
    LanguageSegment,
    load_label_words,
)
from presidio_sidecar.detection.suspicion import NAME_SUSPICION_DETECTOR
from presidio_sidecar.detection.wordlists import LabelWords, parse_label_words
from presidio_sidecar.languages import packs

ROOT = Path(__file__).resolve().parents[2]
NO_LABELS = LabelWords(words={}, endings={})

#: "Date" is a Japanese surname, but also the end of every second label on
#: English statements ("Posting Date").
LABEL_ENDS_THAT_ARE_NAMES = {"date"}
#: Function words and "General", "Kosten" or "Steuer" are names somewhere. They
#: never end a label, so a name of two words cannot consist of them.
INNER_WORDS_THAT_ARE_NAMES = {
    *("aller", "aus", "das", "den", "der", "die", "einer", "nur", "sie", "the", "und", "von", "zu"),
    *("company", "general", "job", "kosten", "steuer"),
}
#: Small places in the USA, Italy and Japan, "Namen" for Namur, and the state
#: abbreviation of Idaho. As labels these words are too frequent to leave out.
LABEL_ENDS_THAT_ARE_PLACES = {
    *("date", "deposit", "id", "meeting", "namen", "section", "tel", "termine"),
}

_WORD = re.compile(r"[^\W\d_]+(?:[-’'][^\W\d_]+)*")


class StubNer:
    def __init__(self, findings: Iterable[Finding] = ()) -> None:
        self.findings = tuple(findings)

    def detect(self, text: str) -> tuple[Finding, ...]:
        return self.findings


@cache
def _pipeline(language: str, *, labels: bool) -> DetectionPipeline:
    return DetectionPipeline(
        StubNer(), language=language, label_words=None if labels else NO_LABELS
    )


def _suspicions(text: str, *, language: str = "de", labels: bool = True) -> tuple[Finding, ...]:
    return _pipeline(language, labels=labels).analyze(text).suspicious


# -- the rule ----------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Ihr Kartenlimit / Your Spending Limit",
        "Kartenprodukt / Card Product",
        "Karten-Hotline Tel. +43 1 555 04 00",
        "Verfügt / Available",
        "Entgelt EUR",
        "Verfügbarer Betrag",
        "Gesetzlicher Vertreter",
        "Datum der letzten Zahlung",
        "ALLGEMEINE GESCHÄFTSBEDINGUNGEN",
        "Statement Date",
        "Withdrawals and Other Debits",
        "Sender’s Instructions",
    ],
)
@pytest.mark.parametrize("language", ["de", "en"])
def test_field_label_raises_no_suspicion_in_either_language(text: str, language: str) -> None:
    # Bilingual forms put both languages on one line, so the language of the
    # paragraph must not matter.
    assert _suspicions(text, language=language) == ()


@pytest.mark.parametrize(
    "text",
    [
        "Karteninhaber Maier",
        "Kontoinhaber Vinzenz Auersperger",
        "Vinzenz Auersperger Kontonummer",
        "Projektleiter Hlaváček Telefon",
        "Cardholder Torbjörn Ekdahl",
        # "Neuer", "Menge" and "Preis" occur in labels but are surnames as well.
        "Karteninhaber Neuer",
        "Karteninhaber Menge",
        "Karteninhaber Preis",
        # "Hornung" ends like "Rechnung" and "Kaplan" like "Zeitplan".
        "Karteninhaber Hornung",
        "Vertragspartner Kaplan",
    ],
)
def test_name_next_to_field_label_stays_a_suspicion_unchanged(text: str) -> None:
    assert [finding.text for finding in _suspicions(text)] == [text]


def test_language_segments_use_the_same_label_words() -> None:
    text = "Ihr Kartenlimit / Your Spending Limit\nKarteninhaber Maier"
    by_language = _pipeline("de", labels=True).analyze(
        text,
        languages=(LanguageSegment(0, len(text), "de"),),
        sentence_starters_by_language={"de": ("Bitte",)},
    )

    assert [finding.text for finding in by_language.suspicious] == ["Karteninhaber Maier"]
    assert by_language.suspicious == _suspicions(text)


def test_repetition_inside_a_field_label_brings_the_whole_label_back() -> None:
    # A company can be called like a field. Its name must be masked wherever it
    # occurs, or the residual-text check stops the PDF export.
    text = "Saldo liefert.\nVerfügbarer Saldo\nFälliger Zeitraum"
    found = (Finding("ORGANIZATION", 0, 5, 0.9, FindingSource.NER, text="Saldo"),)

    def suspicions(label_words: LabelWords | None) -> list[Finding]:
        pipeline = DetectionPipeline(StubNer(found), label_words=label_words)
        return list(pipeline.analyze(text).suspicious)

    with_labels, without_labels = suspicions(None), suspicions(NO_LABELS)

    assert [finding.text for finding in with_labels] == ["Verfügbarer Saldo"]
    assert with_labels == without_labels[:1]
    assert [finding.text for finding in without_labels[1:]] == ["Fälliger Zeitraum"]


def test_rest_of_a_repetition_does_not_bring_field_labels_back() -> None:
    # NER finds "Kronkraft S" once and once only "Kronkraft". The "S" left over says
    # nothing about the "S" in "Saldo".
    text = "Kronkraft S liefert.\nKronkraft S zahlt.\nVerfügbarer Saldo"
    found = tuple(
        Finding("ORGANIZATION", start, end, 0.9, FindingSource.NER, text=text[start:end])
        for start, end in ((0, 11), (21, 30))
    )

    result = DetectionPipeline(StubNer(found)).analyze(text)

    assert [finding.text for finding in result.suspicious] == ["S"]


# -- the notation ------------------------------------------------------------


def test_every_word_must_be_known_and_the_last_one_must_end_a_label() -> None:
    labels = parse_label_words(["# Kommentar", "", "Betrag/s,es", "+Neuer", "+für"])

    assert labels.is_label(["Betrag"]) and labels.is_label(["BETRAGES"])
    assert labels.is_label(["Neuer", "Betrag"])
    assert not labels.is_label(["Betrag", "Neuer"])
    assert not labels.is_label(["Betrag", "für", "Maier"])
    assert not labels.is_label([])


def test_ending_covers_its_own_word_and_longer_compounds() -> None:
    labels = parse_label_words(["-nummer/n"])

    assert labels.is_label(["Nummer"]) and labels.is_label(["Kundennummern"])
    # Three letters are too few: "Rathgeber" would be "-geber" with four.
    assert not labels.is_label(["Abcnummer"])


def test_exact_word_beats_ending_and_longest_ending_wins() -> None:
    labels = parse_label_words(["-sicherung/en", "+-versicherung/en", "Mietversicherung"])

    assert labels.is_label(["Datensicherung"])
    assert not labels.is_label(["Lebensversicherungen"])
    assert labels.is_label(["Mietversicherung"])


def test_hyphenated_word_is_known_only_if_every_part_is() -> None:
    labels = parse_label_words(["Karten", "Mail", "-hotline", "Adresse", "+Service"])

    assert labels.is_label(["Karten-Hotline"]) and labels.is_label(["E-Mail-Adresse"])
    assert not labels.is_label(["Maier-Hotline"])
    assert not labels.is_label(["Karten-Service"])


def test_if_entries_disagree_the_one_that_keeps_more_suspicions_wins() -> None:
    for lines in (["Standard", "+Standard"], ["+Standard", "Standard"]):
        assert not parse_label_words(lines).is_label(["Standard"])


# -- the lists ---------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "Allgemeine Versicherung",
        "Technische Universität",
        "Allgemeine Zeitung",
        "Gesellschaft für Konsumforschung",
        "Kassenärztliche Vereinigung",
        "Card Service",
        "Safety Insurance",
        "Premium Credit",
        "Commercial Credit",
        "Personal Finance",
        "Emergency Services",
        "Industrial Supply",
        "Property Partners",
        "Office Depot",
        "Public Storage",
        "Contact Energy",
        "Payment Services Austria",
        "Financial Times",
        "Automatic Data Processing",
        "Legal Services Corporation",
        "Kaution GmbH",
    ],
)
def test_organization_made_of_ordinary_words_is_no_field_label(name: str) -> None:
    assert not load_label_words().is_label(name.split())


def _values(package: ModuleType, wanted: Callable[[str], bool]) -> Iterator[str]:
    """All strings in the data tables of a package's submodules."""

    def strings(value: Any) -> Iterator[str]:
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for key, item in value.items():
                yield from strings(key)
                yield from strings(item)
        elif isinstance(value, (tuple, list, set, frozenset)):
            for item in value:
                yield from strings(item)

    for info in pkgutil.iter_modules(package.__path__):
        module = importlib.import_module(f"{package.__name__}.{info.name}")
        owner = getattr(module, "Provider", module)
        for attribute in filter(wanted, dir(owner)):
            yield from strings(getattr(owner, attribute))


def _is_name_table(attribute: str) -> bool:
    return "name" in attribute and "format" not in attribute and attribute != "language_names"


def _is_city_table(attribute: str) -> bool:
    return bool(re.search(r"city|cities|town|munic|village", attribute)) and not re.search(
        r"format|suffix|prefix|part|alpha", attribute
    )


def test_no_known_name_can_end_a_field_label() -> None:
    labels = load_label_words()
    names = {word for value in _values(person, _is_name_table) for word in _WORD.findall(value)}
    assert len(names) > 40_000

    ends = {name.casefold() for name in names if labels.is_label([name])}
    # Followed by a word that ends a label, an inner word counts as known.
    known = {name.casefold() for name in names if labels.is_label([name, "Nummer"])}

    assert ends <= LABEL_ENDS_THAT_ARE_NAMES
    assert known - ends <= INNER_WORDS_THAT_ARE_NAMES


def test_no_known_place_can_end_a_field_label() -> None:
    labels = load_label_words()
    places = {
        # Area codes list several places in one entry ("Cranzahl, Sehma").
        part
        for source in (_values(geodata, "data".__eq__), _values(address, _is_city_table))
        for value in set(source)
        for part in re.split(r"[,/;()]", value)
    }
    assert {"Mürzzuschlag", "Ochtendung", "Cranzahl"} <= places

    hits = {" ".join(_WORD.findall(place)).casefold() for place in places if place.strip()}
    hits = {place for place in hits if labels.is_label(place.split())}

    assert hits <= LABEL_ENDS_THAT_ARE_PLACES


@pytest.mark.parametrize("filename", [pack.label_words_file for pack in packs()])
def test_entries_follow_the_notation_and_appear_once(filename: str) -> None:
    lines = (ROOT / "stopwords" / filename).read_text(encoding="utf-8").splitlines()
    entries = [line for line in lines if line.strip() and not line.startswith("#")]
    word = r"[^\W\d_]+(?:-[^\W\d_]+)*"

    assert [
        entry for entry in entries if not re.fullmatch(rf"\+?-?{word}(/\w+(,\w+)*)?", entry)
    ] == []
    stems = [entry.removeprefix("+").partition("/")[0].casefold() for entry in entries]
    assert sorted({stem for stem in stems if stems.count(stem) > 1}) == []


# -- whole documents ---------------------------------------------------------


def _corpus() -> Iterator[tuple[str, str, str, list[tuple[int, int]]]]:
    path = ROOT / "testdata" / "zweitmeinung" / "korpus.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        document = json.loads(line)
        names = [(span["start"], span["end"]) for span in document["gold"]]
        yield document["id"], document["sprache"], document["text"], names


def _forms() -> Iterator[tuple[str, str, str, list[tuple[int, int]]]]:
    for path in sorted((ROOT / "testdata" / "forms").glob("*.txt")):
        # Three spaces separate the cells of a form. The app reads them as lines
        # of their own; copied text often joins them with a single space.
        for gap in ("\n", " "):
            text = ""
            names = []
            source = re.sub(" {3,}", gap, path.read_text(encoding="utf-8"))
            for part in re.split(r"(\[\[\w+\|[^\]]+\]\])", source):
                if part.startswith("[["):
                    part = part[2:-2].partition("|")[2]
                    names.append((len(text), len(text) + len(part)))
                text += part
            yield path.name, "en" if path.name.startswith("en") else "de", text, names


@pytest.mark.parametrize(("documents", "minimum"), [(_corpus, 0.5), (_forms, 0.25)])
def test_every_marked_name_keeps_its_question(documents: Any, minimum: float) -> None:
    """The guarantee behind the lists, on every name marked in the test data.

    No NER runs before this, so the suspicion check has to find every name by
    itself: the hardest case for the rule.
    """

    false = dropped = 0
    for document_id, language, text, names in documents():
        before = _suspicions(text, language=language, labels=False)
        after = _suspicions(text, language=language)
        covered = {index for finding in after for index in range(finding.start, finding.end)}
        for finding in before:
            touched = [name for name in names if name[0] < finding.end and finding.start < name[1]]
            for start, end in touched:
                kept = range(max(start, finding.start), min(end, finding.end))
                assert covered.issuperset(kept), (document_id, finding.text)
            if finding.detector == NAME_SUSPICION_DETECTOR and not touched:
                false += 1
                dropped += finding not in after

    # Lists that no longer load would pass every check above.
    assert dropped / false > minimum
