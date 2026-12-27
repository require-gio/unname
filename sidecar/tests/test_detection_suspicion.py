"""Suspicion check closes the known recall gap."""

from __future__ import annotations

import pytest

from presidio_sidecar.detection import (
    DetectionPipeline,
    Finding,
    FindingSource,
    find_name_suspicions,
)
from presidio_sidecar.detection import pipeline as detection_pipeline


class EmptyNer:
    def detect(self, text: str) -> tuple[Finding, ...]:
        return ()


class SampleNer:
    def detect(self, text: str) -> tuple[Finding, ...]:
        start = text.index("Muster")
        return (
            Finding(
                "PERSON",
                start,
                start + len("Muster"),
                0.99,
                FindingSource.NER,
                text="Muster",
            ),
        )


class FirstLocationOnlyNer:
    def detect(self, text: str) -> tuple[Finding, ...]:
        value = "LG-Wels"
        start = text.index(value)
        return (
            Finding(
                "LOCATION",
                start,
                start + len(value),
                0.73,
                FindingSource.NER,
                text=value,
                detector="first-only",
            ),
        )


class EveryLocationNer:
    def detect(self, text: str) -> tuple[Finding, ...]:
        value = "LG-Wels"
        first = text.index(value)
        second = text.index(value, first + len(value))
        return tuple(
            Finding(
                "LOCATION",
                start,
                start + len(value),
                0.73,
                FindingSource.NER,
                text=value,
                detector="all",
            )
            for start in (first, second)
        )


def test_reference_case_wachtelhuber_brothers_detected_as_suspicion() -> None:
    text = "Die Rechnung geht an Gebrüder Wachtelhuber."

    findings = find_name_suspicions(text)

    assert len(findings) == 1
    assert findings[0].text == "Gebrüder Wachtelhuber"
    assert findings[0].source == FindingSource.SUSPICION


def test_sentence_initial_stopwords_prevent_false_positives() -> None:
    text = "Vielen Dank. Betreff Rechnung."

    assert find_name_suspicions(text) == ()


def test_sentence_starters_do_not_hide_names_behind_them() -> None:
    findings = find_name_suspicions("Bitte Gebrüder Wachtelhuber")

    assert len(findings) == 1
    assert findings[0].text == "Gebrüder Wachtelhuber"


def test_multi_word_phrase_is_cut_off_from_following_name() -> None:
    findings = find_name_suspicions("Vielen Dank Max Mustermann")

    assert [finding.text for finding in findings] == ["Max Mustermann"]


def test_non_breaking_space_joins_names_but_newline_does_not() -> None:
    assert [finding.text for finding in find_name_suspicions("Max\u00a0Mustermann")] == [
        "Max\u00a0Mustermann"
    ]
    assert find_name_suspicions("Max\nMustermann") == ()


def test_confirmed_span_not_reported_again_as_suspicion() -> None:
    text = "Gebrüder Wachtelhuber"
    confirmed = Finding(
        "ORGANIZATION",
        0,
        len(text),
        0.88,
        FindingSource.NER,
        text=text,
    )

    assert find_name_suspicions(text, (confirmed,)) == ()


def test_punctuation_between_words_forms_no_name_run() -> None:
    assert find_name_suspicions("Rechnung. Firma.") == ()


def test_newline_does_not_connect_name_with_next_field() -> None:
    findings = find_name_suspicions("Gebrüder Wachtelhuber\nE-Mail")

    assert [finding.text for finding in findings] == ["Gebrüder Wachtelhuber"]


def test_job_titles_and_cloud_services_in_resume_not_name_suspicion() -> None:
    text = (
        "AI Software Architect 08/2025 – heute. Full Stack Developer. "
        "Tools: Azure AI, Azure DevOps, Azure Data Factory. Ansprechpartner Gebrüder Wachtelhuber"
    )

    findings = find_name_suspicions(text)

    assert [finding.text for finding in findings] == ["Ansprechpartner Gebrüder Wachtelhuber"]


def test_bank_and_legal_form_turn_suspicion_into_company() -> None:
    findings = find_name_suspicions(
        "Union AG (Volksbank Freiburg) Freiburg, Partner Kanzlei Beispiel GmbH, Hans Meier"
    )

    assert [(finding.entity_type, finding.text) for finding in findings] == [
        ("ORGANIZATION", "Union AG"),
        ("ORGANIZATION", "Volksbank Freiburg"),
        ("ORGANIZATION", "Partner Kanzlei Beispiel GmbH"),
        ("PERSON", "Hans Meier"),
    ]


def test_tabulator_does_not_connect_table_cells() -> None:
    # Table cells are separated by tabs in the source text.
    assert find_name_suspicions("Variable\tBedeutung\nOLLAMA_HOST\tAdresse") == ()
    findings = find_name_suspicions("Kunde\tGebrüder Wachtelhuber")
    assert [finding.text for finding in findings] == ["Gebrüder Wachtelhuber"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Es gilt der Firmensitz Wien.", ("LOCATION", "Wien")),
        ("Als Gerichtsstand Hannover vereinbart.", ("LOCATION", "Hannover")),
        # Neither a town that follows a person nor an unknown word after a place.
        ("Es schreibt Sachbearbeiterin Wien.", ("PERSON", "Sachbearbeiterin Wien")),
        ("Es gilt der Firmensitz Wachtelhuber.", ("PERSON", "Firmensitz Wachtelhuber")),
    ],
)
def test_a_town_after_a_kind_of_place_is_no_name(text: str, expected: tuple[str, str]) -> None:
    (finding,) = find_name_suspicions(text)
    assert (finding.entity_type, finding.text) == expected


def test_pipeline_separates_confirmed_and_suspicious_categories() -> None:
    text = "Gebrüder Wachtelhuber"

    result = DetectionPipeline(EmptyNer()).analyze(text)

    assert result.confirmed == ()
    assert [finding.text for finding in result.suspicious] == [text]


def test_pipeline_suppresses_patterns_despite_high_ner_score() -> None:
    result = DetectionPipeline(SampleNer()).analyze("Muster")

    assert result.confirmed == ()
    assert result.suspicious == ()


def test_pipeline_includes_previous_stages_in_coverage() -> None:
    text = "Gebrüder Wachtelhuber"
    master_data = Finding(
        "ORGANIZATION",
        0,
        len(text),
        1.0,
        FindingSource.MASTER_DATA,
        text=text,
    )

    result = DetectionPipeline(EmptyNer()).analyze(text, confirmed=(master_data,))

    assert result.confirmed == (master_data,)
    assert result.suspicious == ()


def test_pipeline_reports_ner_and_suspicion_phase_to_job_progress() -> None:
    phases: list[str] = []

    DetectionPipeline(EmptyNer()).analyze("Text", progress=phases.append)

    assert phases == ["ner", "suspicion"]


def test_pipeline_adds_skipped_exact_repetition_to_review() -> None:
    text = "Registergericht: LG-Wels\nFooter: LG-Wels"

    result = DetectionPipeline(FirstLocationOnlyNer()).analyze(text)

    assert [(finding.entity_type, finding.text) for finding in result.confirmed] == [
        ("LOCATION", "LG-Wels")
    ]
    assert [
        (finding.entity_type, finding.text, finding.source, finding.detector)
        for finding in result.suspicious
    ] == [("LOCATION", "LG-Wels", FindingSource.SUSPICION, "exact_duplicate")]
    assert result.suspicious[0].start == text.rindex("LG-Wels")


def test_pipeline_does_not_duplicate_already_detected_occurrences() -> None:
    result = DetectionPipeline(EveryLocationNer()).analyze("LG-Wels und LG-Wels")

    assert len(result.confirmed) == 2
    assert result.suspicious == ()


def test_pipeline_adds_beginning_of_a_longer_word_to_review() -> None:
    text = "Ort: LG-Wels; Produkt: LG-Welsberg"

    result = DetectionPipeline(FirstLocationOnlyNer()).analyze(text)

    assert len(result.confirmed) == 1
    assert [(finding.text, finding.start) for finding in result.suspicious] == [
        ("LG-Wels", text.rindex("LG-Wels"))
    ]


@pytest.mark.parametrize(
    ("value", "duplicate"),
    [
        ("Google", "GOOGLE"),
        ("Budapest", "BUDAPEST"),
        ("Hans Meier", "Hans\n  Meier"),
        ("Hans Meier", "H a n s M e i e r"),
        ("Hans Meier", "HansMeier"),
        ("Straße", "STRASSE"),
        ("STRASSE", "Straße"),
        ("Café", "Cafe\u0301"),
        ("Firma", "Ｆｉｒｍａ"),
    ],
)
def test_repetition_search_normalizes_like_pdf_check_with_original_offsets(
    value: str, duplicate: str
) -> None:
    text = f"{value} | {duplicate}"
    seed = Finding("PERSON", 0, len(value), 0.9, FindingSource.NER, text=value)

    result = DetectionPipeline(EmptyNer()).analyze(text, confirmed=(seed,), suspicion_enabled=False)

    assert [(finding.text, finding.start, finding.end) for finding in result.suspicious] == [
        (duplicate, len(value) + 3, len(text))
    ]


def test_whitespace_tolerant_repetition_invents_no_name_in_email() -> None:
    text = "Erika Musterfrau | erikamusterfrau97@example.org"
    seed = Finding("PERSON", 0, 16, 0.9, FindingSource.NER, text="Erika Musterfrau")

    result = DetectionPipeline(EmptyNer()).analyze(text, confirmed=(seed,), suspicion_enabled=False)

    assert result.suspicious == ()


def test_partially_detected_repetition_sends_free_rest_to_review() -> None:
    text = "Firmensitz Wien | Firmensitz Wien"
    confirmed = (
        Finding("LOCATION", 11, 15, 0.9, FindingSource.NER, text="Wien"),
        Finding("PERSON", 18, len(text), 0.9, FindingSource.NER, text="Firmensitz Wien"),
    )

    result = DetectionPipeline(EmptyNer()).analyze(
        text, confirmed=confirmed, suspicion_enabled=False
    )

    assert [(finding.text, finding.start, finding.end) for finding in result.suspicious] == [
        ("Firmensitz", 0, 10)
    ]
    assert result.confirmed == confirmed


def _found(text: str, *values: tuple[str, str]) -> tuple[Finding, ...]:
    """The first place of each value, as if only that one had been recognized."""

    return tuple(
        Finding(entity_type, start, start + len(value), 0.9, FindingSource.NER, text=value)
        for value, entity_type in values
        for start in [text.index(value)]
    )


def _repeated(text: str, confirmed: tuple[Finding, ...]) -> list[tuple[str, str | None]]:
    result = DetectionPipeline(EmptyNer()).analyze(
        text, confirmed=confirmed, suspicion_enabled=False
    )
    return [
        (text[: finding.start].split("\n")[-1] + f"[{finding.text}]", finding.detector)
        for finding in result.suspicious
    ]


def test_rest_of_a_repetition_is_masked_but_not_looked_for_elsewhere() -> None:
    # The second time, only "Kronkraft" was recognized.
    text = "Kronkraft S\nKunde der Kronkraft S\nSaldo und Zinsen\nS"
    second = text.rindex("Kronkraft")
    confirmed = (
        *_found(text, ("Kronkraft S", "ORGANIZATION")),
        Finding("ORGANIZATION", second, second + 9, 0.9, FindingSource.NER, text="Kronkraft"),
    )

    assert _repeated(text, confirmed) == [("Kunde der Kronkraft [S]", "duplicate_rest")]


def test_longer_rest_of_a_repetition_is_looked_for_elsewhere() -> None:
    text = "Erika Hofer\nFrau Erika Hofer\nFamilie Hofer"
    second = text.rindex("Erika")
    confirmed = (
        *_found(text, ("Erika Hofer", "PERSON")),
        Finding("PERSON", second, second + 5, 0.9, FindingSource.NER, text="Erika"),
    )

    assert _repeated(text, confirmed) == [
        ("Frau Erika [Hofer]", "duplicate_rest"),
        ("Familie [Hofer]", "exact_duplicate"),
    ]


def test_names_are_not_repeated_inside_ordinary_words() -> None:
    text = "Ben Reich und Ines\nWir haben eines der Schreiben\nim Bereich Österreich\nan Ben"

    assert _repeated(
        text, _found(text, ("Ben", "PERSON"), ("Reich", "PERSON"), ("Ines", "PERSON"))
    ) == [("an [Ben]", "exact_duplicate")]


def test_word_left_over_by_a_masked_name_is_checked_as_well() -> None:
    # Once "Huber" is masked, "hof" stands alone and the PDF check would find it.
    text = "Huber\nHof\nam Huberhof"

    assert _repeated(text, _found(text, ("Huber", "PERSON"), ("Hof", "LOCATION"))) == [
        ("am [Huber]", "exact_duplicate"),
        ("am Huber[hof]", "exact_duplicate"),
    ]


def test_whole_value_wins_over_the_rest_of_another() -> None:
    # "Eva" is what "Café" leaves of the café, and a person of her own.
    text = "Café Eva\nCafé Eva\nEva"
    second = text.rindex("Café")
    confirmed = (
        Finding("PERSON", 0, 8, 0.9, FindingSource.NER, text="Café Eva"),
        Finding("PERSON", second, second + 4, 0.9, FindingSource.NER, text="Café"),
        Finding("PERSON", len(text) - 3, len(text), 0.9, FindingSource.NER, text="Eva"),
    )

    assert _repeated(text, confirmed) == [("Café [Eva]", "exact_duplicate")]


@pytest.mark.parametrize(
    ("recognized", "expected"),
    [
        # A name must not stay readable because it was once taken for a company.
        (("ORGANIZATION", "ORGANIZATION", "PERSON"), "PERSON"),
        (("LOCATION", "ADDRESS"), "ADDRESS"),
        # If both need the same protection, the more frequent type counts, then the first.
        (("LOCATION", "ORGANIZATION", "ORGANIZATION"), "ORGANIZATION"),
        (("LOCATION", "ORGANIZATION"), "LOCATION"),
    ],
)
def test_value_with_several_types_is_repeated_with_the_one_that_needs_most_protection(
    recognized: tuple[str, ...], expected: str
) -> None:
    # Two further places, because the second one is found together with the first.
    text = " | ".join(["Weber"] * (len(recognized) + 2))
    starts = range(0, len(text), len("Weber | "))
    confirmed = tuple(
        Finding(entity_type, start, start + 5, 0.9, FindingSource.NER, text="Weber")
        for start, entity_type in zip(starts, recognized, strict=False)
    )

    result = DetectionPipeline(EmptyNer()).analyze(
        text, confirmed=confirmed, suspicion_enabled=False
    )

    assert result.confirmed == confirmed
    assert [(finding.start, finding.entity_type) for finding in result.suspicious] == [
        (start, expected) for start in starts[len(recognized) :]
    ]


@pytest.mark.parametrize(
    ("company", "person", "further"),
    [("Heß", "HESS", "Hess"), ("Max Reich", "MaxReich", "Max\nReich")],
)
def test_spellings_of_a_value_are_repeated_with_the_same_type(
    company: str, person: str, further: str
) -> None:
    text = f"Firma {company}; Frau {person}; an {further}"
    confirmed = _found(text, (company, "ORGANIZATION"), (person, "PERSON"))

    result = DetectionPipeline(EmptyNer()).analyze(
        text, confirmed=confirmed, suspicion_enabled=False
    )

    assert [(finding.text, finding.entity_type) for finding in result.suspicious] == [
        (further, "PERSON")
    ]


def test_duplicate_matcher_keeps_free_shorter_prefix_candidate() -> None:
    text = "AB|ABC|ABC"
    confirmed = (
        Finding("PERSON", 0, 2, 0.9, FindingSource.NER, text="AB"),
        Finding("PERSON", 3, 6, 0.9, FindingSource.NER, text="ABC"),
        Finding("PERSON", 9, 10, 0.9, FindingSource.NER, text="C"),
    )

    result = DetectionPipeline(EmptyNer()).analyze(
        text,
        confirmed=confirmed,
        suspicion_enabled=False,
    )

    assert [(finding.text, finding.start, finding.end) for finding in result.suspicious] == [
        ("AB", 7, 9)
    ]


def test_exact_repetition_remains_review_required_without_name_heuristic() -> None:
    text = "Registergericht: LG-Wels\nFooter: LG-Wels"

    result = DetectionPipeline(FirstLocationOnlyNer()).analyze(
        text,
        suspicion_enabled=False,
    )

    assert [(finding.entity_type, finding.detector) for finding in result.suspicious] == [
        ("LOCATION", "exact_duplicate")
    ]


def test_duplicate_review_misses_no_value_after_many_unique_seeds() -> None:
    values = [f"Wert-{index:04d}" for index in range(513)]
    text = " ".join((*values, values[-1]))
    confirmed: list[Finding] = []
    search_from = 0
    for value in values:
        start = text.index(value, search_from)
        confirmed.append(
            Finding(
                "PERSON",
                start,
                start + len(value),
                0.99,
                FindingSource.NER,
                text=value,
            )
        )
        search_from = start + len(value)

    result = DetectionPipeline(EmptyNer()).analyze(
        text,
        confirmed=confirmed,
        suspicion_enabled=False,
    )

    assert [(finding.text, finding.start) for finding in result.suspicious] == [
        (values[-1], text.rindex(values[-1]))
    ]


def test_duplicate_review_does_not_silently_cut_many_repetitions() -> None:
    value = "LG-Wels"
    occurrence_count = 2_050
    text = " ".join([value] * occurrence_count)
    confirmed = Finding(
        "LOCATION",
        0,
        len(value),
        0.73,
        FindingSource.NER,
        text=value,
    )

    result = DetectionPipeline(EmptyNer()).analyze(
        text,
        confirmed=(confirmed,),
        suspicion_enabled=False,
    )

    assert len(result.suspicious) == occurrence_count - 1
    assert result.suspicious[-1].start == text.rindex(value)


def test_duplicate_review_reports_capacity_limit_instead_of_silently_cutting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    value = "LG-Wels"
    text = " ".join([value] * 3)
    confirmed = Finding(
        "LOCATION",
        0,
        len(value),
        0.73,
        FindingSource.NER,
        text=value,
    )
    monkeypatch.setattr(detection_pipeline, "_MAX_DUPLICATE_CANDIDATES", 1)

    with pytest.raises(detection_pipeline.DuplicateReviewCapacityError):
        DetectionPipeline(EmptyNer()).analyze(
            text,
            confirmed=(confirmed,),
            suspicion_enabled=False,
        )


def test_duplicate_matcher_caches_no_values_and_aborts_cleanly_on_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class TimedOutMatcher:
        def finditer(self, text: str, **options: object) -> None:
            assert text == "LG-Wels und LG-Wels"
            assert options["overlapped"] is True
            raise TimeoutError

    def compile_without_cache(pattern: str, **options: object) -> TimedOutMatcher:
        assert pattern == r"\L<duplicate_values>"
        assert options["duplicate_values"] == ("LG-Wels",)
        assert options["cache_pattern"] is False
        return TimedOutMatcher()

    monkeypatch.setattr(detection_pipeline.regex, "compile", compile_without_cache)

    with pytest.raises(detection_pipeline.DuplicateReviewCapacityError):
        list(
            detection_pipeline._iter_exact_matches(
                "LG-Wels und LG-Wels",
                {"LG-Wels": "LOCATION"},
            )
        )


def test_business_terms_break_a_name_sequence() -> None:
    """\"Ihr Online Team\" is a phrase, \"Firma Hans Meier\" stays a name."""

    assert find_name_suspicions("Es bediente Sie: Ihr Online Team") == ()
    assert find_name_suspicions("Ihr Online Team\nTel: 0664 1234567") == ()
    assert [finding.text for finding in find_name_suspicions("Firma Hans Meier")] == ["Hans Meier"]


def test_custom_business_terms_replace_the_default_list() -> None:
    assert [finding.text for finding in find_name_suspicions("Hans Meier")] == ["Hans Meier"]
    assert find_name_suspicions("Hans Meier", business_terms=["Meier"]) == ()


@pytest.mark.parametrize(
    "text",
    ["Jedes Holz zeigt Merkmale.", "PER POSTVERSAND", "ZUSTELLUNG ONLINESHOP"],
)
def test_pronouns_and_shipping_phrases_are_not_suspicious(text: str) -> None:
    assert find_name_suspicions(text) == ()


def test_uppercase_terms_in_product_line_are_not_suspicious() -> None:
    assert find_name_suspicions("ANTHRAZIT,GESTE:METALL SCHWARZ") == ()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("MAX MUSTERMANN\nMUSTERGASSE 12/1/30", ["MAX MUSTERMANN"]),
        ("Lieferschein & Rechnung - MUSTERMANN MAX - 4QK2AB", ["MUSTERMANN MAX"]),
    ],
)
def test_name_in_uppercase_alone_remains_a_suspicion(text: str, expected: list[str]) -> None:
    assert [finding.text for finding in find_name_suspicions(text)] == expected


def _name_parts(text: str, name: str) -> list[tuple[int, str | None]]:
    class NameNer:
        def detect(self, text: str) -> tuple[Finding, ...]:
            start = text.index(name)
            return (Finding("PERSON", start, start + len(name), 0.99, FindingSource.NER, name),)

    result = DetectionPipeline(NameNer()).analyze(text)
    return [(finding.start, finding.text) for finding in result.suspicious]


@pytest.mark.parametrize(
    ("text", "part"),
    [
        ("Sofia Berger zieht um. Danach ruft Sofia an.", "Sofia"),
        ("Sofia Berger zieht um. Wir haben Sofias altes Konto.", "Sofia"),
        ("Sofia Berger zieht um. Wir haben BERGER erreicht.", "BERGER"),
    ],
)
def test_single_part_of_a_recognized_name_becomes_a_question(text: str, part: str) -> None:
    assert _name_parts(text, "Sofia Berger") == [(text.rindex(part), part)]


@pytest.mark.parametrize(
    "text",
    [
        "Frau Dr. Sofia Berger zieht um. Die Frau war bei Dr. Huber.",
        "Sofia Berger zieht um. Das liegt hinter den bergern.",
    ],
)
def test_titles_and_lowercase_words_are_no_name_parts(text: str) -> None:
    name = "Frau Dr. Sofia Berger" if text.startswith("Frau") else "Sofia Berger"
    assert _name_parts(text, name) == []
