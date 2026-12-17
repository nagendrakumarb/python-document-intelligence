"""High-level document orchestration and context-aware routing."""

from docintel.core import DocumentIntelligence
from docintel.models import (
    DocumentAnalysis,
    DocumentContext,
    ProcessingDecision,
    ProcessingPlan,
)


class ContextualProcessingManager:
    """Create conservative routes without detaching related visual and text content.

    This initial policy layer is deterministic. A future vision/multimodal
    decision provider can replace or augment it after benchmark validation.
    """

    def create_plan(self, context: DocumentContext) -> ProcessingPlan:
        """Propose processing actions for each normalized content block."""
        decisions: list[ProcessingDecision] = []

        for block in sorted(context.blocks, key=lambda item: item.sequence):
            if block.kind == "text":
                actions = ("native_text",)
                rationale = "The block is already represented as native text."
                review = False
            elif block.kind == "table":
                actions = ("table_structure",)
                rationale = "Preserve the table as a structured unit."
                review = False
            elif block.kind in {"visual", "composite"}:
                actions = ("ocr", "visual_understanding", "multimodal_understanding")
                rationale = (
                    "Keep text observations and visual relationships together; "
                    "do not flatten this content into independent text."
                )
                review = True
            elif block.kind == "image":
                actions = ("ocr", "visual_understanding")
                rationale = (
                    "Inspect both visible text and visual content while retaining "
                    "the original image and its coordinates."
                )
                review = True
            else:
                actions = ("preserve_only", "human_review")
                rationale = "The content type is uncertain; preserve it for inspection."
                review = True

            decisions.append(
                ProcessingDecision(
                    block_id=block.block_id,
                    actions=actions,
                    rationale=rationale,
                    requires_human_review=review,
                )
            )

        warnings = list(context.warnings)
        if not context.blocks:
            warnings.append(
                "No normalized content blocks are available yet. "
                "Extractor-to-block normalization is a required next milestone."
            )

        return ProcessingPlan(decisions=tuple(decisions), warnings=tuple(warnings))


class DocumentIntelligenceManager:
    """Coordinate extraction, context preservation, and processing decisions."""

    def __init__(
        self,
        extraction_service: DocumentIntelligence | None = None,
        processing_manager: ContextualProcessingManager | None = None,
    ) -> None:
        self.extraction_service = extraction_service or DocumentIntelligence()
        self.processing_manager = processing_manager or ContextualProcessingManager()

    def analyze(self, source_path: str) -> DocumentAnalysis:
        """Extract a source and prepare a context-aware processing plan."""
        extraction = self.extraction_service.extract(source_path)
        context = DocumentContext(
            metadata=extraction.metadata,
            blocks=extraction.blocks,
            warnings=extraction.warnings,
        )
        plan = self.processing_manager.create_plan(context)
        return DocumentAnalysis(
            extraction=extraction,
            context=context,
            processing_plan=plan,
        )
