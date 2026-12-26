"""Local document extraction."""

from .extractor import (
    DocumentExtractor,
    EmptyDocumentError,
    EncryptedDocumentError,
    ExtractionError,
    UnsupportedDocumentError,
    extract_bytes,
    extract_document,
)
from .models import (
    BoundingBox,
    CoordinateSpace,
    DocumentFormat,
    ExtractedDocument,
    ExtractionMethod,
    OcrMode,
    SegmentKind,
    TextSegment,
)
from .ocr import (
    LimitedOcrBackend,
    OcrBackend,
    OcrEngine,
    OcrUnavailableError,
    OcrWord,
    TesseractOcrBackend,
    default_ocr_backend,
    ocr_engine_of,
)

__all__ = [
    "BoundingBox",
    "CoordinateSpace",
    "DocumentExtractor",
    "DocumentFormat",
    "EmptyDocumentError",
    "EncryptedDocumentError",
    "ExtractedDocument",
    "ExtractionError",
    "ExtractionMethod",
    "LimitedOcrBackend",
    "OcrBackend",
    "OcrEngine",
    "OcrMode",
    "OcrUnavailableError",
    "OcrWord",
    "SegmentKind",
    "TesseractOcrBackend",
    "TextSegment",
    "UnsupportedDocumentError",
    "default_ocr_backend",
    "ocr_engine_of",
    "extract_bytes",
    "extract_document",
]
