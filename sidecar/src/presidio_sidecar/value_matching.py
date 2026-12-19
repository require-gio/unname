"""Value boundaries shared by manual repetition and PDF verification."""

import re

# A house number like "7" is a complete value, unlike the digit in 17, A7,
# 7,50 or 2/7. Punctuation at the end of a sentence still ends the number.
_STANDALONE_DIGIT = re.compile(r"(?<!\w)(?<!\d[.,:/-])\d(?!\w)(?![.,:/-]\d)")


def is_standalone_digit(text: str, start: int, end: int) -> bool:
    return end == start + 1 and _STANDALONE_DIGIT.match(text, start) is not None


def count_standalone_digit(text: str, digit: str) -> int:
    return sum(match.group() == digit for match in _STANDALONE_DIGIT.finditer(text))
