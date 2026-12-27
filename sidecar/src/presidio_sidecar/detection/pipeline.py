"""Composable plain-text pipeline for stages 2 and 3."""

from __future__ import annotations

import unicodedata
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import replace
from time import monotonic
from typing import Final

import regex

from ..catalog import CATEGORY_BY_ENTITY
from ..languages import DEFAULT_DOCUMENT_LANGUAGE
from ..value_matching import Repetition, is_repetition, repetition_rule
from .models import ONLY_HERE_DETECTOR, DetectionResult, Finding, FindingSource, LanguageSegment
from .ner import (
    EntityThresholds,
    NerAdapter,
    build_ner_adapter,
    detect_with_segments,
    filter_ner_findings,
)
from .spans import resolve_overlaps, trim_finding
from .suspicion import find_name_parts, find_name_suspicions
from .word_classes import TermCheck, WordClassTagger, language_lookup, without_non_names
from .wordlists import (
    LabelWords,
    load_business_terms,
    load_label_words,
    load_sentence_starters,
    normalize_term,
    normalize_terms,
)

#: A value that was recognized elsewhere in the document.
EXACT_DUPLICATE_DETECTOR = "exact_duplicate"
#: What another finding leaves uncovered of such a value: "S" where only
#: "Kronkraft" of "Kronkraft S" was recognized.
DUPLICATE_REST_DETECTOR = "duplicate_rest"
DUPLICATE_DETECTORS = frozenset({EXACT_DUPLICATE_DETECTOR, DUPLICATE_REST_DETECTOR})
_MAX_DUPLICATE_PATTERNS = 10_000
_MAX_DUPLICATE_PATTERN_CHARACTERS = 2_000_000
_MAX_DUPLICATE_PREFIX_DEPTH = 32
_MAX_DUPLICATE_CANDIDATES = 50_000
_MAX_DUPLICATE_PASSES = 32
_DUPLICATE_MATCH_TIMEOUT_SECONDS = 2.0


class DuplicateReviewCapacityError(RuntimeError):
    """Raise this error when too many skipped repetitions would exceed the capacity for
    position-accurate review.
    position-accurate review.
    """


class DetectionPipeline:
    """Enrich confirmed rule- and master-data hits with NER and suspicion.

    ``language`` selects the word lists for calls without language-specific
    lists. Model selection and paragraph languages follow the ``languages`` segments.

    ``word_classes`` checks NER persons and companies for their word class
    (``word_classes.py``): pronouns are dropped, common nouns only with the
    ``term_check`` of the second opinion. Without a tagger, everything remains as
    detected.
    """

    def __init__(
        self,
        ner: NerAdapter | None = None,
        *,
        thresholds: EntityThresholds | None = None,
        business_terms: Iterable[str] | None = None,
        sentence_starters: Iterable[str] | None = None,
        label_words: LabelWords | None = None,
        language: str = DEFAULT_DOCUMENT_LANGUAGE,
        word_classes: WordClassTagger | None = None,
    ) -> None:
        self.language = language
        self.word_classes = word_classes
        self.thresholds = thresholds or EntityThresholds()
        self.ner = ner or build_ner_adapter(thresholds=self.thresholds)
        self.business_terms = (
            load_business_terms(language=language)
            if business_terms is None
            else normalize_terms(business_terms)
        )
        self.sentence_starters = (
            load_sentence_starters(language=language)
            if sentence_starters is None
            else normalize_terms(sentence_starters)
        )
        self.label_words = load_label_words() if label_words is None else label_words

    def analyze(
        self,
        text: str,
        *,
        confirmed: Iterable[Finding] = (),
        progress: Callable[[str], None] | None = None,
        allowed_entities: Iterable[str] | None = None,
        thresholds: EntityThresholds | None = None,
        suspicion_enabled: bool = True,
        sentence_starters: Iterable[str] | None = None,
        on_resolved: Callable[[tuple[Finding, ...]], None] | None = None,
        languages: tuple[LanguageSegment, ...] = (),
        sentence_starters_by_language: Mapping[str, Iterable[str]] | None = None,
        business_terms: Iterable[str] | None = None,
        business_terms_by_language: Mapping[str, Iterable[str]] | None = None,
        language_thresholds: Mapping[str, EntityThresholds] | None = None,
        term_check: TermCheck | None = None,
        split: Callable[[Finding], Iterable[Finding]] | None = None,
    ) -> DetectionResult:
        """Runs NER, post-filtering, span resolution, and suspicion review.

        ``on_resolved`` receives the confirmed hits after NER, before
        suspicion review runs – for the UI's intermediate count ("found so far").

        Since Phase J: ``languages`` splits the text into document languages. The
        spaCy fallback uses the model for each segment's language, suspicion review
        uses the sentence starters for that language
        (``sentence_starters_by_language``), and ``language_thresholds`` calibrates
        NER thresholds per language. Business terms are also selected per segment
        from ``business_terms_by_language``.

        ``split`` ends what the model found at the cells of a table (``tables.py``).
        """

        allowed = (
            {entity.strip().upper() for entity in allowed_entities}
            if allowed_entities is not None
            else None
        )
        # Master data and rule values are exact values and may contain
        # relevant punctuation (``e.U.``, Secret-``!``). Only the
        # PhoneRecognizer sometimes cuts a single wrapper parenthesis;
        # we normalize this known edge case specifically.
        base_findings = tuple(
            candidate
            for finding in confirmed
            if (
                candidate := (
                    trim_finding(text, finding)
                    if (
                        finding.source == FindingSource.RULE
                        and finding.entity_type == "PHONE_NUMBER"
                    )
                    else finding
                )
            )
            is not None
            and (allowed is None or candidate.entity_type in allowed)
        )
        if progress is not None:
            progress("ner")
        active_thresholds = thresholds or self.thresholds
        calibrated = {
            language: value
            for language, value in (language_thresholds or {}).items()
            if any(segment.language == language for segment in languages)
        }
        candidate_thresholds = _lowest_thresholds(active_thresholds, calibrated.values())
        if languages:
            raw_ner_findings = detect_with_segments(
                self.ner,
                text,
                segments=languages,
                thresholds=candidate_thresholds,
            )
        else:
            detect_for_thresholds = getattr(self.ner, "detect_with_thresholds", None)
            raw_ner_findings = (
                detect_for_thresholds(text, candidate_thresholds)
                if callable(detect_for_thresholds)
                else self.ner.detect(text)
            )
        active_business_terms = (
            self.business_terms if business_terms is None else normalize_terms(business_terms)
        )
        terms_by_language = {
            code: normalize_terms(terms)
            for code, terms in (business_terms_by_language or {}).items()
        }
        grouped: dict[str | None, list[Finding]] = defaultdict(list)
        for finding in raw_ner_findings:
            grouped[_language_at(languages, finding.start)].append(finding)
        ner_findings = tuple(
            finding
            for code, candidates in grouped.items()
            for finding in filter_ner_findings(
                text,
                candidates,
                thresholds=candidate_thresholds,
                business_terms=terms_by_language.get(code, active_business_terms),
            )
        )
        if calibrated:
            ner_findings = tuple(
                finding
                for finding in ner_findings
                if finding.score
                >= calibrated.get(
                    _language_at(languages, finding.start), active_thresholds
                ).for_entity(finding.entity_type)
            )
        if allowed is not None:
            ner_findings = tuple(
                finding for finding in ner_findings if finding.entity_type in allowed
            )
        if split is not None:
            ner_findings = tuple(piece for finding in ner_findings for piece in split(finding))
        # Before the word classes and overlaps, so that a place in the next line can win there.
        ner_findings = tuple(
            _without_form_of_address(text, piece)
            for finding in ner_findings
            for piece in _person_per_line(text, finding)
        )
        if self.word_classes is not None:
            # Before overlap and repetition checking: A "Sie" dropped here
            # cannot trigger repetition questions later.
            ner_findings = without_non_names(
                text,
                ner_findings,
                self.word_classes,
                language_at=language_lookup(languages, self.language),
                term_check=term_check,
            )
        resolved = _with_repeated_birth_dates(
            text, resolve_overlaps((*base_findings, *ner_findings))
        )
        if on_resolved is not None:
            on_resolved(resolved)
        if progress is not None:
            progress("suspicion")
        default_starters = (
            sentence_starters if sentence_starters is not None else self.sentence_starters
        )
        if not suspicion_enabled:
            suspicious: tuple[Finding, ...] = ()
        elif languages and (sentence_starters_by_language or terms_by_language):
            suspicious = _suspicions_by_language(
                text,
                resolved,
                languages,
                sentence_starters_by_language or {},
                default_starters,
                active_business_terms,
                terms_by_language,
            )
        else:
            suspicious = find_name_suspicions(
                text,
                resolved,
                sentence_starters=default_starters,
                business_terms=active_business_terms,
            )
        # Forms consist mostly of capitalized words ("Verfügbarer Betrag"). A single
        # unknown word keeps the question, and with it every name next to a label.
        names: list[Finding] = []
        field_labels: list[Finding] = []
        for finding in suspicious:
            words = text[finding.start : finding.end].split()
            (field_labels if self.label_words.is_label(words) else names).append(finding)
        if suspicion_enabled:
            ordinary = (
                normalize_terms(default_starters)
                | active_business_terms
                | frozenset().union(*terms_by_language.values())
            )
            names.extend(
                find_name_parts(
                    text,
                    (finding for finding in resolved if finding.entity_type == "PERSON"),
                    (*resolved, *names),
                    is_ordinary=lambda word: (
                        normalize_term(word) in ordinary or self.label_words.knows(word)
                    ),
                )
            )
            names.sort(key=lambda finding: (finding.start, finding.end))
        # This position-accurate recall closure is not an optional
        # name heuristic: Even profiles without ``capitalized_bigram`` must
        # present a skipped occurrence of an already recognized value for
        # decision before export.
        suspicious = _with_exact_duplicate_suspicions(
            text,
            confirmed=resolved,
            suspicious=tuple(names),
            field_labels=tuple(field_labels),
        )
        return DetectionResult(confirmed=resolved, suspicious=suspicious, languages=languages)


def _person_per_line(text: str, finding: Finding) -> Iterator[Finding]:
    """Separates a name from what stands in the line below, such as the city of an address.

    One value for both would leave a gap in the copy, and restoring would put the city back
    behind the name. A name that is wrapped in running text stays in one piece.
    """

    start, end = finding.start, finding.end
    if finding.entity_type != "PERSON":
        yield finding
        return
    for line_break in regex.finditer(r"\s*[\r\n]\s*", text[start:end]):
        break_start, break_end = (
            finding.start + line_break.start(),
            finding.start + line_break.end(),
        )
        starts_line = not text[:start].rpartition("\n")[2].strip()
        next_line = regex.split(r"[\r\n]", text[break_end:], maxsplit=1)[0]
        ends_line = break_end + len(next_line.rstrip()) <= end
        if len(text[start:break_start].split()) > 1 and (starts_line or ends_line):
            yield replace(finding, start=start, end=break_start, text=text[start:break_start])
            start = break_end
    yield finding if start == finding.start else replace(finding, start=start, text=text[start:end])


FORM_OF_ADDRESS: Final = regex.compile(
    r"(?:(?:Herrn?|Frau|Familie|Mr|Mrs|Ms|Miss|Dr|Prof|Mag|Ing|Dipl)\b\.?[^\S\r\n]*(?:-[ ]?)?)+"
    r"(?=\p{Lu})"
)


def _without_form_of_address(text: str, finding: Finding) -> Finding:
    """Leaves "Herrn" and "Dr." in the sentence, whether or not the model includes them.

    Otherwise the same person gets two codes, and the sentence around the code is broken.
    """

    if finding.entity_type != "PERSON":
        return finding
    address = FORM_OF_ADDRESS.match(text, finding.start, finding.end)
    if address is None:
        return finding
    return replace(finding, start=address.end(), text=text[address.end() : finding.end])


def _with_repeated_birth_dates(text: str, findings: tuple[Finding, ...]) -> tuple[Finding, ...]:
    """Treat a date as a birth date if the document names it as one elsewhere.

    Without its label, the same day would stay readable as an ordinary date.
    """

    births = {
        compact_value(text[finding.start : finding.end])
        for finding in findings
        if finding.entity_type == "BIRTH_DATE"
    }
    if not births:
        return findings
    return tuple(
        replace(finding, entity_type="BIRTH_DATE")
        if finding.entity_type == "DATE_TIME"
        and compact_value(text[finding.start : finding.end]) in births
        else finding
        for finding in findings
    )


def _language_at(segments: tuple[LanguageSegment, ...], offset: int) -> str | None:
    for segment in segments:
        if segment.start <= offset < segment.end:
            return segment.language
    return segments[-1].language if segments else None


def _lowest_thresholds(
    base: EntityThresholds,
    calibrated: Iterable[EntityThresholds],
) -> EntityThresholds:
    """Candidate threshold: per type the lowest of all involved languages."""

    others = tuple(calibrated)
    if not others:
        return base
    entities = set(base.values).union(*(set(item.values) for item in others))
    return EntityThresholds(
        {entity: min(item.for_entity(entity) for item in (base, *others)) for entity in entities},
        default=min(item.default for item in (base, *others)),
    )


def _suspicions_by_language(
    text: str,
    resolved: tuple[Finding, ...],
    segments: tuple[LanguageSegment, ...],
    starters: Mapping[str, Iterable[str]],
    default_starters: Iterable[str],
    business_terms: Iterable[str],
    business_terms_by_language: Mapping[str, Iterable[str]],
) -> tuple[Finding, ...]:
    """Suspicion check per language segment with its sentence starters and terms.

    Segments end at line boundaries, and a suspicion never spans a
    line break; splitting therefore does not change the run.
    """

    found: list[Finding] = []
    defaults = tuple(default_starters)
    for segment in segments:
        piece = text[segment.start : segment.end]
        if not piece.strip():
            continue
        covered = tuple(
            Finding(
                entity_type=finding.entity_type,
                start=max(finding.start, segment.start) - segment.start,
                end=min(finding.end, segment.end) - segment.start,
                score=finding.score,
                source=finding.source,
                detector=finding.detector,
            )
            for finding in resolved
            if finding.start < segment.end and segment.start < finding.end
        )
        for finding in find_name_suspicions(
            piece,
            covered,
            sentence_starters=starters.get(segment.language, defaults),
            business_terms=business_terms_by_language.get(segment.language, business_terms),
        ):
            start = finding.start + segment.start
            end = finding.end + segment.start
            found.append(
                Finding(
                    entity_type=finding.entity_type,
                    start=start,
                    end=end,
                    score=finding.score,
                    source=finding.source,
                    text=text[start:end],
                    detector=finding.detector,
                )
            )
    return tuple(found)


def _with_exact_duplicate_suspicions(
    text: str,
    *,
    confirmed: tuple[Finding, ...],
    suspicious: tuple[Finding, ...],
    field_labels: tuple[Finding, ...] = (),
) -> tuple[Finding, ...]:
    # Partially covered repetitions can generate new partial values, such as a
    # surname. Their occurrences also need a review decision before export.
    for _ in range(_MAX_DUPLICATE_PASSES):
        expanded = _expand_duplicate_suspicions(
            text, confirmed=confirmed, suspicious=suspicious, field_labels=field_labels
        )
        if expanded == suspicious:
            return expanded
        suspicious = expanded
    raise DuplicateReviewCapacityError(
        "Die Wiederholungspruefung braucht zu viele Schritte fuer ein sicheres Review."
    )


def _expand_duplicate_suspicions(
    text: str,
    *,
    confirmed: tuple[Finding, ...],
    suspicious: tuple[Finding, ...],
    field_labels: tuple[Finding, ...],
) -> tuple[Finding, ...]:
    """Add repetitions skipped by the model to the explicit review.

    NER evaluates each occurrence in its context. This means the same
    clear text can be recognized on page one and skipped on page two.
    An already recognized string is a strong, document-internal
    signal. Missing exact occurrences are intentionally *not* auto-
    confirmed: As suspicions, they remain individually acceptable or
    rejectable. This preserves position-accurate review decisions
    even with identical values and prevents the PDF rest-text check
    from discovering the gap only after the review is completed.

    Which places count as the same value is up to ``value_matching``: "Ben" is
    not repeated in "haben", and the "S" left over from "Kronkraft S" is masked
    there, but not looked for anywhere else.

    ``field_labels`` are suspicions withdrawn before, in text order. If one
    contains a repetition, the whole label returns to review instead of being
    torn apart.
    """

    occupied = (*confirmed, *suspicious)
    if not occupied:
        return suspicious
    # "Heß" and "HESS" are the same value but differ in length.
    keys: dict[str, str] = {}
    seeds: dict[str, list[Finding]] = {}
    rules: dict[str, Repetition] = {}
    for seed in occupied:
        value = text[seed.start : seed.end]
        rule = repetition_rule(
            value,
            seed.entity_type,
            rest=seed.detector == DUPLICATE_REST_DETECTOR,
            only_here=seed.detector == ONLY_HERE_DETECTOR,
        )
        if value.strip() and rule is not Repetition.NOWHERE:
            key = keys[normalize_term(value)] = compact_value(value)
            seeds.setdefault(key, []).append(seed)
            rules[key] = max(rule, rules.get(key, rule))
    if not keys:
        return suspicious
    types = {key: _type_of_repetitions(found) for key, found in seeds.items()}
    patterns = {value: types[key] for value, key in keys.items()}

    occupied_intervals = _merged_intervals(occupied)
    occupied_starts = tuple(start for start, _end in occupied_intervals)
    # Masking "Huber" in "Huberhof" leaves "hof" as a word of its own.
    free_text = without_findings(text, occupied)
    label_starts = tuple(label.start for label in field_labels)
    returning: dict[int, Finding] = {}
    candidates: dict[tuple[int, int, str], Finding] = {}
    existing_duplicates = sum(item.detector in DUPLICATE_DETECTORS for item in suspicious)
    for start, end, value, entity_type in _iter_duplicate_matches(text, patterns):
        rule = rules.get(compact_value(value), Repetition.ANYWHERE)
        if not is_repetition(free_text, start, end, rule):
            continue
        # A shorter finding can only cover part of the repetition
        # (e.g. „Wien“ in „Firmensitz Wien“). The remaining free space also needs
        # a decision, otherwise the global PDF review fails on it.
        for left, right in _uncovered_intervals(
            start, end, intervals=occupied_intervals, starts=occupied_starts
        ):
            while left < right and text[left].isspace():
                left += 1
            while right > left and text[right - 1].isspace():
                right -= 1
            # A period that a shorter name leaves over is nothing to decide about.
            if not any(character.isalnum() for character in text[left:right]):
                continue
            nearest = bisect_left(label_starts, right) - 1
            if nearest >= 0 and field_labels[nearest].end > left:
                returning[nearest] = field_labels[nearest]
                continue
            whole = (left, right) == (start, end)
            place = (left, right, entity_type)
            # The rest of one value can be the whole of another.
            if whole or place not in candidates:
                candidates[place] = Finding(
                    entity_type=entity_type,
                    start=left,
                    end=right,
                    score=0.25,
                    source=FindingSource.SUSPICION,
                    text=text[left:right],
                    detector=EXACT_DUPLICATE_DETECTOR if whole else DUPLICATE_REST_DETECTOR,
                )
            if len(candidates) + existing_duplicates > _MAX_DUPLICATE_CANDIDATES:
                # Never truncate: all locations must go to review.
                raise DuplicateReviewCapacityError(
                    "Das Dokument enthaelt zu viele wiederholte Fundstellen fuer "
                    "ein positionsgenaues Review."
                )

    # Different recognized values can generate candidates for the
    # same previously free text area. Normal, deterministic span
    # resolution applies to these review hints as well.
    duplicates = _resolve_duplicate_overlaps(candidates.values())
    return tuple(
        sorted(
            (*suspicious, *returning.values(), *duplicates),
            key=lambda finding: (finding.start, finding.end),
        )
    )


def _type_of_repetitions(seeds: Iterable[Finding]) -> str:
    """The type for further places of a value that may have been recognized as several.

    The same name can be a person in a signature and a company in a list. Nothing at the
    new place tells which one is right, so the type that needs more protection wins: a
    name must not stay readable because it was once taken for a company. After that, the
    most frequent type counts, then the first.
    """

    counts = Counter(seed.entity_type for seed in sorted(seeds, key=lambda seed: seed.start))

    def rank(entity_type: str) -> tuple[int, int]:
        category = CATEGORY_BY_ENTITY.get(entity_type)
        return category.level if category is not None else 0, -counts[entity_type]

    return min(counts, key=rank)


def iter_value_occurrences(text: str, values: Iterable[str]) -> Iterator[tuple[int, int, str]]:
    """Every literal occurrence of the values in the text, also inside other words.

    Returns ``(start, end, key)``; values that differ only in whitespace share a key
    (``compact_value``). ``is_repetition`` tells which of them mean the value. Anyone
    who masks a value must mask all of those – otherwise export fails the
    residual-text check.
    """

    keys = {
        normalized: compact_value(normalized)
        for value in values
        if (normalized := normalize_term(value))
    }
    if not keys:
        return
    for start, end, _original, key in _iter_duplicate_matches(text, keys):
        yield start, end, key


def compact_value(value: str) -> str:
    """Key for a value used by ``iter_value_occurrences``."""

    return "".join(normalize_term(value).split())


def _iter_duplicate_matches(
    text: str, patterns: Mapping[str, str]
) -> Iterator[tuple[int, int, str, str]]:
    """Searches like the PDF residual text check, with offsets in the original text.

    NFKC and casefolding can change the length (ß → ss). Grapheme-based normalization
    therefore preserves the source span for each search character. Whitespace may be
    missing or appear between letters as in the export; only for such tolerant matches
    are word boundaries additionally enforced. Values that differ only in whitespace
    must share their entry in ``patterns``.
    """

    compact_patterns: dict[str, list[str]] = {}
    for value in patterns:
        compact_patterns.setdefault("".join(value.split()), []).append(value)
    entries = {compact: patterns[values[0]] for compact, values in compact_patterns.items()}
    characters: list[str] = []
    offsets: list[tuple[int, int]] = []
    for cluster in regex.finditer(r"\X", text):
        for character in unicodedata.normalize("NFKC", cluster.group()).casefold():
            if not character.isspace():
                characters.append(character)
                offsets.append(cluster.span())
    compact_text = "".join(characters)
    for start, end, value, entity_type in _iter_exact_matches(compact_text, entries):
        left, right = offsets[start][0], offsets[end - 1][1]
        original = text[left:right]
        direct = normalize_term(original) in compact_patterns[value]
        if not direct and (
            (
                value[0].isalnum()
                and start > 0
                and compact_text[start - 1].isalnum()
                and offsets[start - 1][1] == left
            )
            or (
                value[-1].isalnum()
                and end < len(offsets)
                and compact_text[end].isalnum()
                and offsets[end][0] == right
            )
        ):
            continue
        yield left, right, original, entity_type


def without_findings(text: str, findings: Iterable[Finding]) -> str:
    """The text with NUL characters instead of the findings, so that offsets stay valid."""

    pieces: list[str] = []
    cursor = 0
    for start, end in _merged_intervals(findings):
        pieces.extend((text[cursor:start], "\0" * (end - start)))
        cursor = end
    return "".join((*pieces, text[cursor:]))


def _uncovered_intervals(
    start: int,
    end: int,
    *,
    intervals: tuple[tuple[int, int], ...],
    starts: tuple[int, ...],
) -> Iterator[tuple[int, int]]:
    index = max(0, bisect_left(starts, start) - 1)
    cursor = start
    while index < len(intervals) and intervals[index][0] < end:
        left, right = intervals[index]
        if left > cursor:
            yield cursor, min(left, end)
        cursor = max(cursor, right)
        if cursor >= end:
            return
        index += 1
    if cursor < end:
        yield cursor, end


def _iter_exact_matches(
    text: str,
    patterns: Mapping[str, str],
) -> Iterator[tuple[int, int, str, str]]:
    """Finds many literal patterns with a shared set matcher."""

    if (
        len(patterns) > _MAX_DUPLICATE_PATTERNS
        or sum(len(value) for value in patterns) > _MAX_DUPLICATE_PATTERN_CHARACTERS
    ):
        raise DuplicateReviewCapacityError(
            "Das Dokument enthaelt zu viele unterschiedliche Fundstellen fuer "
            "die Wiederholungspruefung."
        )

    groups = _prefix_free_pattern_groups(patterns)
    if len(groups) > _MAX_DUPLICATE_PREFIX_DEPTH:
        raise DuplicateReviewCapacityError(
            "Die Fundstellen sind zu tief ineinander verschachtelt fuer die Wiederholungspruefung."
        )

    # Named lists yield only the longest value per start position. Therefore,
    # prefix-free groups run separately: ``AB`` remains visible even if ``ABC`` at the
    # same position cuts a occupied box. The shared time frame prevents pathological
    # literal sets from freezing the analysis worker. ``cache_pattern=False`` is a data
    # protection requirement: detected plaintext values must not enter the global regex
    # cache of the long-lived sidecar.
    deadline = monotonic() + _DUPLICATE_MATCH_TIMEOUT_SECONDS
    try:
        for group in groups:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            matcher = regex.compile(
                r"\L<duplicate_values>",
                duplicate_values=group,
                cache_pattern=False,
            )
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            for match in matcher.finditer(
                text,
                overlapped=True,
                timeout=remaining,
            ):
                if monotonic() >= deadline:
                    raise TimeoutError
                value = match.group()
                start, end = match.span()
                yield start, end, value, patterns[value]
    except TimeoutError as error:
        raise DuplicateReviewCapacityError(
            "Die Wiederholungspruefung hat ihr sicheres Zeitlimit erreicht."
        ) from error


def _prefix_free_pattern_groups(patterns: Mapping[str, str]) -> tuple[tuple[str, ...], ...]:
    """Colors literal values by prefix depth into prefix-free sets."""

    groups: list[list[str]] = []
    prefix_stack: list[str] = []
    for value in sorted(patterns):
        while prefix_stack and not value.startswith(prefix_stack[-1]):
            prefix_stack.pop()
        depth = len(prefix_stack)
        if depth == len(groups):
            groups.append([])
        groups[depth].append(value)
        prefix_stack.append(value)
    return tuple(tuple(group) for group in groups)


def _resolve_duplicate_overlaps(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    """Preserves normal greedy semantics without their quadratic scan.

    All duplicate candidates have the same score. Like ``resolve_overlaps``, the longer
    span wins, then the earlier one. A Fenwick tree already marks occupied atomic text
    segments; queries and insertions thus remain limited even with tens of thousands of
    repetitions.
    """

    candidates = tuple(findings)
    if len(candidates) < 2:
        return candidates
    ranked = sorted(
        candidates,
        key=lambda finding: (
            -finding.score,
            -finding.length,
            finding.start,
            finding.end,
            finding.entity_type,
        ),
    )
    coordinates = sorted(
        {offset for finding in candidates for offset in (finding.start, finding.end)}
    )
    coordinate_index = {offset: index for index, offset in enumerate(coordinates)}
    tree = [0] * (len(coordinates) + 1)

    def add(segment: int) -> None:
        index = segment + 1
        while index < len(tree):
            tree[index] += 1
            index += index & -index

    def prefix_sum(segment_count: int) -> int:
        total = 0
        index = segment_count
        while index > 0:
            total += tree[index]
            index -= index & -index
        return total

    selected: list[Finding] = []
    for candidate in ranked:
        left = coordinate_index[candidate.start]
        right = coordinate_index[candidate.end]
        if prefix_sum(right) != prefix_sum(left):
            continue
        selected.append(candidate)
        # Selected spans never overlap each other. Therefore, each atomic segment is
        # inserted at most once over the entire run.
        for segment in range(left, right):
            add(segment)
    return tuple(sorted(selected, key=lambda finding: (finding.start, finding.end)))


def _merged_intervals(findings: Iterable[Finding]) -> tuple[tuple[int, int], ...]:
    merged: list[tuple[int, int]] = []
    for finding in sorted(findings, key=lambda item: (item.start, item.end)):
        if merged and finding.start < merged[-1][1]:
            previous_start, previous_end = merged[-1]
            merged[-1] = previous_start, max(previous_end, finding.end)
        else:
            merged.append((finding.start, finding.end))
    return tuple(merged)
