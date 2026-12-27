"""Invented values for numbers, IDs, network addresses, credentials and dates.

A person's name in an account number or date field misleads the reader and any
language model working on the text. These values keep the shape of the original.

Restoring searches a reply for the invented value, so every value must be
distinctive: short numbers are lengthened, otherwise an invented "829" would also
match an amount. Payment details are deliberately invalid, because a random but
valid IBAN or card number could belong to a stranger.

Dates cannot be made distinctive that way. They land some years off instead, since
the real dates of a document lie close together, and ``restore.py`` resolves them
only for the entry they come from.
"""

from __future__ import annotations

import ipaddress
import re
from random import Random
from typing import Final

import phonenumbers
from faker import Faker
from faker.providers.address.de_AT import Provider as AustrianPlaces
from faker.providers.address.de_DE import Provider as GermanPlaces

from .languages import AT_LOCALE, PACKS, US_LOCALE
from .us_recognizers import uses_us_format

#: Characters that must be random for a value to be distinctive in a reply.
MIN_RANDOM_CHARACTERS: Final = 6
_CREDENTIAL_LENGTH: Final = 20

#: No zero: it would look odd at the start of a number, and "00" marks invented IBANs.
_DIGITS: Final = "123456789"
#: No vowels, so that no real words appear by chance.
_LETTERS: Final = "BCDFGHJKLMNPQRSTVWXZ"

#: Shape would reveal how a password is built, so these get a fixed form.
_CREDENTIALS: Final = frozenset({"SECRET", "API_KEY", "ACCESS_TOKEN", "PASSWORD"})
#: Words, not numbers, even when they contain digits.
_WORDS: Final = frozenset({"NRP", "JOB_TITLE", "PROFESSION"})

#: Both get an invented date, which can look like a real one elsewhere.
DATE_TYPES: Final = frozenset({"DATE_TIME", "BIRTH_DATE"})

#: Groups are kept: they name the country or register, not the person. A pattern must
#: match the number format, so that a manually marked name never stays readable.
_KEPT_PARTS: Final = {
    "IBAN_CODE": re.compile(r"([A-Z]{2}) ?(?P<check>\d{2})[ A-Z0-9]+", re.IGNORECASE),
    "BIC": re.compile(r"[A-Z0-9]{4}([A-Z]{2})[A-Z0-9]{2}(?:(XXX)|[A-Z0-9]{3})?", re.IGNORECASE),
    "DE_VAT_ID": re.compile(r"(DE)[ .\-]?\d[\d .\-]*", re.IGNORECASE),
    "AT_UID": re.compile(r"(AT[ .\-]?U)[ .\-]?\d[\d .\-]*", re.IGNORECASE),
    "DE_HANDELSREGISTER": re.compile(r"(HR[AB]) ?\d+", re.IGNORECASE),
    "AT_FIRMENBUCH": re.compile(r"(FN)[ .\-]?\d+[ .\-]?[A-Z]", re.IGNORECASE),
}


def invented_number(entity_type: str, value: str, random: Random) -> str | None:
    """Invented counterpart of ``value``, or ``None`` if the type is not number-like."""

    value = " ".join(value.split())
    if entity_type in _WORDS:
        return None
    if entity_type in _CREDENTIALS:
        alphabet = _LETTERS + _LETTERS.lower() + _DIGITS
        return "".join(random.choice(alphabet) for _ in range(_CREDENTIAL_LENGTH))
    if entity_type == "IP_ADDRESS":
        return _ip_address(value, random)
    if entity_type == "URL":
        path = "".join(random.choice(_LETTERS.lower() + _DIGITS) for _ in range(8))
        return f"https://example.com/{path}"
    if entity_type == "US_ZIP" and re.fullmatch(r"[0-9]{5}", value):
        # A ZIP+4 stays recognizable while providing enough digits for restore.
        value += "-0000"
    if entity_type not in _KEPT_PARTS and not any(character.isdigit() for character in value):
        return None
    invented = _same_shape(entity_type, value, random)
    # An invented routing number must fail the ABA checksum even if the
    # source itself was marked manually. The last digit has weight one.
    if entity_type == "ABA_ROUTING_NUMBER":
        digits = [int(c) for c in invented if c.isdigit()]
        if (
            len(digits) == 9
            and sum(n * w for n, w in zip(digits, (3, 7, 1) * 3, strict=True)) % 10 == 0
        ):
            return invented[:-1] + str((digits[-1] + 1) % 10)
    if entity_type in {"US_SSN", "US_ITIN", "US_TIN", "US_EIN"} and invented[0].isdigit():
        # Keep punctuation but never issue a plausible personal tax number.
        return "00" + invented[2:] if entity_type == "US_EIN" else "000" + invented[3:]
    return _without_valid_luhn(invented) if entity_type == "CREDIT_CARD" else invented


def _same_shape(entity_type: str, value: str, random: Random) -> str:
    pattern = _KEPT_PARTS.get(entity_type)
    match = pattern.fullmatch(value) if pattern is not None else None
    kept: set[int] = set()
    check: range = range(0)
    if match is not None:
        for group in range(1, match.re.groups + 1):
            kept.update(range(*match.span(group)))
        if "check" in match.re.groupindex:
            # ISO 7064 never yields "00", so no such IBAN can exist.
            check = range(*match.span("check"))

    characters: list[str] = []
    random_count = 0
    after_last_digit = 0
    for index, character in enumerate(value):
        if index in check:
            character = "0"
        elif index in kept:
            pass
        elif character.isdigit():
            character = random.choice(_DIGITS)
            random_count += 1
            after_last_digit = index + 1
        elif character.isalpha():
            letter = random.choice(_LETTERS)
            character = letter.lower() if character.islower() else letter
            random_count += 1
        characters.append(character)
    missing = max(0, MIN_RANDOM_CHARACTERS - random_count)
    position = after_last_digit or len(characters)
    characters[position:position] = [random.choice(_DIGITS) for _ in range(missing)]
    return "".join(characters)


def _ip_address(value: str, random: Random) -> str:
    """Address from a range that is reserved for tests and never assigned to a device."""

    try:
        version = ipaddress.ip_address(value).version
    except ValueError:
        version = 6 if value.count(":") > 1 else 4
    if version == 6:
        return "2001:db8::" + ":".join(f"{random.randrange(0x1000, 0x10000):x}" for _ in range(3))
    return f"198.{random.choice((18, 19))}.{random.randrange(1, 255)}.{random.randrange(1, 255)}"


def _without_valid_luhn(value: str) -> str:
    positions = [index for index, character in enumerate(value) if character.isdigit()]
    total = 0
    for place, index in enumerate(reversed(positions)):
        digit = int(value[index]) * (2 if place % 2 else 1)
        total += digit - 9 if digit > 9 else digit
    if not positions or total % 10:
        return value
    # The last digit counts once, so any other digit breaks the checksum.
    last = positions[-1]
    return value[:last] + str(int(value[last]) % 9 + 1) + value[last + 1 :]


# -- Dates ---------------------------------------------------------------------

_YEARS_OFF: Final = (3, 10)
#: Only for a marked text without a recognizable year ("Ostern").
_REFERENCE_YEAR: Final = 2020
#: Every month has these days.
_LAST_DAY: Final = 28

_YEAR_FIRST = re.compile(
    r"(?P<year>\d{4})(?P<s1>[-/])(?P<month>\d{1,2})(?P<s2>[-/])(?P<day>\d{1,2})"
    r"(?:T\d{2}:\d{2}(?P<seconds>:\d{2})?(?P<fraction>\.\d+)?(?P<zone>Z|[+-]\d{2}:\d{2})?)?"
)
_YEAR_LAST = re.compile(
    r"(?P<first>\d{1,2})(?P<s1>[./-] ?)(?P<second>\d{1,2})(?P<s2>[./-] ?)(?P<year>\d{4}|\d{2})"
)
_MONTH_AND_YEAR = re.compile(r"(?P<month>\d{1,2})(?P<s1>[./-])(?P<year>\d{4}|\d{2})")
_WORD = r"(?P<name>[^\W\d_]+)"
_DAY_AND_NAME = re.compile(
    rf"(?P<day>\d{{1,2}})(?P<ordinal>st|nd|rd|th)?(?P<s1>\.? (?:of )?|\.|-){_WORD}"
    r"(?:(?P<s2>\.?,? |-)(?P<year>\d{4}|\d{2}))?(?P<end>\.?)"
)
_NAME_AND_DAY = re.compile(
    rf"{_WORD}(?P<s1>\.? )(?P<day>\d{{1,2}})(?P<ordinal>st|nd|rd|th)?(?P<s2>,? )(?P<year>\d{{4}})"
)
_NAME_AND_YEAR = re.compile(rf"{_WORD}(?P<s1>\.? |-)(?P<year>\d{{4}}|\d{{2}})")


def invented_date(value: str, random: Random, *, attempt: int = 0, language: str = "de") -> str:
    """Invented date in the format of ``value``; a full date if the format is unknown.

    ``attempt`` widens the range of years, so that a vault with many dates never
    runs out of free ones.
    """

    value = " ".join(value.split())
    nearest, furthest = _YEARS_OFF
    years_off = random.choice((-1, 1)) * random.randint(nearest, furthest + attempt)
    day, month = random.randint(1, _LAST_DAY), random.randint(1, 12)

    def year(original: str) -> str:
        if len(original) == 2:
            return f"{(int(original) + years_off) % 100:02d}"
        return f"{min(max(int(original) + years_off, 1), 9999):04d}"

    if match := _YEAR_FIRST.fullmatch(value):
        width = _width(match["month"], match["day"])
        date = f"{year(match['year'])}{match['s1']}{month:0{width}d}{match['s2']}{day:0{width}d}"
        return date + _time(match, random) if "T" in value else date
    if match := _YEAR_LAST.fullmatch(value):
        first, second = _day_month_order(match, day, month, random)
        width = _width(match["first"], match["second"])
        return f"{first:0{width}d}{match['s1']}{second:0{width}d}{match['s2']}{year(match['year'])}"
    if match := _MONTH_AND_YEAR.fullmatch(value):
        return f"{month:0{_width(match['month'])}d}{match['s1']}{year(match['year'])}"
    for pattern in (_DAY_AND_NAME, _NAME_AND_DAY, _NAME_AND_YEAR):
        match = pattern.fullmatch(value)
        name = _month_name(match["name"], "-" in value, random, language) if match else None
        if match is None or name is None:
            continue
        shown = f"{day:0{2 if match.groupdict().get('day', '').startswith('0') else 1}d}"
        if match.groupdict().get("ordinal"):
            shown += _ordinal(day)
        if pattern is _DAY_AND_NAME:
            tail = f"{match['s2']}{year(match['year'])}" if match["year"] else ""
            return f"{shown}{match['s1']}{name}{tail}{match['end']}"
        if pattern is _NAME_AND_DAY:
            return f"{name}{match['s1']}{shown}{match['s2']}{year(match['year'])}"
        return f"{name}{match['s1']}{year(match['year'])}"

    known = re.search(r"(?<!\d)(?:19|20)\d{2}(?!\d)", value)
    full, _ = _month_names(language)
    written = f"{day}. {full[month]}" if language == "de" else f"{day} {full[month]}"
    return f"{written} {year(known.group() if known else str(_REFERENCE_YEAR))}"


def _width(*parts: str) -> int:
    return 2 if all(len(part) == 2 for part in parts) else 1


def _day_month_order(match: re.Match[str], day: int, month: int, random: Random) -> tuple[int, int]:
    """Keep the order the original reveals: 25/12 stays day first, 12/25 month first."""

    if match["s1"].startswith("."):
        return day, month
    if int(match["first"]) > 12:
        return random.randint(13, _LAST_DAY), month
    if int(match["second"]) > 12:
        return month, random.randint(13, _LAST_DAY)
    # Readable either way, like the original.
    return random.randint(1, 12), month


def _time(match: re.Match[str], random: Random) -> str:
    time = f"T{random.randrange(24):02d}:{random.randrange(60):02d}"
    if match["seconds"]:
        time += f":{random.randrange(60):02d}"
    if match["fraction"]:
        time += "." + "".join(random.choice(_DIGITS) for _ in match["fraction"][1:])
    return time + (match["zone"] or "")


def _ordinal(day: int) -> str:
    return "th" if 11 <= day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")


def _month_names(language: str) -> tuple[dict[int, str], dict[int, str]]:
    """Full and three-letter month names; the packs list the full name first."""

    full: dict[int, str] = {}
    short: dict[int, str] = {}
    for name, month in PACKS.get(language, PACKS["de"]).months.items():
        shown = name[:1].upper() + name[1:]
        full.setdefault(month, shown)
        if len(name) == 3:
            short.setdefault(month, shown)
    return full, short


def _month_name(original: str, hyphenated: bool, random: Random, language: str) -> str | None:
    """Another month in the language and style of ``original``; ``None`` if it is no month."""

    folded = original.casefold()
    # "April" and "August" are the same in both languages: the paragraph decides.
    for code in dict.fromkeys((language, *PACKS)):
        month = PACKS[code].months.get(folded) if code in PACKS else None
        if month is None:
            continue
        full, short = _month_names(code)
        if hyphenated or (len(folded) <= 4 and folded != full[month].casefold()):
            # May has no short form and would look odd with the period of "Dez.".
            name = random.choice([short[m] for m in sorted(short) if short[m] != full[m]])
        else:
            name = full[random.randint(1, 12)]
        if original.isupper():
            return name.upper()
        return name.lower() if original.islower() else name
    return None


def surrogate_locale(entity_type: str, value: str, language: str) -> str:
    """Where an invented value comes from.

    An address, a place or a phone number shows its country. Only if it does not, and for
    names, the language of the document decides.
    """

    if uses_us_format(entity_type, value):
        return US_LOCALE
    default = PACKS.get(language, PACKS["de"]).faker_locale
    german = PACKS["de"].faker_locale
    if entity_type == "PHONE_NUMBER":
        return _phone_locale(value) or default
    if entity_type in {"ADDRESS", "STREET_ADDRESS", "LOCATION", "DE_PLZ"}:
        if match := _POSTAL_CODE.search(value):
            return AT_LOCALE if len(match["code"]) == 4 else german
        words = value.casefold()
        for locale, cities in ((AT_LOCALE, _AT_CITIES), (german, _DE_CITIES)):
            if any(words == city or words.endswith((f" {city}", f",{city}")) for city in cities):
                return locale
        if default != german and _GERMAN_STREET.search(value):
            return german
    return default


def invented_address(value: str, locale: str, fake: Faker) -> str:
    """An address of the same extent: a table has the street, postcode and town in cells.

    With a full address in each of them, the columns would no longer make sense.
    """

    value = " ".join(value.split())
    if _POSTAL_CODE.fullmatch(value) and locale != US_LOCALE:
        # The country makes the code distinctive: a bare "90404" could also be an amount.
        return f"{'A' if locale == AT_LOCALE else 'D'}-{fake.postcode()}"
    if not any(character.isalpha() for character in value) or _HOUSE_NUMBER.fullmatch(value):
        return invented_number("CUSTOMER_NUMBER", value, fake.random) or fake.building_number()
    if not any(character.isdigit() for character in value):
        return fake.street_name() if _STREET_NAME.search(value) else fake.city()
    if "," not in value and not _POSTAL_CODE.search(value):
        return fake.street_address().replace("\n", ", ")
    return fake.address().replace("\n", ", ")


_HOUSE_NUMBER = re.compile(r"\d{1,4}\s?[a-z]?", re.IGNORECASE)
_STREET_NAME = re.compile(
    r"(?:stra(?:ß|ss)e|str\.?|gasse|weg|platz|allee|ufer|ring|damm)$", re.IGNORECASE
)
#: "1040 Wien" or "80331 München", and the code alone.
_POSTAL_CODE = re.compile(
    r"(?<![\w-])(?:(?:A|D|AT|DE)-)?(?P<code>\d{4,5})(?:\s+[A-ZÄÖÜ][a-zäöüß]|\s*$)"
)
_GERMAN_STREET = re.compile(
    r"(?:stra(?:ß|ss)e|str\.|gasse|weg|platz|allee|ufer)\s+\d", re.IGNORECASE
)
_AT_CITIES = frozenset(city.casefold() for city in (*AustrianPlaces.cities, "Wien", "Vienna"))
_DE_CITIES = frozenset(city.casefold() for city in (*GermanPlaces.cities, "Munich", "Cologne"))


def likely_type(value: str) -> str | None:
    """What a marked text most likely is, as long as its form alone shows it."""

    words = value.casefold().strip()
    if words in _AT_CITIES or words in _DE_CITIES:
        return "LOCATION"
    letters_and_digits = [character for character in value if character.isalnum()]
    digits = sum(character.isdigit() for character in letters_and_digits)
    if digits and digits * 2 >= len(letters_and_digits):
        return "CUSTOMER_NUMBER"
    return None


def _phone_locale(value: str) -> str | None:
    locales = {"AT": AT_LOCALE, "DE": PACKS["de"].faker_locale, "GB": PACKS["en"].faker_locale}

    def valid_in(region: str) -> bool:
        try:
            number = phonenumbers.parse(value, region)
        except phonenumbers.NumberParseException:
            return False
        return phonenumbers.is_valid_number_for_region(number, region)

    # Without a country code, a number can be valid in several countries.
    found = [locale for region, locale in locales.items() if valid_in(region)]
    return found[0] if len(found) == 1 else None
