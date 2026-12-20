"""US invoice fields and postal addresses, independent of the document language."""

from __future__ import annotations

import re
from collections.abc import Iterator

import phonenumbers
from presidio_analyzer import LocalRecognizer, RecognizerResult
from presidio_analyzer.predefined_recognizers import AbaRoutingRecognizer

# A bare nine-digit invoice reference fits several US identifiers. Only the
# distinctive social security / ITIN grouping is useful without a field label.
_TAX_LABEL = r"(?:federal[ \t]+)?(?:tax(?:payer)?[ \t-]*(?:id(?:entification)?|number)|tin)"
# The German article "ein" is especially common before numbers in mixed documents.
_EIN_LABEL = r"(?:(?-i:FEIN|EIN)|f?ein(?=[ \t]*[:#=])|employer[ \t]+id(?:entification)?)"
_SSN_LABEL = r"(?:ssn|social[ \t]+security)"
_ITIN_LABEL = r"(?:itin|individual[ \t]+taxpayer[ \t]+id(?:entification)?)"
_SSN = r"(?!000|666)[0-8][0-9]{2}(?P<sep>[- .]?)(?!00)[0-9]{2}(?P=sep)(?!0000)[0-9]{4}"
_ITIN = r"9[0-9]{2}(?P<sep>[- ]?)(?:5[0-9]|6[0-5]|7[0-9]|8[0-8]|9[0-24-9])(?P=sep)[0-9]{4}"
_TAX_NUMBER = re.compile(r"(?<![\w/-])(?P<value>[0-9]{3}-[0-9]{2}-[0-9]{4})(?![\w/-])")
_ROUTING = AbaRoutingRecognizer()
_ZIP = r"[0-9]{5}(?:-[0-9]{4})?"
_STATE = (
    r"(?:AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|"
    r"MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|"
    r"WV|WI|WY|AS|GU|MP|PR|VI|AA|AE|AP|"
    r"(?i:Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|"
    r"District of Columbia|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|"
    r"Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|"
    r"Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|"
    r"North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|"
    r"South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|"
    r"West Virginia|Wisconsin|Wyoming|Puerto Rico))"
)
# Keep field labels, punctuation and the next line out of the replacement.
# Allow a single line break for PDF form fields with the value below its label.
_FIELD_GAP = (
    r"[ \t]*+(?:(?:number|no\.?|num\.?|nr\.?)[ \t]*+)?(?:\)[ \t]*+)?"
    r"(?:#[ \t]*+)?(?:[:=][ \t]*+)?(?:\r?\n[ \t]*+)?"
)


def _field(label: str, value: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?<!\w)(?:{label})(?!\w){_FIELD_GAP}(?P<value>{value})(?![\w/-])",
        re.IGNORECASE,
    )


_FIELDS = {
    "US_SSN": _field(_SSN_LABEL, _SSN),
    "US_ITIN": _field(_ITIN_LABEL, _ITIN),
    "US_EIN": _field(rf"{_EIN_LABEL}|{_TAX_LABEL}", r"[0-9]{2}-[0-9]{7}"),
    "US_TIN": _field(_TAX_LABEL, r"[0-9]{9}"),
    "US_BANK_NUMBER": _field(
        r"(?:(?:bank|checking|savings|ach|wire)[ \t]+)?(?:account|acct\.?)",
        r"[0-9]{8,17}",
    ),
    "ABA_ROUTING_NUMBER": _field(
        r"(?:aba[ \t-]*)?routing(?:[ \t]+transit)?|aba|rtn",
        r"[0123678][0-9]{3}-?[0-9]{4}-?[0-9]",
    ),
    "US_PASSPORT": _field(r"passport", r"[A-Z0-9][0-9]{8}"),
    "US_DRIVER_LICENSE": _field(
        r"driver(?:['’]?s)?[ \t]+licen[cs]e|d\.?l\.?",
        r"(?=[A-Z0-9-]{0,18}[0-9])[A-Z0-9][A-Z0-9-]{4,17}[A-Z0-9]",
    ),
    "US_ZIP": _field(r"zip(?:[ \t-]?code|\+4)?", _ZIP),
}
_COMPACT_EIN = _field(_EIN_LABEL, r"[0-9]{9}")
_STATE_ZIP = re.compile(rf"\b{_STATE}[ ]+(?P<value>{_ZIP})(?![\w/-])")

# Only the separators between address lines may cross a newline. In particular
# the invoice number on the line above a street must not become its house number.
_SEPARATOR = r"(?:[ ]*+,?[ ]*+\r?\n[ ]*+|[ ]*+,[ ]*+)"
_LINE = rf"(?:{_SEPARATOR}|[ ]++)"
_WORD = r"[A-Za-z][A-Za-z'’.-]{0,29}"
_STREET_WORD = rf"(?:{_WORD}|[0-9]{{1,4}}(?:st|nd|rd|th))"
_SUFFIX = (
    r"(?:street|st|avenue|ave|boulevard|blvd|road|rd|lane|ln|drive|dr|court|ct|"
    r"circle|cir|parkway|pkwy|highway|hwy|terrace|ter|place|pl|square|sq|way|"
    r"trail|trl|plaza|plz|loop|turnpike|tpke|expressway|expy|pike|row)\b\.?"
)
_DIRECTION = r"(?:[NS][EW]?|[EW])\b\.?"
_UNIT = (
    r"(?:(?:apt|apartment|suite|ste|unit|floor|fl|building|bldg|room|rm)\.? +#?|# *)"
    r"(?:[A-Za-z]?[0-9][A-Za-z0-9-]{0,8}|[A-Z])"
)
_OPTIONAL_UNIT = rf"(?:{_LINE}{_UNIT})?"
_CITY_STATE_ZIP = rf"{_WORD}(?:[ ]+{_WORD}){{0,4}}?,?[ ]+{_STATE}[ ]+{_ZIP}(?![\w/-])"
_HOUSE = r"[0-9]{1,6}[a-z]?[ ]+"
_STREET = (
    rf"{_HOUSE}(?:(?:{_STREET_WORD}[ ]+){{1,6}}?|[0-9]{{1,3}}[ ]+){_SUFFIX}"
    rf"(?:[ ]+{_DIRECTION})?"
)
# "123 Broadway" needs a separate city, state and ZIP to distinguish a street
# without a suffix from a quantity followed by an item description.
_UNSUFFIXED = (
    rf"{_HOUSE}{_WORD}(?:[ ]+{_WORD}){{0,4}}(?={_OPTIONAL_UNIT}{_SEPARATOR}{_CITY_STATE_ZIP})"
)
_PO_BOX = r"(?:P\.?[ ]*O\.?|Post[ ]+Office)[ ]+Box[ ]+\#?[0-9]{1,10}"
_ADDRESS = re.compile(
    rf"(?<![\w$/-])(?:{_STREET}|{_PO_BOX}|{_UNSUFFIXED}){_OPTIONAL_UNIT}(?!\w)"
    rf"(?P<postal>{_LINE}{_CITY_STATE_ZIP})?",
    re.IGNORECASE,
)
_DEVICE = re.compile(r"\b(?:hard|flash|thumb|disk|solid state) +drive\b", re.IGNORECASE)


def uses_us_format(entity_type: str, value: str) -> bool:
    """Keep US phone numbers and addresses in US format even in German paragraphs."""

    if entity_type in {"ADDRESS", "STREET_ADDRESS"}:
        return _ADDRESS.fullmatch(value) is not None
    if entity_type == "PHONE_NUMBER":
        try:
            return phonenumbers.is_valid_number_for_region(phonenumbers.parse(value, "US"), "US")
        except phonenumbers.NumberParseException:
            # A user can also mark free text manually.
            return False
    return False


class UsInvoiceRecognizer(LocalRecognizer):
    """Report only the values, leaving field names available for review and restore."""

    COUNTRY_CODE = "us"

    def __init__(self) -> None:
        super().__init__(supported_entities=[*_FIELDS, "STREET_ADDRESS"], supported_language="de")

    def load(self) -> None:
        """All patterns are local."""

    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: object | None = None
    ) -> list[RecognizerResult]:
        selected = set(entities)
        # A labelled ITIN also contains a generic "Taxpayer Identification
        # Number" label. Keep the specific type and the highest score per span.
        results: dict[tuple[int, int], RecognizerResult] = {}
        for entity, span, score in self._matches(text, selected):
            if span in results and results[span].score >= score:
                continue
            start, end = span
            results[span] = RecognizerResult(
                entity_type=entity,
                start=start,
                end=end,
                score=score,
                recognition_metadata={
                    RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                    RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                },
            )
        return list(results.values())

    @staticmethod
    def _matches(text: str, selected: set[str]) -> Iterator[tuple[str, tuple[int, int], float]]:
        if "STREET_ADDRESS" in selected:
            for address in _ADDRESS.finditer(text):
                if not address["postal"] and _DEVICE.search(address[0]):
                    continue
                # The entire address must win over a high-confidence NER city inside it.
                yield "STREET_ADDRESS", address.span(), 1.0 if address["postal"] else 0.85
        if "US_ZIP" in selected:
            for postal in _STATE_ZIP.finditer(text):
                # "Customer ID 12345" is not a postal address in Idaho.
                prefix = text[max(0, postal.start() - 8) : postal.start()]
                if postal[0].startswith("ID ") and not prefix.rstrip().endswith(","):
                    continue
                yield "US_ZIP", postal.span("value"), 0.85
        for entity, pattern in _FIELDS.items():
            if entity not in selected:
                continue
            for match in pattern.finditer(text):
                value = match["value"]
                if entity == "ABA_ROUTING_NUMBER" and (
                    not value.strip("0-") or not _ROUTING.validate_result(value)
                ):
                    continue
                yield entity, match.span("value"), 1.0
        if "US_EIN" in selected:
            for ein in _COMPACT_EIN.finditer(text):
                yield "US_EIN", ein.span("value"), 1.0
        if selected.intersection(("US_SSN", "US_ITIN")):
            for match in _TAX_NUMBER.finditer(text):
                entity = "US_ITIN" if match["value"].startswith("9") else "US_SSN"
                if entity in selected and re.fullmatch(
                    _ITIN if entity == "US_ITIN" else _SSN, match["value"]
                ):
                    yield entity, match.span("value"), 0.85
