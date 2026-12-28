"""Stable, serializable data contracts shared by every adapter."""

# ruff: noqa: I001

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal


BlockKind = Literal["text", "image", "table", "visual", "composite", "unknown"]
ProcessingAction = Literal[
    "native_text",
    "ocr",
    "visual_understanding",
    "multimodal_understanding",
    "table_structure",
    "preserve_only",
    "human_review",
]


@dataclass(frozen=True, slots=True)
class DocumentMetadata:
    """Identity and basic facts about the original source document."""

    source_path: str
    filename: str
    extension: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class SourceLocation:
    """Coordinates that locate content in its original source."""

    page_number: int | None = None
    sheet_name: str | None = None
    source_region: str | None = None
    bounding_box: tuple[float, float, float, float] | None = None
    coordinate_space: str | None = None
    coordinate_origin: str | None = None


@dataclass(frozen=True, slots=True)
class TextObservation:
    """Text detected inside another content block, without detaching its context."""

    text: str
    engine: str
    confidence: float | None = None
    bounding_box: tuple[float, float, float, float] | None = None


@dataclass(frozen=True, slots=True)
class ContentBlock:
    """An ordered, source-traceable piece of document content.

    OCR observations can remain attached to an image or visual block. This
    preserves the fact that the text was found inside that visual rather than
    pretending it was an independent paragraph.
    """

    block_id: str
    sequence: int
    kind: BlockKind
    source: SourceLocation = SourceLocation()
    text: str | None = None
    asset_id: str | None = None
    text_observations: tuple[TextObservation, ...] = ()
    related_block_ids: tuple[str, ...] = ()
    parent_block_id: str | None = None
    child_block_ids: tuple[str, ...] = ()
    caption_block_ids: tuple[str, ...] = ()
    reference_block_ids: tuple[str, ...] = ()
    footnote_block_ids: tuple[str, ...] = ()
    attributes: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class DocumentContext:
    """A document represented as ordered content blocks with original provenance."""

    metadata: DocumentMetadata
    blocks: tuple[ContentBlock, ...] = ()
    native_document: dict[str, Any] | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ContentRecord:
    """A format-neutral logical content unit interpreted from one or more blocks.

    The record type is descriptive rather than format- or domain-specific:
    examples include section, paragraph, table, figure, form_entry, question,
    or unknown. A record may span pages and may retain several related blocks.
    """

    record_id: str
    record_type: str
    block_ids: tuple[str, ...]
    source_locations: tuple[SourceLocation, ...] = ()
    confidence: float | None = None
    requires_human_review: bool = False
    relationships: tuple[str, ...] = ()
    semantic_roles: tuple[str, ...] = ()
    attributes: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ProcessingDecision:
    """A proposed processing route for a block, with an auditable rationale."""

    block_id: str
    actions: tuple[ProcessingAction, ...]
    rationale: str
    confidence: float | None = None
    requires_human_review: bool = False


@dataclass(frozen=True, slots=True)
class ProcessingPlan:
    """The manager's proposed work plan; it does not alter source content."""

    decisions: tuple[ProcessingDecision, ...] = ()
    warnings: tuple[str, ...] = ()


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
    blocks: tuple[ContentBlock, ...] = ()
    native_document: dict[str, Any] | None = None

    @property
    def full_text(self) -> str:
        return "\n".join(segment.text for segment in self.text)

    def to_dict(self) -> dict[str, Any]:
        """Convert the result to JSON-friendly built-in Python values."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DocumentAnalysis:
    """Extraction plus context-preserving decisions and visual observations."""

    extraction: ExtractionResult
    context: DocumentContext
    processing_plan: ProcessingPlan
    records: tuple[ContentRecord, ...] = ()
    visual_observations: tuple[dict[str, Any], ...] = ()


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
