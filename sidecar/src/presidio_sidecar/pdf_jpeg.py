"""The JPEG pictures of a PDF, and what cameras and programs write into them."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any, Final

import fitz

mupdf = fitz.mupdf

_JPEG: Final = mupdf.FZ_IMAGE_JPEG
_JPEG_2000: Final = mupdf.FZ_IMAGE_JPX
_FILTERS: Final = {_JPEG: "/DCTDecode", _JPEG_2000: "/JPXDecode"}
#: Where a segment of a JPEG starts. Between two of them there can be filling, and FF also
#: stands in the pixels, before a zero or a mark to start over.
_SEGMENT: Final = re.compile(rb"\xff[^\x00\x01\xd0-\xd7\xff]")
_PIXELS: Final = 0xDA
_END: Final = 0xD9
#: A small picture can stand right in the content of a page. MuPDF writes it like this.
_INLINE: Final = re.compile(rb"/DCT\s*ID\s(?=\xff\xd8)")
#: What the notes that are needed for the colors start with.
_COLORS: Final = {0xE0: b"JFIF\0", 0xE2: b"ICC_PROFILE\0", 0xEE: b"Adobe"}
#: The parts of a JPEG 2000 file that are needed to decode it.
_BOXES: Final = (b"jP  ", b"ftyp", b"jp2h", b"jp2c")


def read_jpeg(document: fitz.Document, xref: int) -> bytes | None:
    """A picture as a JPEG file, or None if it is not in this format."""

    return _read(document, xref, _JPEG)


def write_jpeg(document: fitz.Document, xref: int, data: bytes) -> None:
    _write(document, xref, data, _JPEG)


def forget_picture_notes(document: fitz.Document, xref: int) -> None:
    """Removes names, places and a small preview from a picture."""

    data = _read(document, xref, _JPEG)
    # MuPDF returns nothing if it cannot unpack the file. The review does not show it then.
    if data is not None and ((picture := without_notes(data)) != data or not picture):
        options = _picture(document, xref).pdf_dict_gets("DecodeParms")
        if options.pdf_is_array():
            options = options.pdf_array_get(options.pdf_array_len() - 1)
        transform = options.pdf_dict_gets("ColorTransform")
        # Without a mark in the file, only the PDF says how its colors are stored.
        kept = f"<</ColorTransform {transform.pdf_to_int()}>>" if transform.pdf_is_int() else "null"
        _write(document, xref, picture, _JPEG, kept)
    data = _read(document, xref, _JPEG_2000)
    if data is not None and (picture := _without_boxes(data)) != data:
        _write(document, xref, picture, _JPEG_2000)


def without_notes(data: bytes) -> bytes:
    """The same JPEG with nothing but what is needed to decode it.

    These are the segments for the size and the colors, and the pixels up to the end mark.
    Nothing is left of a file that starts with something else. MuPDF does not show it, so the
    review did not either, but some browsers do.
    """

    if not data.startswith(b"\xff\xd8"):
        return b""
    return b"".join(data[start:end] for start, end, is_note in _segments(data, 0) if not is_note)


def without_inline_notes(content: bytes) -> bytes:
    """The content of a page without the notes of the pictures that stand right in it."""

    parts, at = [], 0
    for inline in _INLINE.finditer(content):
        notes = []
        for start, end, is_note in _segments(content, max(at, inline.end())):
            if content[start + 1] == _PIXELS:
                # MuPDF does not always write the end mark, so the end of a picture is not
                # certain. Its notes stand before the pixels.
                for note_start, note_end in notes:
                    parts.append(content[at:note_start])
                    at = note_end
                break
            if is_note:
                notes.append((start, end))
    return b"".join((*parts, content[at:]))


def _segments(data: bytes, at: int) -> Iterator[tuple[int, int, bool]]:
    """Where each segment of the JPEG at this place starts and ends, and if it is a note."""

    yield at, at + 2, False
    segment = _SEGMENT.search(data, at + 2)
    while segment is not None:
        start, kind = segment.start(), data[segment.start() + 1]
        if kind == _END:
            yield start, start + 2, False
            return
        end = start + 2 + int.from_bytes(data[start + 2 : start + 4])
        segment = _SEGMENT.search(data, end)
        if kind == _PIXELS:
            end = len(data) if segment is None else segment.start()
        can_be_note = 0xE0 <= kind <= 0xEF or kind == 0xFE
        yield start, end, can_be_note and not data.startswith(_COLORS.get(kind, ()), start + 4)


def _without_boxes(data: bytes) -> bytes:
    """The same for JPEG 2000. Its file is a row of boxes, or only what is in the last one."""

    parts, at = [], 0
    while data.startswith(b"jP  ", 4) and at < len(data):
        size, kind = int.from_bytes(data[at : at + 4]), data[at + 4 : at + 8]
        if size == 1:
            size = int.from_bytes(data[at + 8 : at + 16])
        # The last box can go up to the end.
        end = at + size if size >= 8 else len(data)
        if kind in _BOXES:
            parts.append(data[at:end])
        at = end
    return b"".join(parts) or data


def _read(document: fitz.Document, xref: int, kind: int) -> bytes | None:
    """The file of a picture as MuPDF reads it, even if it is damaged or packed once more."""

    # MuPDF frees the content together with this object, so it needs a name.
    stream = mupdf.PdfDocument(document.this).pdf_load_compressed_stream(xref, 0)
    if stream.m_internal.params.type != kind:
        return None
    content = mupdf.FzBuffer(mupdf.ll_fz_keep_buffer(stream.m_internal.buffer))
    data = content.fz_buffer_extract_copy()
    # MuPDF skips line breaks before the file.
    return data.lstrip(b"\r\n") if kind == _JPEG else data


def _write(
    document: fitz.Document, xref: int, data: bytes, kind: int, options: str = "null"
) -> None:
    document.update_stream(xref, data, compress=False)
    document.xref_set_key(xref, "Filter", _FILTERS[kind])
    document.xref_set_key(xref, "DecodeParms", options)


def _picture(document: fitz.Document, xref: int) -> Any:
    return mupdf.PdfDocument(document.this).pdf_new_indirect(xref, 0)


__all__ = [
    "forget_picture_notes",
    "read_jpeg",
    "without_inline_notes",
    "without_notes",
    "write_jpeg",
]
