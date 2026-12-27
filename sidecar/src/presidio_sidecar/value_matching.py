"""Which places count as repetitions of a masked value.

The repetition search, manual marks and the PDF residual-text check share these
rules. What the search leaves in the text on purpose, the check has to accept;
otherwise a document could no longer be saved.
"""

from __future__ import annotations

import re
import unicodedata
from enum import IntEnum
from typing import Final


class Repetition(IntEnum):
    """Where else a value is looked for, ordered from lenient to strict.

    Web addresses and user names run words together ("www.tischlereihuber.at"), so
    ``WORD`` and ``WORD_START`` go one step further there.
    """

    #: Only at its own place. The "S" left over from "Kronkraft S" says nothing
    #: about any other "S".
    NOWHERE = 0
    #: As a word or number of its own: "Ben", but not "haben" or "Benutzer".
    WORD = 1
    #: From the start of a word: "Ines" and "Inesweg", but not "eines".
    WORD_START = 2
    #: Also inside words and numbers, such as an IBAN glued to its label.
    ANYWHERE = 3


#: Up to this many letters or digits, ordinary words contain a value by chance:
#: "Jan" in "Januar", "LG" in "erfolgreich".
_SHORT: Final = 3
#: A birth date of only a year is also the year of anything else in the document.
_YEAR: Final = 4
#: Values of these types are words. All others are numbers or codes, which must
#: also be found where a space got lost.
_NAME_TYPES: Final = frozenset({"PERSON", "ORGANIZATION", "LOCATION"})

_LETTERS = re.compile(r"[^\W\d_]+")
# A house number like "7" is a complete value, unlike the digit in 17, A7,
# 7,50 or 2/7. Punctuation at the end of a sentence still ends the number.
_NUMBER_STARTS = re.compile(r"(?<!\w)(?<!\d[.,:/-])\d")
_NUMBER_ENDS = re.compile(r"(?<=\d)(?!\w)(?![.,:/-]\d)")
# Hyphen, soft hyphen or Unicode hyphen at the end of a line.
_HYPHENATED = re.compile(r"[^\W\d_][-\u00ad\u2010]\s+\Z")
# "@huber", "#teamhuber", "rechnung_huber", "Users\ahuber", "info(at)huber",
# "www.huber.at", "huber.jpg" or "/home/ahuber".
_ADDRESS = re.compile(r"[@#_\\]|[(\[]at[)\]]|[^\W_]\.(?:[a-z]{2}|[A-Z]{2})|/\S*/", flags=re.ASCII)
#: Characters before and after a value that can make it part of an address.
_ADDRESS_REACH: Final = 100


def repetition_rule(
    value: str,
    entity_type: str,
    *,
    marked: bool = False,
    rest: bool = False,
    only_here: bool = False,
) -> Repetition:
    """How a value of this type is looked for elsewhere in the document.

    ``marked``: the user selected it, so even a single character counts.
    ``rest``: only the remainder of a value whose other part was already found.
    ``only_here``: part of a value that says nothing on its own.
    """

    if only_here:
        return Repetition.NOWHERE

    characters = [char for char in unicodedata.normalize("NFKC", value) if char.isalnum()]
    if len(characters) < (1 if marked else 2) or (rest and _is_fragment(value)):
        return Repetition.NOWHERE
    if entity_type == "BIRTH_DATE" and len(characters) <= _YEAR:
        return Repetition.NOWHERE
    if len(characters) <= _SHORT:
        return Repetition.WORD
    if entity_type in _NAME_TYPES and all(char.isalpha() for char in characters):
        return Repetition.WORD_START
    return Repetition.ANYWHERE


def marked_rule(text: str, start: int, end: int, entity_type: str) -> Repetition:
    """The rule for a place that the user marked.

    Marking only part of a word or number asks for exactly that part, so it is
    looked for inside other words as well.
    """

    rule = repetition_rule(text[start:end], entity_type, marked=True)
    if rule is Repetition.NOWHERE or is_repetition(text, start, end, rule):
        return rule
    return Repetition.ANYWHERE


def is_repetition(text: str, start: int, end: int, rule: Repetition) -> bool:
    """Whether the value found at this place is meant there, according to the rule."""

    if rule is Repetition.WORD:
        return _is_word(text, start, end) or (
            end - start > 1
            and text[start:end].isalpha()
            and _starts_word(text, start)
            and _is_glued(text, start, end)
        )
    if rule is Repetition.WORD_START:
        # "Optiflow S" is not repeated in "Optiflow\nSehr geehrte Frau".
        cuts_word = _same_word(text, end) and not _same_word(text, end - 1)
        return not cuts_word and (_starts_word(text, start) or _is_glued(text, start, end))
    return rule is Repetition.ANYWHERE


def enclosing_word(text: str, start: int, end: int) -> tuple[int, int]:
    """The whole word at this place: "Klausel" for the "Klaus" in it.

    A genitive ("Hubers") and names in an address stay as they are.
    """

    left, right = _word_bounds(text, start, end)
    if _is_glued(text, start, end) or text[end:right] in ("s", "S"):
        return start, end
    return left, right


def _is_word(text: str, start: int, end: int) -> bool:
    if text[start].isdecimal():
        if not _NUMBER_STARTS.match(text, start):
            return False
    elif not _starts_word(text, start):
        return False
    if text[end - 1].isdecimal():
        return _NUMBER_ENDS.match(text, end) is not None
    if _same_word(text, end):
        # "Evas Konto". With two letters, the genitive would turn "da" into "das".
        return (
            sum(char.isalnum() for char in text[start:end]) == _SHORT
            and text[end] in "sS"
            and not _same_word(text, end + 1)
        )
    # "tim84" is a user name, but the "AA" in "1Z999AA101" is part of a code.
    return not (text[start - 1 : start].isdecimal() and text[end : end + 1].isdecimal())


def _is_glued(text: str, start: int, end: int) -> bool:
    """Whether the value is part of a web address, file name or user name."""

    left, right = start, end
    while left > max(0, start - _ADDRESS_REACH) and not text[left - 1].isspace():
        left -= 1
    while right < min(len(text), end + _ADDRESS_REACH) and not text[right].isspace():
        right += 1
    if _ADDRESS.search(text, left, right):
        return True
    left, right = _word_bounds(text, start, end)
    word = text[left:right]
    if not (word.islower() or word.isupper()) or text[left - 1 : left].isdecimal():
        return False
    # "maxhuber84", or "ahuber" with a shortened first name. A name of four letters
    # would be found by chance: "Eder" in "jeder".
    return text[right : right + 1].isdecimal() or (
        start - left == 1 and right == end and end - start > 4
    )


def _word_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    while _same_word(text, start):
        start -= 1
    while _same_word(text, end):
        end += 1
    return start, end


def _is_fragment(value: str) -> bool:
    """Whether a rest is too short to mean anything elsewhere ("S", "der", "& Co. KG")."""

    normalized = unicodedata.normalize("NFKC", value)
    return sum(char.isdigit() for char in normalized) <= _SHORT and all(
        len(word) <= _SHORT for word in _LETTERS.findall(normalized)
    )


def _starts_word(text: str, start: int) -> bool:
    if _same_word(text, start):
        return False
    # "Schrei-\nben" was one word before the line ended.
    return not (
        text[start].islower() and _HYPHENATED.search(text, max(0, start - 8), start) is not None
    )


def _same_word(text: str, index: int) -> bool:
    """Whether the letters on both sides of an offset belong to one word."""

    left = index
    while left > 0 and unicodedata.combining(text[left - 1]):
        left -= 1
    before, after = text[left - 1 : left], text[index : index + 1]
    # Scripts without upper and lower case, such as Chinese, may not separate
    # words at all.
    if before.lower() == before.upper() or after.lower() == after.upper():
        return False
    # "HerrHuber" and "GmbHHuber" are two words that lost their space.
    return not (after.isupper() and (before.islower() or text[index + 1 : index + 2].islower()))
