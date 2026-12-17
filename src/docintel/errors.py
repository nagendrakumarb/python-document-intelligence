"""Domain exceptions exposed by the core."""


class DocumentIntelligenceError(Exception):
    """Base exception for expected document-intelligence failures."""


class UnsupportedFormatError(DocumentIntelligenceError):
    """Raised when no registered extractor supports a file extension."""


class ExtractionError(DocumentIntelligenceError):
    """Raised when an extractor cannot process a supported source."""
