"""High-level document orchestration and context-aware routing."""

from __future__ import annotations

import base64
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from docintel.core import DocumentIntelligence
from docintel.errors import ExtractionError
from docintel.models import (
    ContentBlock,
    DocumentAnalysis,
    DocumentContext,
    ExtractionResult,
    ProcessingDecision,
    ProcessingPlan,
)
from docintel.ocr import OCRManager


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
                "The selected conversion backend did not expose normalized content blocks."
            )

        return ProcessingPlan(decisions=tuple(decisions), warnings=tuple(warnings))


class DocumentIntelligenceManager:
    """Coordinate extraction, optional OCR, context preservation, and processing decisions."""

    def __init__(
        self,
        extraction_service: DocumentIntelligence | None = None,
        processing_manager: ContextualProcessingManager | None = None,
        ocr_manager: OCRManager | None = None,
    ) -> None:
        self.extraction_service = extraction_service or DocumentIntelligence()
        self.processing_manager = processing_manager or ContextualProcessingManager()
        self.ocr_manager = ocr_manager

    def analyze(self, source_path: str) -> DocumentAnalysis:
        """Extract a source and prepare a context-aware processing plan.

        When an OCR manager is supplied, OCR observations are attached to their
        originating visual blocks. The original image assets and source blocks
        remain intact, and an OCR failure becomes a warning rather than losing
        the document extraction.
        """
        extraction = self.extraction_service.extract(source_path)
        if self.ocr_manager is not None:
            extraction = self._attach_image_observations(extraction)

        context = DocumentContext(
            metadata=extraction.metadata,
            blocks=extraction.blocks,
            native_document=extraction.native_document,
            warnings=extraction.warnings,
        )
        plan = self.processing_manager.create_plan(context)
        return DocumentAnalysis(
            extraction=extraction,
            context=context,
            processing_plan=plan,
        )

    def _attach_image_observations(self, extraction: ExtractionResult) -> ExtractionResult:
        ocr_manager = self.ocr_manager
        if ocr_manager is None:
            return extraction

        assets = {
            str(asset.get("id")): asset
            for asset in extraction.images
            if asset.get("id") is not None
        }
        warnings = list(extraction.warnings)
        updated_blocks: list[ContentBlock] = []

        with TemporaryDirectory(prefix="docintel-ocr-") as temporary_directory:
            temporary_root = Path(temporary_directory)
            for index, block in enumerate(extraction.blocks):
                asset = assets.get(block.asset_id or "")
                encoded = asset.get("data_base64") if asset else None
                if (
                    block.kind not in {"image", "visual", "composite"}
                    or not isinstance(encoded, str)
                    or not encoded
                ):
                    updated_blocks.append(block)
                    continue

                mime_type = str(asset.get("mime_type") or "image/png").lower()
                suffix = ".jpg" if "jpeg" in mime_type or "jpg" in mime_type else ".png"
                image_path = temporary_root / f"image-{index}{suffix}"
                try:
                    image_path.write_bytes(base64.b64decode(encoded, validate=True))
                    enriched, _ocr_result = ocr_manager.recognize_block(block, image_path)
                    updated_blocks.append(enriched)
                except (ExtractionError, OSError, ValueError) as exc:
                    warnings.append(
                        f"OCR could not process visual asset '{block.asset_id}': {exc}"
                    )
                    updated_blocks.append(block)

        return replace(
            extraction,
            blocks=tuple(updated_blocks),
            warnings=tuple(warnings),
        )
