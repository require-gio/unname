"""Save a masked PDF even if the first attempt does not pass the check.

A PDF can be written in countless ways, and editing it can go wrong on any of them. The
review has already shown the user the masked document, so a page that cannot be edited must
not keep them from saving it. The check stays strict, but when it rejects a page, only that
page is written in a safer way (:class:`~presidio_sidecar.exporting.PageWay`). When it still
finds a masked value, that place is masked as well: when in doubt, mask.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Final

import fitz

from .detection.pipeline import compact_value
from .exporting import (
    ExportError,
    ExportResult,
    OriginalChangedError,
    PageWay,
    PdfLeftover,
    PdfRedaction,
    PdfRetainedText,
    PdfTextLayerWord,
    PdfVerificationError,
    ReadbackError,
    export_redacted_pdf,
)
from .extraction.ocr import ocr_engine_name, ocr_engine_of

if TYPE_CHECKING:
    from PIL import Image

    from .extraction.ocr import OcrBackend, OcrEngine, OcrWord
    from .redactions import PageArea

_LOG = logging.getLogger(__name__)

#: A page needs at most three attempts more than the first one. The rest is for pages and
#: values that only turn out to be a problem once the others are fine.
_MAX_ATTEMPTS: Final = 12


def export_protected_pdf(
    source: Path,
    destination: Path,
    redactions: Iterable[PdfRedaction],
    *,
    areas: Sequence[PageArea] = (),
    retained_text: Iterable[PdfRetainedText] = (),
    text_layer: Iterable[PdfTextLayerWord] = (),
    page_words_of: Callable[[int], Sequence[PdfTextLayerWord]] = lambda _page_index: (),
    scans: Collection[int] = (),
    shown: Callable[[str], str | None] = lambda _text: None,
    ocr_backend: OcrBackend | None = None,
    ocr_languages: tuple[str, ...] = ("deu", "eng"),
    ocr_dpi: int = 300,
) -> ExportResult:
    """Like :func:`~presidio_sidecar.exporting.export_redacted_pdf`, until it succeeds.

    ``page_words_of`` returns the words that remain on a page after masking. They become the
    text layer if the page has to be saved as a picture.
    """

    ocr = _RememberedOcr(ocr_backend) if ocr_backend is not None else None
    requested = list(redactions)
    further: list[PdfLeftover] = []
    blackened = 0
    retained = tuple(retained_text)
    layer = tuple(text_layer)
    with fitz.open(source) as document:
        pages = range(document.page_count)
    ways = dict.fromkeys(pages, PageWay.EDITED)
    # The places of a scan are pixels. There are no lines that could get a position.
    scans = {
        *scans,
        *(word.page_index for word in layer),
        *(item.page_index for item in requested if not item.verify_source_text),
    }
    for attempt in range(_MAX_ATTEMPTS):
        try:
            result = export_redacted_pdf(
                source,
                destination,
                requested,
                areas=areas,
                retained_text=retained,
                text_layer=_without(layer, further),
                ways={page: way for page, way in ways.items() if way is not PageWay.EDITED},
                page_words_of=page_words_of,
                scans=scans,
                shown=shown,
                ocr_backend=ocr,
                ocr_languages=ocr_languages,
                ocr_dpi=ocr_dpi,
            )
        except (OriginalChangedError, OSError, MemoryError):
            raise
        except ReadbackError as error:
            if not areas or not error.unread:
                raise
            # Only a picture can show what the user drew on the page, so it is not saved as
            # text. A code that nobody can read becomes a black bar.
            for index in error.unread:
                requested[index] = replace(requested[index], replacement="", fill=(0.0, 0.0, 0.0))
            blackened += len(error.unread)
            _LOG.info("PDF attempt %d: %d codes blackened", attempt + 1, len(error.unread))
        except Exception as error:
            known = {(place.page_index, place.rect) for place in further}
            leftovers = error.leftovers if isinstance(error, PdfVerificationError) else ()
            added = [place for place in leftovers if (place.page_index, place.rect) not in known]
            requested += _masked_too(added, requested, layer)
            further += added
            failed = error.pages if isinstance(error, ExportError) else ()
            changed = 0
            for page in () if added else failed or pages:
                if ways[page] is not PageWay.PICTURE_ONLY:
                    ways[page] = PageWay(ways[page] + 1)
                    if page in scans:
                        ways[page] = max(ways[page], PageWay.PICTURE)
                    changed += 1
            # Only the type: the message of a library could contain text from the document.
            _LOG.info(
                "PDF attempt %d failed (%s): %d places added, %d pages changed",
                *(attempt + 1, type(error).__name__, len(added), changed),
            )
            if not added and not changed:
                raise
        else:
            verification = replace(
                result.verification,
                # A scan has been a picture before.
                picture_pages=sum(
                    way >= PageWay.PICTURE and page not in scans for page, way in ways.items()
                ),
                # A value that goes over several lines is one place.
                further_places=sum(place.first for place in further),
                blackened_texts=blackened,
            )
            return replace(result, verification=verification)
    raise PdfVerificationError("Die PDF besteht die Pruefung auch nach mehreren Versuchen nicht.")


class _RememberedOcr:
    """Reads the same picture only once.

    A further attempt changes only some pages, but the check needs the words of all scans.
    """

    def __init__(self, backend: OcrBackend) -> None:
        self._backend = backend
        self._words: dict[bytes, tuple[OcrWord, ...]] = {}

    @property
    def engine(self) -> OcrEngine | None:
        return ocr_engine_of(self._backend)

    @property
    def engine_name(self) -> str | None:
        return ocr_engine_name(self._backend)

    def recognize(self, image: Image.Image, *, languages: tuple[str, ...]) -> tuple[OcrWord, ...]:
        key = hashlib.sha256(f"{image.size} {languages}".encode() + image.tobytes()).digest()
        if key not in self._words:
            self._words[key] = tuple(self._backend.recognize(image, languages=languages))
        return self._words[key]


def _masked_too(
    places: Sequence[PdfLeftover],
    redactions: Sequence[PdfRedaction],
    layer: Sequence[PdfTextLayerWord],
) -> list[PdfRedaction]:
    """These places, masked like the other places with the same value."""

    models: dict[str, PdfRedaction] = {}
    for item in redactions:
        value = compact_value(item.finding_text or item.removed_text)
        # Only the first line of a finding has its replacement.
        if value not in models or (item.replacement and not models[value].replacement):
            models[value] = item
    return [
        replace(
            model := models[compact_value(place.value)],
            page_index=place.page_index,
            rect=place.rect,
            removed_text=place.text,
            replacement=model.replacement if place.first else "",
            verify_source_text=not place.from_ocr,
            text_x=None,
            order=min((word.order for word in layer if _stands_in(word, place)), default=0),
            turn=place.turn,
        )
        for place in places
    ]


def _without(
    layer: Sequence[PdfTextLayerWord], places: Sequence[PdfLeftover]
) -> list[PdfTextLayerWord]:
    """The text layer without the words of these places."""

    return [word for word in layer if not any(_stands_in(word, place) for place in places)]


def _stands_in(word: PdfTextLayerWord, place: PdfLeftover) -> bool:
    x0, y0, x1, y1 = word.rect
    left, top, right, bottom = place.rect
    return (
        word.page_index == place.page_index
        and left <= (x0 + x1) / 2 <= right
        and top <= (y0 + y1) / 2 <= bottom
    )


__all__ = ["export_protected_pdf"]
