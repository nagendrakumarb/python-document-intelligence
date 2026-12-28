"""Python Document Intelligence public package."""

from docintel.core import DocumentIntelligence
from docintel.incremental import (
    run_document_question_pipeline,
    run_document_record_pipeline,
)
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
from docintel.source_units import SourceUnit, iter_document_source_units
from docintel.vision import (
    LocalQwen25VLEngine,
    VisualRepresentation,
    VisualUnderstanding,
    VisualUnderstandingManager,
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
    "LocalQwen25VLEngine",
    "ProcessingDecision",
    "ProcessingPlan",
    "SourceLocation",
    "SourceUnit",
    "TextObservation",
    "VisualRepresentation",
    "VisualUnderstanding",
    "VisualUnderstandingManager",
    "iter_document_source_units",
    "run_document_question_pipeline",
    "run_document_record_pipeline",
]
__version__ = "0.1.0"
