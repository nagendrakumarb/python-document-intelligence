"""Deterministic tests for source-preserving visual understanding."""

from __future__ import annotations

import base64

import pytest

from docintel.errors import ExtractionError
from docintel.models import ContentBlock, DocumentMetadata, ExtractionResult, SourceLocation
from docintel.vision import (
    VisualRepresentation,
    VisualUnderstanding,
    VisualUnderstandingManager,
)


class FakeVisionEngine:
    name = "fake-vision"
    model = "fixture-model"

    def __init__(self, response):
        self.response = response
        self.received = None

    def understand(self, image_bytes, media_type):
        self.received = (image_bytes, media_type)
        return self.response


def _extraction(image_bytes=b"original-image-bytes"):
    block = ContentBlock(
        block_id="visual-1",
        sequence=0,
        kind="image",
        asset_id="asset-1",
        source=SourceLocation(page_number=3),
    )
    extraction = ExtractionResult(
        metadata=DocumentMetadata("source.pdf", "source.pdf", ".pdf", 100),
        content_type="pdf",
        images=({
            "id": "asset-1",
            "mime_type": "image/png",
            "data_base64": base64.b64encode(image_bytes).decode("ascii"),
        },),
        blocks=(block,),
    )
    return extraction, block


def test_visual_understanding_preserves_original_asset_and_provenance():
    extraction, original_block = _extraction()
    engine = FakeVisionEngine({
        "representation": "text_and_visual",
        "visible_text": ["A = 12 cm"],
        "visual_description": "A triangle with a marked side.",
        "relationships": ["The 12 cm label is attached to one side."],
        "ambiguity_notes": [],
    })

    result = VisualUnderstandingManager(engine).understand_extraction(extraction)[0]

    assert engine.received == (b"original-image-bytes", "image/png")
    assert result.representation is VisualRepresentation.TEXT_AND_VISUAL
    assert result.visible_text == ("A = 12 cm",)
    assert result.source_page == 3
    assert result.requires_human_review is False
    assert extraction.blocks[0] is original_block
    assert base64.b64decode(extraction.images[0]["data_base64"]) == b"original-image-bytes"


def test_uncertain_model_classification_requires_review():
    extraction, _ = _extraction()
    engine = FakeVisionEngine({
        "representation": "not-a-supported-value",
        "visible_text": [],
        "visual_description": "",
        "ambiguity_notes": ["The diagram is partly obscured."],
    })

    result = VisualUnderstandingManager(engine).understand_extraction(extraction)[0]

    assert result.representation is VisualRepresentation.UNCERTAIN
    assert result.requires_human_review is True
    assert result.review_reasons


def test_missing_original_asset_is_reported_not_silently_ignored():
    extraction, _ = _extraction()
    extraction = ExtractionResult(
        metadata=extraction.metadata,
        content_type=extraction.content_type,
        blocks=extraction.blocks,
        images=(),
    )

    with pytest.raises(ExtractionError, match="asset"):
        VisualUnderstandingManager(FakeVisionEngine({})).understand_extraction(extraction)


def test_non_visual_block_is_rejected():
    engine = FakeVisionEngine({})
    manager = VisualUnderstandingManager(engine)
    block = ContentBlock(block_id="text-1", sequence=0, kind="text", text="hello")

    with pytest.raises(ValueError, match="image, visual, or composite"):
        manager.understand_block(block, ())


def test_document_manager_returns_visual_observations_without_mutating_source():
    from pathlib import Path

    from docintel.manager import DocumentIntelligenceManager

    extraction, original_block = _extraction()

    class FakeExtractionService:
        supported_extensions = (".png",)

        def extract(self, source_path: str | Path, progress_callback=None):
            return extraction

    engine = FakeVisionEngine({
        "representation": "visual_primary",
        "visible_text": ["12"],
        "visual_description": "A diagram containing a marked angle.",
        "relationships": ["The number 12 labels the angle."],
        "ambiguity_notes": [],
    })
    manager = DocumentIntelligenceManager(
        extraction_service=FakeExtractionService(),
        vision_manager=VisualUnderstandingManager(engine),
    )

    analysis = manager.analyze("diagram.png")

    assert len(analysis.visual_observations) == 1
    assert analysis.visual_observations[0]["asset_id"] == "asset-1"
    assert analysis.visual_observations[0]["source_page"] == 3
    assert analysis.extraction.blocks[0] is original_block
    assert analysis.context.blocks[0] is original_block


def test_visual_confidence_metadata_is_conservative_and_serialized():
    observation = VisualUnderstanding(
        block_id="visual-1",
        asset_id="asset-1",
        representation=VisualRepresentation.VISUAL_PRIMARY,
    )

    payload = observation.to_dict()

    assert payload["confidence"] is None
    assert payload["confidence_status"] == "not_calibrated"
    assert "No validated calibration data" in payload["confidence_basis"]



def test_understand_blocks_uses_linked_assets_and_preserves_source_provenance():
    engine = FakeVisionEngine({
        "representation": "text_only",
        "visible_text": [],
        "visual_description": "A diagram containing three connected shapes.",
        "relationships": ["The shapes are joined in a horizontal sequence."],
        "ambiguity_notes": [],
    })
    manager = VisualUnderstandingManager(engine)
    image_bytes = b"unchanged-visual"
    blocks = [{
        "block_id": "visual-block-4",
        "kind": "image",
        "asset_id": "asset-4",
        "source": {"page_number": 7, "source_region": "region-4"},
        "attributes": {},
    }]
    images = [{
        "id": "asset-4",
        "mime_type": "image/png",
        "data_base64": base64.b64encode(image_bytes).decode("ascii"),
        "source_page": 7,
    }]

    observations = manager.understand_blocks(blocks, images)

    assert len(observations) == 1
    assert observations[0]["asset_id"] == "asset-4"
    assert observations[0]["source_page"] == 7
    assert observations[0]["visual_description"] == "A diagram containing three connected shapes."
    assert engine.received == (image_bytes, "image/png")
    assert base64.b64decode(images[0]["data_base64"]) == image_bytes


def test_understand_blocks_skips_unrelated_fragments_and_decorative_assets():
    engine = FakeVisionEngine({})
    manager = VisualUnderstandingManager(engine)
    images = [{
        "id": "decorative-1",
        "mime_type": "image/png",
        "data_base64": base64.b64encode(b"logo").decode("ascii"),
    }, {
        "id": "fragment-1",
        "mime_type": "image/png",
        "data_base64": base64.b64encode(b"fragment").decode("ascii"),
        "target": "source_fragment",
    }]
    blocks = [{
        "block_id": "logo",
        "kind": "image",
        "asset_id": "decorative-1",
        "attributes": {"semantic_role": "decorative"},
    }, {
        "block_id": "fragment",
        "kind": "image",
        "asset_id": "fragment-1",
        "attributes": {},
    }]

    assert manager.understand_blocks(blocks, images) == ()
    assert engine.received is None
