"""Stable, serializable data contracts shared by every adapter."""

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class DocumentMetadata:
    """Identity and basic facts about the original source document."""

    source_path: str
    filename: str
    extension: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class ExtractedText:
    """A text segment with optional source location information."""

    text: str
    page_number: int | None = None
    sheet_name: str | None = None
    source_region: str | None = None


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    """Normalized result returned by all document extractors."""

    metadata: DocumentMetadata
    content_type: str
    text: tuple[ExtractedText, ...] = ()
    tables: tuple[dict[str, Any], ...] = ()
    images: tuple[dict[str, Any], ...] = ()
    warnings: tuple[str, ...] = ()
    engine: str = "unknown"

    @property
    def full_text(self) -> str:
        return "\n".join(segment.text for segment in self.text)

    def to_dict(self) -> dict[str, Any]:
        """Convert the result to JSON-friendly built-in Python values."""
        return asdict(self)


def metadata_for(path: Path) -> DocumentMetadata:
    """Build source metadata without changing or copying the source file."""
    resolved = path.expanduser().resolve()
    stat = resolved.stat()
    return DocumentMetadata(
        source_path=str(resolved),
        filename=resolved.name,
        extension=resolved.suffix.lower(),
        size_bytes=stat.st_size,
    )
