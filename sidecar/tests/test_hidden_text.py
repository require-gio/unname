"""Hidden text only stays in a saved copy if the document shows the same text."""

from __future__ import annotations

import pytest

from presidio_sidecar.hidden_text import MaskedPlace, ReviewedText
from presidio_sidecar.value_matching import Repetition

TEXT = (
    "Mietvertrag\n1. Vertragsparteien\nHans Meier, Hauptstraße 7\n2.  Miet-\ngegenstand\n"
    "Übergabe an Meier im Café Resümee\nAnlage 7\nKaution\n"
)


def _reviewed(*masked: tuple[str, str, Repetition]) -> ReviewedText:
    """``TEXT`` with the first occurrence of these values masked."""

    places = []
    for value, replacement, repetition in masked:
        start = TEXT.index(value)
        places.append(MaskedPlace(start, start + len(value), replacement, repetition))
    return ReviewedText(TEXT, places)


@pytest.mark.parametrize(
    ("title", "shown"),
    [
        ("Mietvertrag", "Mietvertrag"),
        ("1. Vertragsparteien", "1. Vertragsparteien"),
        # Only the letters and digits count, and the title keeps its own form.
        ("KAUTION", "KAUTION"),
        ("2 Mietgegenstand", "2 Mietgegenstand"),
        ("Cafe\N{COMBINING ACUTE ACCENT} Resümee", "Cafe\N{COMBINING ACUTE ACCENT} Resümee"),
        ("Hauptstrasse 7", "Hauptstrasse 7"),
        ("–", "–"),
        ("", ""),
        # Not in the document, or only as a part of a word.
        ("Kündigung wegen Diebstahl", None),
        ("Mietver", None),
        ("Anlage 77", None),
        ("Kaution Mietvertrag", None),
    ],
)
def test_a_text_is_only_shown_if_the_document_contains_it(title: str, shown: str | None) -> None:
    assert _reviewed().shown(title) == shown


def test_a_masked_value_is_masked_in_the_same_way() -> None:
    reviewed = _reviewed(("Hans Meier", "<<PERSON_1>>", Repetition.ANYWHERE))
    assert reviewed.shown("Hans Meier, Hauptstraße 7") == "<<PERSON_1>>, Hauptstraße 7"
    assert reviewed.shown("Hans Meier") == "<<PERSON_1>>"
    # The title keeps what stands around its first and last letter.
    assert reviewed.shown("„Hans  Meier“, (Hauptstraße 7)") == "„<<PERSON_1>>, Hauptstraße 7)"
    assert reviewed.shown("*Hans Meier*") == "*<<PERSON_1>>*"
    # A part of the value says who it is as well.
    assert reviewed.shown("Hans") == "<<PERSON_1>>"
    assert reviewed.shown("Vertragsparteien Hans") == "Vertragsparteien <<PERSON_1>>"
    assert _reviewed(("Hans Meier", "", Repetition.ANYWHERE)).shown("Hans Meier") == ""


def test_a_value_is_masked_in_all_places() -> None:
    reviewed = _reviewed(
        ("Hans Meier", "<<PERSON_1>>", Repetition.ANYWHERE),
        ("Meier", "<<PERSON_2>>", Repetition.WORD),
    )
    # The review only found the first place. The pages mask all others as well.
    assert reviewed.shown("Übergabe an Meier") == "Übergabe an <<PERSON_2>>"
    assert reviewed.has_masked_value("Übergabe an MEIER")
    assert not reviewed.has_masked_value("Übergabe an Meierhofer")
    assert not reviewed.has_masked_value("Übergabe an <<PERSON_1>>")


def test_a_short_value_says_nothing_about_other_places() -> None:
    reviewed = _reviewed(("7", "<<HOUSE_1>>", Repetition.NOWHERE))
    assert reviewed.shown("Anlage 7") == "Anlage 7"
    assert reviewed.shown("Hauptstraße 7") == "Hauptstraße <<HOUSE_1>>"


def test_an_invented_name_can_contain_a_masked_one() -> None:
    reviewed = _reviewed(("Hans Meier", "Hans Meierhofer", Repetition.ANYWHERE))
    assert reviewed.shown("Hans Meier") == "Hans Meierhofer"


def test_a_drawn_area_can_cover_a_masked_value() -> None:
    start = TEXT.index("Hans Meier")
    value = MaskedPlace(start, start + 10, "<<PERSON_1>>", Repetition.ANYWHERE)
    for area in ((start - 4, start + 30), (start + 5, start + 25), (start, start + 4)):
        reviewed = ReviewedText(TEXT, (value, MaskedPlace(*area)))
        shown = reviewed.shown("Vertragsparteien Hans Meier, Hauptstraße 7")
        assert shown is not None
        assert "Hans" not in shown and "Meier" not in shown
        assert reviewed.shown("Kaution") == "Kaution"
