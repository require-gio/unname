"""Compare a text in a hidden part of a document with what the review shows.

Bookmarks of a PDF or color rules of a workbook repeat text of the document in places that the
review does not show, so nobody could check them for names. They only stay in the saved copy
if the document itself contains the same text, and then they are masked in the same way.
"""

from __future__ import annotations

import unicodedata
from bisect import bisect_right
from collections.abc import Iterable, Iterator
from functools import cached_property
from typing import NamedTuple

from .detection.pipeline import compact_value, iter_value_occurrences
from .value_matching import Repetition, is_repetition


class MaskedPlace(NamedTuple):
    """A masked place in the text of the review."""

    start: int
    end: int
    replacement: str = ""
    repetition: Repetition = Repetition.NOWHERE


class ReviewedText:
    """The text of a document as the review shows it, with its masked places."""

    def __init__(self, text: str = "", places: Iterable[MaskedPlace] = ()) -> None:
        self._text = text
        self._places: list[MaskedPlace] = []
        self._rules: dict[str, MaskedPlace] = {}
        for place in sorted(places):
            if place.repetition is not Repetition.NOWHERE:
                key = compact_value(text[place.start : place.end])
                known = self._rules.get(key, place)
                self._rules[key] = max(known, place, key=lambda item: item.repetition)
            if self._places and place.start < self._places[-1].end:
                # A drawn area can cover a finding as well, or only a part of it.
                last = self._places.pop()
                place = MaskedPlace(
                    last.start, max(last.end, place.end), last.replacement or place.replacement
                )
            self._places.append(place)
        self._ends = [place.end for place in self._places]
        self._values = {key: text[item.start : item.end] for key, item in self._rules.items()}
        self._replacements = sorted(
            {place.replacement for place in self._places if place.replacement},
            key=len,
            reverse=True,
        )

    def shown(self, text: str) -> str | None:
        """How the saved document shows this text, or None if it does not contain it.

        Only letters and digits count. A text without any says nothing and stays as it is.
        The result never contains a masked value.
        """

        said = [at for at, char in enumerate(text) if _letters(char)]
        if not said:
            return text
        found = False
        for start, end in self._occurrences("".join(map(_letters, text))):
            found, parts, cursor = True, [], start
            for place in self._places[bisect_right(self._ends, start) :]:
                if place.start >= end:
                    break
                parts += (self._text[cursor : place.start], place.replacement)
                cursor = place.end
            if parts:
                # Masked in one place and kept in another: when in doubt, mask.
                masked = "".join((*parts, self._text[cursor:end]))
                text = " ".join((text[: said[0]] + masked + text[said[-1] + 1 :]).split())
                break
        text = self._masked(text)
        return text if found and not self.has_masked_value(text) else None

    def has_masked_value(self, text: str) -> bool:
        """Whether a masked value can be read in this text, apart from the replacements."""

        return next(self._masked_values(text), None) is not None

    def _masked(self, text: str) -> str:
        """The text without the values that are masked in another place of the document."""

        parts, cursor = [], 0
        found = sorted(self._masked_values(text), key=lambda item: (item[0], -item[1]))
        for start, end, replacement in found:
            if start >= cursor:
                parts += (text[cursor:start], replacement)
            cursor = max(cursor, end)
        return "".join((*parts, text[cursor:]))

    def _masked_values(self, text: str) -> Iterator[tuple[int, int, str]]:
        for replacement in self._replacements:
            text = text.replace(replacement, "\0" * len(replacement))
        # The search is slow with many values, and most texts contain none of them.
        letters = compact_value(text)
        values = [value for key, value in self._values.items() if key in letters]
        for start, end, key in iter_value_occurrences(text, values):
            place = self._rules[key]
            if is_repetition(text, start, end, place.repetition):
                yield start, end, place.replacement

    def _occurrences(self, letters: str) -> Iterator[tuple[int, int]]:
        """Where the letters stand in the text as whole words."""

        text, (haystack, offsets) = self._text, self._index
        first = haystack.find(letters)
        while first >= 0:
            last = first + len(letters) - 1
            start, end = offsets[first], offsets[last] + 1
            if not (text[start - 1 : start].isalnum() or text[end : end + 1].isalnum()):
                yield start, end
            first = haystack.find(letters, first + 1)

    @cached_property
    def _index(self) -> tuple[str, list[int]]:
        """All letters and digits of the text, and the offset of each one."""

        letters = [(letter, at) for at, char in enumerate(self._text) for letter in _letters(char)]
        return "".join(letter for letter, _at in letters), [at for _letter, at in letters]


def _letters(char: str) -> str:
    """A character without its accents, so that it matches in every Unicode form."""

    if char.isascii():
        return char.lower() if char.isalnum() else ""
    decomposed = unicodedata.normalize("NFKD", char).casefold()
    return "".join(letter for letter in decomposed if letter.isalnum())


__all__ = ["MaskedPlace", "ReviewedText"]
