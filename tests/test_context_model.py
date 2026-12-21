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



def test_interpreter_creates_source_traceable_records_without_domain_assumptions() -> None:
    from docintel.manager import ContentInterpreter

    context = DocumentContext(
        metadata=_metadata(),
        blocks=(
            ContentBlock(
                block_id="paragraph-a",
                sequence=0,
                kind="text",
                source=SourceLocation(page_number=1, source_region="paragraph-1"),
                text="A paragraph that is not necessarily a question.",
                related_block_ids=("table-b",),
            ),
            ContentBlock(
                block_id="table-b",
                sequence=1,
                kind="table",
                source=SourceLocation(page_number=2, source_region="table-1"),
                attributes={"rows": [["Name", "Value"], ["A", "10"]]},
            ),
            ContentBlock(
                block_id="visual-c",
                sequence=2,
                kind="visual",
                source=SourceLocation(page_number=2),
                asset_id="image-c",
                text_observations=(
                    TextObservation(text="Label", engine="easyocr", confidence=0.88),
                ),
            ),
        ),
    )

    records = ContentInterpreter().interpret(context)

    assert [record.record_type for record in records] == [
        "composite_group",
        "visual_group",
    ]
    assert records[0].block_ids == ("paragraph-a", "table-b")
    assert records[0].relationships == ()
    assert [location.page_number for location in records[0].source_locations] == [1, 2]
    assert records[0].attributes["member_blocks"][1]["attributes"]["rows"][1][1] == "10"
    assert records[1].confidence == 0.88
    assert records[1].requires_human_review
    assert records[1].attributes["member_blocks"][0]["asset_id"] == "image-c"


def test_document_analysis_exposes_interpreted_records(tmp_path) -> None:
    source = tmp_path / "plain.txt"
    source.write_text("A normal document paragraph.", encoding="utf-8")
    service = DocumentIntelligence(backend=LegacyExtractorBackend())

    analysis = DocumentIntelligenceManager(extraction_service=service).analyze(str(source))

    assert len(analysis.records) == 1
    assert analysis.records[0].record_type == "text_block"
    assert analysis.records[0].block_ids == (analysis.context.blocks[0].block_id,)


def test_interpreter_groups_explicit_caption_figure_and_text_relationships() -> None:
    from docintel.manager import ContentInterpreter

    context = DocumentContext(
        metadata=_metadata(),
        blocks=(
            ContentBlock(
                block_id="paragraph-1",
                sequence=0,
                kind="text",
                source=SourceLocation(page_number=1),
                text="See the diagram below.",
                related_block_ids=("figure-1",),
            ),
            ContentBlock(
                block_id="figure-1",
                sequence=1,
                kind="image",
                source=SourceLocation(page_number=1, source_region="figure"),
                asset_id="asset-1",
                caption_block_ids=("caption-1",),
            ),
            ContentBlock(
                block_id="caption-1",
                sequence=2,
                kind="text",
                source=SourceLocation(page_number=1, source_region="caption"),
                text="Figure 1. System overview.",
            ),
            ContentBlock(
                block_id="unrelated-note",
                sequence=3,
                kind="text",
                source=SourceLocation(page_number=2),
                text="An unrelated note.",
            ),
        ),
    )

    records = ContentInterpreter().interpret(context)

    assert len(records) == 2
    assert records[0].record_type == "composite_group"
    assert records[0].block_ids == ("paragraph-1", "figure-1", "caption-1")
    assert records[0].source_locations[0].page_number == 1
    assert records[0].source_locations[2].source_region == "caption"
    assert records[1].record_type == "text_block"
    assert records[1].block_ids == ("unrelated-note",)


def test_interpreter_flags_unresolved_relationships_for_review() -> None:
    from docintel.manager import ContentInterpreter

    context = DocumentContext(
        metadata=_metadata(),
        blocks=(
            ContentBlock(
                block_id="orphan-caption",
                sequence=0,
                kind="text",
                text="Figure caption",
                related_block_ids=("missing-figure",),
            ),
        ),
    )

    record = ContentInterpreter().interpret(context)[0]

    assert record.relationships == ("missing-figure",)
    assert record.requires_human_review
    assert record.attributes["unresolved_relationship_ids"] == ["missing-figure"]



def test_interpreter_attaches_explicit_heading_hierarchy_to_following_content() -> None:
    from docintel.manager import ContentInterpreter

    context = DocumentContext(
        metadata=_metadata(),
        blocks=(
            ContentBlock(
                block_id="h1",
                sequence=0,
                kind="text",
                text="Research report",
                attributes={"semantic_role": "title"},
            ),
            ContentBlock(
                block_id="h2",
                sequence=1,
                kind="text",
                text="Methods",
                attributes={"semantic_role": "heading", "heading_level": 1},
            ),
            ContentBlock(
                block_id="h3",
                sequence=2,
                kind="text",
                text="Participants",
                attributes={"semantic_role": "heading", "heading_level": 2},
            ),
            ContentBlock(
                block_id="body",
                sequence=3,
                kind="text",
                text="Thirty participants were included.",
            ),
            ContentBlock(
                block_id="h4",
                sequence=4,
                kind="text",
                text="Results",
                attributes={"semantic_role": "heading", "heading_level": 1},
            ),
            ContentBlock(
                block_id="body-2",
                sequence=5,
                kind="text",
                text="The results are summarized below.",
            ),
        ),
    )

    records = ContentInterpreter().interpret(context)

    assert records[3].attributes["section_context"] == [
        {"block_id": "h1", "title": "Research report", "level": 1},
        {"block_id": "h2", "title": "Methods", "level": 1},
        {"block_id": "h3", "title": "Participants", "level": 2},
    ]
    assert records[5].attributes["section_context"] == [
        {"block_id": "h1", "title": "Research report", "level": 1},
        {"block_id": "h4", "title": "Results", "level": 1},
    ]


def test_interpreter_preserves_parser_provided_semantic_roles() -> None:
    from docintel.manager import ContentInterpreter

    context = DocumentContext(
        metadata=_metadata(),
        blocks=(
            ContentBlock(
                block_id="document-title",
                sequence=0,
                kind="text",
                text="Annual report",
                attributes={"docling_label": "title"},
            ),
            ContentBlock(
                block_id="section-heading",
                sequence=1,
                kind="text",
                text="Financial performance",
                attributes={"docling_label": "section_header"},
            ),
            ContentBlock(
                block_id="list-entry",
                sequence=2,
                kind="text",
                text="Revenue increased.",
                attributes={"semantic_role": "list_item"},
            ),
            ContentBlock(
                block_id="figure-caption",
                sequence=3,
                kind="text",
                text="Figure 1. Revenue trend.",
                attributes={"docling_label": "caption"},
            ),
        ),
    )

    records = ContentInterpreter().interpret(context)

    assert [record.semantic_roles for record in records] == [
        ("title",),
        ("heading",),
        ("list_item",),
        ("caption",),
    ]
    assert records[1].attributes["member_blocks"][0]["attributes"]["docling_label"] == "section_header"



def test_interpreter_promotes_docling_table_grid_to_record_level() -> None:
    from docintel.manager import ContentInterpreter

    grid = {
        "markdown": "| Name | Score |\\n|---|---|\\n| Ada | 10 |",
        "cells": [
            {"text": "Name", "start_row": 0, "start_col": 0, "column_header": True},
            {"text": "Score", "start_row": 0, "start_col": 1, "column_header": True},
            {"text": "Ada", "start_row": 1, "start_col": 0},
            {"text": "10", "start_row": 1, "start_col": 1},
        ],
    }
    context = DocumentContext(
        metadata=_metadata(),
        blocks=(
            ContentBlock(
                block_id="table-1",
                sequence=0,
                kind="table",
                source=SourceLocation(page_number=2, source_region="table:1"),
                attributes={"table_structure": grid},
            ),
        ),
    )

    record = ContentInterpreter().interpret(context)[0]

    assert record.record_type == "table"
    normalized = record.attributes["tables"][0]
    assert normalized["markdown"] == grid["markdown"]
    assert normalized["schema_version"] == 1
    assert normalized["row_count"] == 2
    assert normalized["column_count"] == 2
    assert normalized["rows"][0]["cells"][0]["text"] == "Name"
    assert normalized["rows"][0]["cells"][0]["is_column_header"] is True
    assert normalized["rows"][1]["cells"][1]["text"] == "10"
    assert record.attributes["member_blocks"][0]["attributes"]["table_structure"] == grid


def test_interpreter_normalizes_csv_and_legacy_rows_without_guessing_headers() -> None:
    from docintel.manager import ContentInterpreter

    context = DocumentContext(
        metadata=_metadata(),
        blocks=(
            ContentBlock(
                block_id="csv-row",
                sequence=0,
                kind="table",
                attributes={"headers": ["Name", "Score"], "values": ["Ada", 10]},
            ),
            ContentBlock(
                block_id="legacy-table",
                sequence=1,
                kind="table",
                attributes={"rows": [["A", "B"], ["1", "2"]]},
            ),
        ),
    )

    records = ContentInterpreter().interpret(context)

    csv_grid = records[0].attributes["tables"][0]
    assert csv_grid["header_row_index"] == 0
    assert csv_grid["rows"][0]["cells"][0]["is_column_header"] is True
    assert csv_grid["rows"][1]["cells"][1]["text"] == "10"

    legacy_grid = records[1].attributes["tables"][0]
    assert legacy_grid["header_row_index"] is None
    assert legacy_grid["rows"][0]["cells"][0]["is_column_header"] is None
    assert legacy_grid["rows"][1]["cells"][1]["text"] == "2"
