from docintel.core import DocumentIntelligence, LegacyExtractorBackend
from docintel.manager import ContextualProcessingManager, DocumentIntelligenceManager
from docintel.models import (
    ContentBlock,
    DocumentContext,
    DocumentMetadata,
    ProcessingAction,
    ProcessingDecision,
    ProcessingPlan,
    SourceLocation,
    TextObservation,
)


def _metadata() -> DocumentMetadata:
    return DocumentMetadata(
        source_path="/tmp/puzzle.png",
        filename="puzzle.png",
        extension=".png",
        size_bytes=100,
    )


def test_visual_block_keeps_ocr_text_attached_to_its_image() -> None:
    block = ContentBlock(
        block_id="page-1-visual-1",
        sequence=0,
        kind="visual",
        source=SourceLocation(page_number=1, bounding_box=(10, 20, 300, 240)),
        asset_id="image-1",
        text_observations=(
            TextObservation(
                text="START",
                engine="easyocr",
                confidence=0.97,
                bounding_box=(30, 40, 80, 60),
            ),
        ),
    )

    assert block.kind == "visual"
    assert block.asset_id == "image-1"
    assert block.text_observations[0].text == "START"
    assert block.text_observations[0].engine == "easyocr"
    assert block.source.page_number == 1


def test_visual_puzzle_is_routed_as_multimodal_not_flat_text() -> None:
    context = DocumentContext(
        metadata=_metadata(),
        blocks=(
            ContentBlock(
                block_id="puzzle-image",
                sequence=0,
                kind="visual",
                asset_id="puzzle-image-asset",
                text_observations=(TextObservation(text="Find the pattern", engine="easyocr"),),
            ),
        ),
    )

    plan = ContextualProcessingManager().create_plan(context)

    assert plan.decisions[0].actions == (
        "ocr",
        "visual_understanding",
        "multimodal_understanding",
    )
    assert plan.decisions[0].requires_human_review


def test_processing_plan_supports_explicit_review() -> None:
    actions: tuple[ProcessingAction, ...] = ("multimodal_understanding", "human_review")
    decision = ProcessingDecision(
        block_id="puzzle-image",
        actions=actions,
        rationale="Text and visual relationships must be interpreted together.",
        confidence=0.72,
        requires_human_review=True,
    )
    plan = ProcessingPlan(decisions=(decision,))

    assert plan.decisions[0].actions == actions
    assert plan.decisions[0].requires_human_review


def test_manager_uses_normalized_extractor_blocks(tmp_path) -> None:
    source = tmp_path / "notes.txt"
    source.write_text("A simple paragraph.", encoding="utf-8")

    # This test targets the lightweight legacy extractor mapping, not Docling integration.
    service = DocumentIntelligence(backend=LegacyExtractorBackend())
    analysis = DocumentIntelligenceManager(extraction_service=service).analyze(str(source))

    assert analysis.extraction.full_text == "A simple paragraph."
    assert len(analysis.context.blocks) == 1
    assert analysis.context.blocks[0].kind == "text"
    assert analysis.processing_plan.decisions[0].actions == ("native_text",)
    assert not any("normalization is a required next milestone" in warning for warning in analysis.processing_plan.warnings)



def test_content_record_is_format_and_domain_neutral() -> None:
    from docintel.models import ContentRecord

    locations = (
        SourceLocation(page_number=2, source_region="paragraph-4"),
        SourceLocation(sheet_name="Summary", source_region="A1:D5"),
    )
    record = ContentRecord(
        record_id="content-001",
        record_type="table",
        block_ids=("block-1", "block-2"),
        source_locations=locations,
        confidence=0.94,
        relationships=("caption-1", "footnote-1"),
        attributes={"heading": "Annual summary"},
    )

    assert record.record_type == "table"
    assert record.block_ids == ("block-1", "block-2")
    assert record.source_locations == locations
    assert record.relationships == ("caption-1", "footnote-1")
    assert record.confidence == 0.94
