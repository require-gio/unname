"""Language-specific post-filter wordlists from the central language package registry.

The UTF-8 files are the sole source of words. New languages need neither
conditional logic nor a second copy of their lists in Python.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from ..languages import DEFAULT_DOCUMENT_LANGUAGE, pack, packs
from ..resources import wordlists_directory

#: An ending is either the whole word or has at least this many letters before
#: it. "Rathgeber" would be four letters and "-geber", so the lists name those
#: compounds one by one.
_MIN_LETTERS_BEFORE_ENDING = 4


@dataclass(frozen=True, slots=True)
class LanguageWordlists:
    language: str
    business_terms: frozenset[str]
    sentence_starters: frozenset[str]


@dataclass(frozen=True, slots=True)
class LabelWords:
    """Vocabulary of field labels and headings (``stopwords/*_label_words.txt``).

    Both mappings say whether an entry can end a label. "Nummer" can;
    "Versicherung" and "Services" cannot, because company names end that way.
    """

    words: Mapping[str, bool]
    endings: Mapping[str, bool]

    def is_label(self, words: Iterable[str]) -> bool:
        """Every word is known, and the last one can end a label.

        One unknown word is enough for a no: it may be the name next to the
        label ("Karteninhaber Maier").
        """

        roles = [self._can_end_label(word) for word in words]
        return bool(roles) and None not in roles and roles[-1] is True

    def knows(self, word: str) -> bool:
        """The word is in the vocabulary, no matter where in a label."""

        return self._can_end_label(word) is not None

    def _can_end_label(self, word: str) -> bool | None:
        """``None`` means that the word is unknown."""

        term = normalize_term(word).replace("’", "'").removesuffix("'s")
        if "-" not in term or term in self.words:
            return self._lookup(term)
        # "Karten-Hotline": every part has to be known, the last one decides.
        # An ending must not swallow the name before it ("Maier-Nummer"). Single
        # letters ("E-Mail-Adresse") carry no name.
        parts = [self._lookup(part) for part in term.split("-") if len(part) > 1]
        return parts[-1] if parts and None not in parts else None

    def _lookup(self, term: str) -> bool | None:
        if term in self.words:
            return self.words[term]
        # The first hit is the longest ending: "-versicherung" before "-sicherung".
        for start in (0, *range(_MIN_LETTERS_BEFORE_ENDING, len(term))):
            if term[start:] in self.endings:
                return self.endings[term[start:]]
        return None


def normalize_term(value: str) -> str:
    """Normalize: NFKC, collapse whitespace, case-fold in a language-neutral way."""

    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def normalize_terms(values: Iterable[str]) -> frozenset[str]:
    return frozenset(normalized for value in values if (normalized := normalize_term(value)))


def load_wordlist(path: Path, *, fallback: Iterable[str] | None = None) -> frozenset[str]:
    """Reads UTF-8; missing files are an error without an explicit fallback.

    Blank lines and comments are ignored. An existing empty file remains
    intentionally empty and is not replaced by defaults.
    """

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        if fallback is None:
            raise
        return normalize_terms(fallback)
    return normalize_terms(
        line for line in lines if line.strip() and not line.lstrip().startswith("#")
    )


def _load_override(path: Path | None, default: Path) -> frozenset[str]:
    if path is not None:
        try:
            return load_wordlist(path)
        except FileNotFoundError:
            pass
    return load_wordlist(default)


def load_business_terms(
    path: Path | None = None, *, language: str = DEFAULT_DOCUMENT_LANGUAGE
) -> frozenset[str]:
    """Business terms of the language; optionally replaced by a dedicated file."""

    selected = pack(language)
    return _load_override(path, wordlists_directory() / selected.business_terms_file)


def load_sentence_starters(
    path: Path | None = None, *, language: str = DEFAULT_DOCUMENT_LANGUAGE
) -> frozenset[str]:
    """Sentence starters for the language; fall back to the default language file if missing."""

    selected = pack(language)
    return _load_override(path, wordlists_directory() / selected.sentence_starters_file)


def parse_label_words(lines: Iterable[str]) -> LabelWords:
    """Read the notation explained at the top of ``stopwords/de_label_words.txt``."""

    words: dict[str, bool] = {}
    endings: dict[str, bool] = {}
    for line in lines:
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        can_end_label = not entry.startswith("+")
        entry = entry.removeprefix("+")
        target = endings if entry.startswith("-") else words
        stem, _, suffixes = entry.removeprefix("-").partition("/")
        for suffix in ("", *suffixes.split(",")):
            term = normalize_term(stem + suffix)
            # If two lists disagree, the one that keeps more suspicions wins.
            target[term] = can_end_label and target.get(term, True)
    return LabelWords(words=words, endings=endings)


def load_label_words() -> LabelWords:
    """The label words of all languages together.

    The other lists follow the language of the paragraph. Forms do not: they
    put two languages side by side ("Kontonummer / Account Number").
    """

    directory = wordlists_directory()
    return parse_label_words(
        line
        for language in packs()
        for line in (directory / language.label_words_file).read_text(encoding="utf-8").splitlines()
    )


def load_language_wordlists(language: str = DEFAULT_DOCUMENT_LANGUAGE) -> LanguageWordlists:
    """Both wordlists of a registered language package."""

    return LanguageWordlists(
        language=language,
        business_terms=load_business_terms(language=language),
        sentence_starters=load_sentence_starters(language=language),
    )
