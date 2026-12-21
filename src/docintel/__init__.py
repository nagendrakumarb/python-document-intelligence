"""Python Document Intelligence public package."""

from docintel.core import DocumentIntelligence
from docintel.manager import (
    ContentInterpreter,
    ContextualProcessingManager,
    DocumentIntelligenceManager,
)
from docintel.models import (
    ContentBlock,
    ContentRecord,
    DocumentAnalysis,
    DocumentContext,
    DocumentMetadata,
    ExtractedText,
    ExtractionResult,
    ProcessingDecision,
    ProcessingPlan,
    SourceLocation,
    TextObservation,
)

__all__ = [
    "ContentBlock",
    "ContentInterpreter",
    "ContentRecord",
    "ContextualProcessingManager",
    "DocumentAnalysis",
    "DocumentContext",
    "DocumentIntelligence",
    "DocumentIntelligenceManager",
    "DocumentMetadata",
    "ExtractedText",
    "ExtractionResult",
    "ProcessingDecision",
    "ProcessingPlan",
    "SourceLocation",
    "TextObservation",
]
__version__ = "0.1.0"
