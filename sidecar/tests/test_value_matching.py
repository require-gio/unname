"""Which places count as repetitions of a masked value.

The expected places stand in brackets in the text itself.
"""

from __future__ import annotations

import pytest

from presidio_sidecar.detection.pipeline import iter_value_occurrences
from presidio_sidecar.value_matching import (
    Repetition,
    enclosing_word,
    is_repetition,
    marked_rule,
    repetition_rule,
)


def _marked(value: str, text: str, entity_type: str) -> str:
    rule = repetition_rule(value, entity_type)
    places = [
        (start, end)
        for start, end, _key in iter_value_occurrences(text, (value,))
        if is_repetition(text, start, end, rule)
    ]
    for start, end in reversed(places):
        text = f"{text[:start]}[{text[start:end]}]{text[end:]}"
    return text


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # Up to three letters: only as a word of its own, or with a genitive s.
        ("Ben", "Hallo [Ben], [Ben]s Schreiben haben alle Benutzer."),
        ("Jan", "[Jan] zahlt im Januar an [JAN]."),
        ("LG", "Folgelieferung von [LG] und [LG]-Monitor erfolgreich."),
        ("da", "[da] ist das"),
        ("Heß", "[Heß], [HESS] und Hessen"),
        # From four letters: also at the beginning of a longer word.
        ("Ines", "[Ines] kauft eines der Business-Tickets im [Ines]weg."),
        ("Reich", "Frau [Reich], Bereich Österreich, [Reich]s Vertrag"),
        ("Huber", "[Huber]hof, Herr[Huber], GmbH[Huber], Neuhuber"),
        # Whether a clause is meant is a question for the review.
        ("Klaus", "[Klaus] unterschreibt [Klaus]el 5."),
        # A single letter at the end must stand alone.
        ("Kronkraft S", "[Kronkraft S], [KRONKRAFT S]-Serie, Kronkraft\nSehr geehrte Frau"),
        # One word, separated at the end of the line.
        ("Ben", "Dein Schrei-\nben liegt bei der Tischlerei-\n[Ben]"),
        # No spaces between the words.
        ("王伟", "[王伟]先生"),
    ],
)
def test_names_are_not_found_inside_ordinary_words(value: str, expected: str) -> None:
    text = expected.replace("[", "").replace("]", "")

    assert _marked(value, text, "PERSON") == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Huber", "www.tischlerei[huber].at"),
        ("Huber", "WWW.TISCHLEREI[HUBER].AT"),
        ("Huber", "facebook.com/max[huber]"),
        ("Huber", "rechnung_anna[huber]_2024.pdf"),
        ("Huber", "C:\\Users\\anna[huber]\\Documents"),
        ("Huber", "/home/anna[huber]/vertrag"),
        ("Huber", "#team[huber] @anna[huber] info(at)elektro[huber](dot)at"),
        ("Huber", "Benutzer max[huber]84, a[huber] und A[HUBER]"),
        ("Max", "www.[max]bau.at, [max]i84, aber Maximum und Climax"),
        ("Eder", "www.holz[eder].at, aber jeder, entweder und Leder"),
        ("AA", "Sendung 1Z999AA101 von [AA]"),
    ],
)
def test_names_are_found_inside_addresses_and_user_names(value: str, expected: str) -> None:
    text = expected.replace("[", "").replace("]", "")

    assert _marked(value, text, "PERSON") == expected


@pytest.mark.parametrize(
    ("value", "entity_type", "expected"),
    [
        ("AT611904300234573201", "IBAN_CODE", "IBAN[AT611904300234573201]BIC"),
        ("1132784527", "CUSTOMER_NUMBER", "Nr[1132784527]a"),
        ("Studio54", "ORGANIZATION", "Tanz[Studio54]club"),
        ("17", "OTHER", "Hausnummer [17], 2017, 17,50 und A17"),
    ],
)
def test_long_numbers_and_codes_are_found_everywhere(
    value: str, entity_type: str, expected: str
) -> None:
    text = expected.replace("[", "").replace("]", "")

    assert _marked(value, text, entity_type) == expected


@pytest.mark.parametrize(
    ("rest", "rule"),
    [
        ("S", Repetition.NOWHERE),
        (",", Repetition.NOWHERE),
        ("der", Repetition.NOWHERE),
        ("& Co. KG", Repetition.NOWHERE),
        ("300", Repetition.NOWHERE),
        ("Installationen", Repetition.WORD_START),
        ("an der Glan", Repetition.WORD_START),
        ("555 04 00", Repetition.ANYWHERE),
    ],
)
def test_short_rest_is_not_looked_for_elsewhere(rest: str, rule: Repetition) -> None:
    assert repetition_rule(rest, "ORGANIZATION", rest=True) is rule


@pytest.mark.parametrize(
    ("text", "mark", "rule"),
    [
        ("Haus 7", "7", Repetition.WORD),
        ("Kronkraft S", "S", Repetition.WORD),
        ("Frau Huber", "Huber", Repetition.WORD_START),
        # Part of a word or number: exactly this part is wanted.
        ("Haus 17", "7", Repetition.ANYWHERE),
        ("haben", "ben", Repetition.ANYWHERE),
        ("Neuhuber", "huber", Repetition.ANYWHERE),
        ("Maier, Wien", ",", Repetition.NOWHERE),
    ],
)
def test_mark_decides_how_its_value_is_looked_for(text: str, mark: str, rule: Repetition) -> None:
    start = text.index(mark)

    assert marked_rule(text, start, start + len(mark), "PERSON") is rule


@pytest.mark.parametrize(
    ("text", "value", "word"),
    [
        ("laut Klausel 5", "Klaus", "Klausel"),
        ("am Huberhof", "Huber", "Huberhof"),
        ("Herr Huber kam", "Huber", "Huber"),
        ("Hubers Konto", "Huber", "Huber"),
        ("www.huberbau.at", "huber", "huber"),
    ],
)
def test_enclosing_word_ignores_genitive_and_addresses(text: str, value: str, word: str) -> None:
    start = text.index(value)
    left, right = enclosing_word(text, start, start + len(value))

    assert text[left:right] == word
