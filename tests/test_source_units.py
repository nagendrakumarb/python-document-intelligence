import asyncio
import base64
from io import BytesIO
from pathlib import Path

import fitz
import pytest

from docintel.incremental import (
    run_document_record_pipeline,
    run_pdf_record_pipeline,
)
from docintel.models import (
    ContentBlock,
    DocumentMetadata,
    ExtractedText,
    ExtractionResult,
    SourceLocation,
    metadata_for,
)
from docintel.record_assembler import IncrementalRecordAssembler, RecordBoundary
from docintel.record_checkpoint import RecordCheckpointStore
from docintel.record_spool import RecordUnitSpool
from docintel.source_units import (
    SourceUnit,
    iter_csv_row_units,
    iter_document_source_units,
    iter_excel_row_units,
    iter_pdf_content_block_units,
    iter_pdf_page_units,
    iter_pdf_record_tasks,
    iter_powerpoint_slide_units,
    iter_text_chunk_units,
    iter_word_block_units,
)


class FakePageBackend:
    def __init__(self):
        self.pages = []

    def extract_page(self, path, page_number):
        self.pages.append(page_number)
        return _unit(f"pdf:{page_number}", page_number - 1).extraction


def _unit(unit_id: str, index: int) -> SourceUnit:
    return SourceUnit(
        unit_id=unit_id,
        index=index,
        source_kind="fixture",
        location={"index": index},
        extraction=ExtractionResult(
            metadata=DocumentMetadata(
                source_path="fixture.pdf",
                filename="fixture.pdf",
                extension=".pdf",
                size_bytes=1,
            ),
            content_type="pdf",
        ),
    )


def test_record_assembler_holds_cross_page_record_until_boundary_is_confirmed():
    def detect(units):
        # This fixture record ends only after the second page arrives.
        if len(units) >= 2:
            return (
                RecordBoundary(
                    record_id="record-1",
                    payload={"source_pages": [unit.index + 1 for unit in units[:2]]},
                    consumed_unit_count=2,
                ),
            )
        return ()

    assembler = IncrementalRecordAssembler(detect)
    assert assembler.add(_unit("page-1", 0)) == ()
    assert [unit.unit_id for unit in assembler.pending_units] == ["page-1"]

    tasks = assembler.add(_unit("page-2", 1))
    assert len(tasks) == 1
    assert tasks[0].record_id == "record-1"
    assert tasks[0].unit_ids == ("page-1", "page-2")
    assert tasks[0].payload == {"source_pages": [1, 2]}
    assert tasks[0].next_unit_index == 2
    assert assembler.pending_units == ()


def test_record_assembler_keeps_trailing_units_for_the_next_record():
    def detect(units):
        if len(units) >= 2:
            return (
                RecordBoundary(
                    record_id="record-1",
                    payload={"value": "first"},
                    consumed_unit_count=2,
                ),
            )
        return ()

    assembler = IncrementalRecordAssembler(detect)
    tasks = assembler.add(_unit("unit-1", 0))
    assert tasks == ()
    tasks = assembler.add(_unit("unit-2", 1))
    assert len(tasks) == 1
    assert assembler.pending_units == ()


def test_record_assembler_rejects_invalid_consumed_unit_count():
    assembler = IncrementalRecordAssembler(
        lambda units: (
            RecordBoundary("bad", {}, consumed_unit_count=0),
        )
    )
    with pytest.raises(ValueError, match="consumed_unit_count"):
        assembler.add(_unit("unit-1", 0))


def test_pdf_page_units_extract_one_page_at_a_time_and_skip_completed_pages(tmp_path: Path):
    source = tmp_path / "three-pages.pdf"
    document = fitz.open()
    for page_number in range(3):
        page = document.new_page()
        page.insert_text((72, 72), f"Page {page_number + 1}")
    document.save(source)
    document.close()

    backend = FakePageBackend()
    units = list(
        iter_pdf_page_units(
            source,
            backend=backend,
            completed_unit_ids=frozenset({"pdf:1"}),
        )
    )

    assert backend.pages == [2, 3]
    assert [unit.unit_id for unit in units] == ["pdf:2", "pdf:3"]
    assert [unit.location["page_number"] for unit in units] == [2, 3]
    assert [unit.index for unit in units] == [1, 2]


def test_pdf_page_units_reject_non_pdf_source(tmp_path: Path):
    source = tmp_path / "sample.txt"
    source.write_text("not a PDF", encoding="utf-8")
    with pytest.raises(ValueError, match="PDF source"):
        list(iter_pdf_page_units(source, backend=FakePageBackend()))

 

def test_pending_cross_page_record_can_be_restored_after_pause():
    def detect(units):
        if len(units) >= 2:
            return (
                RecordBoundary(
                    record_id="cross-page",
                    payload={"pages": [1, 2]},
                    consumed_unit_count=2,
                ),
            )
        return ()

    original = IncrementalRecordAssembler(detect)
    original.add(_unit("page-1", 0))
    saved = original.pending_state()

    restored = IncrementalRecordAssembler.from_pending_state(detect, saved)
    assert [unit.unit_id for unit in restored.pending_units] == ["page-1"]
    tasks = restored.add(_unit("page-2", 1))
    assert len(tasks) == 1
    assert tasks[0].unit_ids == ("page-1", "page-2")


def test_async_pdf_record_producer_emits_completed_records(tmp_path: Path):
    source = tmp_path / "two-pages.pdf"
    document = fitz.open()
    for page_number in range(2):
        page = document.new_page()
        page.insert_text((72, 72), f"Page {page_number + 1}")
    document.save(source)
    document.close()

    backend = FakePageBackend()
    events = []

    def detect(units):
        if len(units) == 2:
            return (
                RecordBoundary(
                    record_id="two-page-record",
                    payload={"page_count": 2},
                    consumed_unit_count=2,
                ),
            )
        return ()

    async def collect():
        assembler = IncrementalRecordAssembler(detect, event_callback=events.append)
        return [
            task async for task in iter_pdf_record_tasks(
                source, assembler, backend=backend, progress_callback=events.append
            )
        ]

    tasks = asyncio.run(collect())
    assert len(tasks) == 1
    assert tasks[0].record_id == "two-page-record"
    assert tasks[0].unit_ids == ("pdf:1", "pdf:2")
    assert backend.pages == [1, 2]
    outcomes = {
        event["page"]: event
        for event in events
        if event.get("stage") == "page_processing_outcome"
    }
    assert outcomes[1]["outcome"] == "context_retained_pending_boundary"
    assert outcomes[1]["pending_unit_count"] == 1
    assert outcomes[2]["outcome"] == "records_emitted"
    assert outcomes[2]["records_emitted"] == 1



def test_pdf_record_pipeline_processes_and_checkpoints_records(tmp_path: Path):
    source = tmp_path / "two-pages.pdf"
    document = fitz.open()
    for page_number in range(2):
        page = document.new_page()
        page.insert_text((72, 72), f"Page {page_number + 1}")
    document.save(source)
    document.close()

    checkpoint_path = tmp_path / "progress.json"
    backend = FakePageBackend()
    published = []

    def detect(units):
        if len(units) >= 2:
            return (
                RecordBoundary(
                    record_id="record-from-two-pages",
                    payload={"page_count": 2},
                    consumed_unit_count=2,
                ),
            )
        return ()

    def handler(task):
        return {
            "record_id": task.record_id,
            "source_units": list(task.unit_ids),
            "page_count": task.payload["page_count"],
        }

    async def run():
        return await run_pdf_record_pipeline(
            source,
            checkpoint_path,
            detect,
            handler,
            backend=backend,
            publish=published.append,
        )

    results = asyncio.run(run())
    store = RecordCheckpointStore(checkpoint_path, source)

    assert results == published
    assert results[0]["record_id"] == "record-from-two-pages"
    assert backend.pages == [1, 2]
    assert store.records[0]["record_id"] == "record-from-two-pages"
    assert store.completed_units == {"pdf:1", "pdf:2"}
    assert store.pending_tasks == ()
    assert store.next_unit_index == 2



def test_csv_source_units_stream_logical_rows_and_preserve_headers(tmp_path: Path):
    source = tmp_path / "questions.csv"
    source.write_text(
        'Question,Notes\n"First question","contains, comma"\n'
        '"Second question","line one\nline two"\n',
        encoding="utf-8",
    )

    units = list(iter_csv_row_units(source))

    assert len(units) == 2
    assert units[0].unit_id == "csv:2"
    assert units[0].location["headers"] == ["Question", "Notes"]
    assert units[0].extraction.blocks[0].attributes["values"] == [
        "First question",
        "contains, comma",
    ]
    assert "line one\nline two" in units[1].extraction.full_text


def test_text_source_units_stream_bounded_chunks_without_losing_content(tmp_path: Path):
    source = tmp_path / "large.txt"
    original = "A long text document\nwith several lines and Unicode: café."
    source.write_text(original, encoding="utf-8")

    units = list(iter_text_chunk_units(source, chunk_size=7))

    assert len(units) > 1
    assert "".join(unit.extraction.full_text for unit in units) == original
    assert all(len(unit.extraction.full_text) <= 7 for unit in units)
    assert [unit.index for unit in units] == list(range(len(units)))


def test_text_source_units_reject_invalid_chunk_size(tmp_path: Path):
    source = tmp_path / "sample.txt"
    source.write_text("text", encoding="utf-8")

    with pytest.raises(ValueError, match="chunk_size"):
        list(iter_text_chunk_units(source, chunk_size=0))



def test_excel_source_units_stream_rows_across_worksheets(tmp_path: Path):
    from openpyxl import Workbook

    source = tmp_path / "questions.xlsx"
    workbook = Workbook()
    first = workbook.active
    first.title = "Questions"
    first.append(["Question", "Marks"])
    first.append(["Question one", 2])
    first.append(["Question two", 3])
    second = workbook.create_sheet("Answers")
    second.append(["Question", "Answer"])
    second.append(["Question one", "Option A"])
    workbook.save(source)
    workbook.close()

    units = list(iter_excel_row_units(source))

    assert [unit.unit_id for unit in units] == [
        "excel:Questions:2",
        "excel:Questions:3",
        "excel:Answers:2",
    ]
    assert units[0].location["sheet_name"] == "Questions"
    assert units[0].extraction.blocks[0].attributes["values"] == [
        "Question one",
        2,
    ]
    assert units[2].location["row_number"] == 2



def test_word_source_units_stream_paragraphs_and_tables_in_order(tmp_path: Path):
    from docx import Document

    source = tmp_path / "questions.docx"
    document = Document()
    document.add_paragraph("Question one")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Option"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "A"
    table.cell(1, 1).text = "First"
    document.add_paragraph("Question two")
    document.save(source)

    units = list(iter_word_block_units(source))

    assert [unit.unit_id for unit in units] == [
        "docx:block:0",
        "docx:block:1",
        "docx:block:2",
    ]
    assert units[0].extraction.full_text == "Question one"
    assert units[1].extraction.blocks[0].kind == "table"
    assert units[1].extraction.blocks[0].attributes["rows"][1] == ["A", "First"]
    assert units[2].extraction.full_text == "Question two"


def test_powerpoint_source_units_stream_slides_and_preserve_shapes(tmp_path: Path):
    from pptx import Presentation
    from pptx.util import Inches

    source = tmp_path / "questions.pptx"
    presentation = Presentation()
    first = presentation.slides.add_slide(presentation.slide_layouts[5])
    title = first.shapes.title
    if title is not None:
        title.text = "Question one"
    text = first.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1))
    text.text_frame.text = "Option A"
    second = presentation.slides.add_slide(presentation.slide_layouts[5])
    title = second.shapes.title
    if title is not None:
        title.text = "Question two"
    presentation.save(source)

    units = list(iter_powerpoint_slide_units(source))

    assert [unit.unit_id for unit in units] == [
        "pptx:slide:1",
        "pptx:slide:2",
    ]
    assert "Question one" in units[0].extraction.full_text
    assert "Option A" in units[0].extraction.full_text
    assert units[1].location["slide_number"] == 2


def test_standalone_image_source_unit_preserves_original_visual(tmp_path: Path):
    from PIL import Image

    from docintel.source_units import iter_image_source_units

    source = tmp_path / "diagram.png"
    Image.new("RGB", (32, 24), "white").save(source)
    progress = []
    units = list(iter_image_source_units(source, progress_callback=progress.append))

    assert len(units) == 1
    unit = units[0]
    assert unit.source_kind == "image"
    assert unit.location == {"width": 32, "height": 24, "format": "png"}
    assert unit.extraction.images[0]["mime_type"] == "image/png"
    assert unit.extraction.images[0]["data_base64"]
    assert unit.extraction.blocks[0].kind == "image"
    assert progress[-1]["stage"] == "source_unit_completed"



def test_pdf_content_units_split_page_blocks_and_keep_visual_assets(tmp_path: Path):
    from docintel.source_units import iter_pdf_content_block_units

    source = tmp_path / "one-page.pdf"
    document = fitz.open()
    document.new_page()
    document.save(source)
    document.close()

    metadata = DocumentMetadata(
        source_path=str(source),
        filename=source.name,
        extension=".pdf",
        size_bytes=source.stat().st_size,
    )
    text_one = ContentBlock(
        block_id="question-1",
        sequence=0,
        kind="text",
        source=SourceLocation(page_number=1, source_region="paragraph:1"),
        text="1. First question?",
    )
    visual = ContentBlock(
        block_id="diagram-1",
        sequence=1,
        kind="image",
        source=SourceLocation(page_number=1, source_region="image:1"),
        asset_id="diagram-1",
    )
    text_two = ContentBlock(
        block_id="question-2",
        sequence=2,
        kind="text",
        source=SourceLocation(page_number=1, source_region="paragraph:2"),
        text="2. Second question?",
    )
    extraction = ExtractionResult(
        metadata=metadata,
        content_type="pdf",
        text=(
            ExtractedText("1. First question?", page_number=1),
            ExtractedText("2. Second question?", page_number=1),
        ),
        images=({"id": "diagram-1", "data_base64": "aW1hZ2U="},),
        blocks=(text_one, visual, text_two),
        engine="fixture",
    )

    class OnePageBackend:
        def extract_page(self, path, page_number):
            return extraction

    progress = []
    units = list(
        iter_pdf_content_block_units(
            source, backend=OnePageBackend(), progress_callback=progress.append
        )
    )

    assert [unit.location["block_id"] for unit in units] == [
        "question-1", "diagram-1", "question-2"
    ]
    inspected = [event for event in progress if event["stage"] == "content_block_inspected"]
    completed = next(event for event in progress if event["stage"] == "source_unit_completed")
    assert len(inspected) == 3
    assert completed["page_number"] == 1
    assert completed["engine"] == "fixture"
    assert completed["block_count"] == 3
    assert completed["block_kinds"] == {"text": 2, "image": 1}
    assert completed["image_count"] == 1
    assert completed["ocr_observation_count"] == 0
    assert completed["raw_extraction"]["engine"] == "fixture"
    assert completed["raw_extraction"]["blocks"][0]["text"] == "1. First question?"
    assert completed["raw_extraction"]["images"][0]["data_base64"] == "aW1hZ2U="
    assert "does not establish that OCR was attempted or failed" in completed["detail"]
    assert all("OCR observations=0" in event["detail"] for event in inspected)
    assert "text preview='1. First question?'" in inspected[0]["detail"]
    assert "id='diagram-1'" in inspected[1]["detail"]
    assert [unit.location["page_number"] for unit in units] == [1, 1, 1]
    assert units[1].extraction.images == (
        {"id": "diagram-1", "data_base64": "aW1hZ2U="},
    )
    assert units[0].extraction.text[0].text == "1. First question?"
    assert units[2].extraction.text[0].text == "2. Second question?"



def test_pdf_text_block_preserves_domain_specific_markers_intact(tmp_path: Path):
    from docintel.source_units import iter_pdf_content_block_units

    source = tmp_path / "keyword-questions.pdf"
    document = fitz.open()
    document.new_page()
    document.save(source)
    document.close()
    metadata = DocumentMetadata(
        source_path=str(source), filename=source.name, extension=".pdf",
        size_bytes=source.stat().st_size,
    )
    original = """Question 12
Identify the object.
Q13 State its property."""
    block = ContentBlock(
        block_id="keyword-question-block", sequence=0, kind="text",
        source=SourceLocation(page_number=1), text=original,
    )
    extraction = ExtractionResult(
        metadata=metadata, content_type="pdf", blocks=(block,), engine="fixture",
    )

    class OnePageBackend:
        def extract_page(self, path, page_number):
            return extraction

    units = list(iter_pdf_content_block_units(source, backend=OnePageBackend()))
    assert len(units) == 1
    assert units[0].extraction.blocks[0].text == original
    assert units[0].extraction.full_text == original

def test_pdf_ocr_observations_are_preserved_as_one_source_block(tmp_path: Path):
    from docintel.models import TextObservation
    from docintel.source_units import iter_pdf_content_block_units

    source = tmp_path / "ocr-content.pdf"
    document = fitz.open()
    document.new_page()
    document.save(source)
    document.close()
    metadata = DocumentMetadata(
        source_path=str(source), filename=source.name, extension=".pdf",
        size_bytes=source.stat().st_size,
    )
    original = "1. First item?\nA) Alpha\n2. Second item?\nB) Beta"
    observation = TextObservation(
        text=original, engine="easyocr", confidence=0.91,
        bounding_box=(0.1, 0.2, 0.8, 0.9),
    )
    image_block = ContentBlock(
        block_id="scanned-page-image", sequence=0, kind="image",
        source=SourceLocation(page_number=1, source_region="image:1"),
        asset_id="scan-1", text_observations=(observation,),
    )
    extraction = ExtractionResult(
        metadata=metadata, content_type="pdf",
        images=({"id": "scan-1", "data_base64": "aW1hZ2U="},),
        blocks=(image_block,), engine="fixture",
    )

    class OnePageBackend:
        def extract_page(self, path, page_number):
            return extraction

    units = list(iter_pdf_content_block_units(source, backend=OnePageBackend()))
    assert len(units) == 1
    block = units[0].extraction.blocks[0]
    assert block.text_observations[0].text == original
    assert block.text_observations[0].engine == "easyocr"
    assert block.text_observations[0].confidence == 0.91
    assert block.text_observations[0].bounding_box == (0.1, 0.2, 0.8, 0.9)
    assert units[0].extraction.images[0]["id"] == "scan-1"

def test_pdf_content_block_with_multiple_logical_records_is_not_domain_split(tmp_path: Path):
    from docintel.source_units import iter_pdf_content_block_units

    source = tmp_path / "multi-record-block.pdf"
    document = fitz.open()
    document.new_page()
    document.save(source)
    document.close()
    metadata = DocumentMetadata(
        source_path=str(source), filename=source.name, extension=".pdf",
        size_bytes=source.stat().st_size,
    )
    original = "1. First record?\nA) One\nB) Two\n2. Second record?\nA) Three\nB) Four"
    combined = ContentBlock(
        block_id="combined-records", sequence=0, kind="text",
        source=SourceLocation(page_number=1, source_region="paragraph:1"),
        text=original,
    )
    extraction = ExtractionResult(
        metadata=metadata, content_type="pdf", blocks=(combined,), engine="fixture",
    )

    class OnePageBackend:
        def extract_page(self, path, page_number):
            return extraction

    units = list(iter_pdf_content_block_units(source, backend=OnePageBackend()))
    assert len(units) == 1
    assert units[0].extraction.blocks[0].text == original
    assert units[0].unit_id.endswith(":block:0")
    assert units[0].index == 0

def test_document_source_dispatcher_routes_text_and_csv_without_domain_assumptions(
    tmp_path: Path,
):
    text_source = tmp_path / "report.md"
    text_source.write_text("""# Annual report
Revenue increased.""", encoding="utf-8")
    csv_source = tmp_path / "data.csv"
    csv_source.write_text("""Name,Value
Revenue,42
""", encoding="utf-8")

    text_units = list(iter_document_source_units(text_source, text_chunk_size=12))
    csv_units = list(iter_document_source_units(csv_source))

    assert text_units
    assert all(unit.source_kind == "text_chunk" for unit in text_units)
    assert "".join(unit.extraction.full_text for unit in text_units) == (
        """# Annual report
Revenue increased."""
    )
    assert len(csv_units) == 1
    assert csv_units[0].source_kind == "csv_row"
    assert csv_units[0].extraction.blocks[0].attributes["headers"] == [
        "Name",
        "Value",
    ]


def test_document_source_dispatcher_reports_unsupported_progressive_formats(
    tmp_path: Path,
):
    source = tmp_path / "legacy.doc"
    source.write_bytes(b"legacy Word document")

    with pytest.raises(ValueError, match="No progressive source-unit adapter"):
        list(iter_document_source_units(source))



def test_progressive_table_adapters_share_interpreted_cell_grid(tmp_path: Path):
    from docx import Document
    from openpyxl import Workbook
    from pptx import Presentation
    from pptx.util import Inches

    from docintel.manager import ContentInterpreter
    from docintel.models import DocumentContext

    sources = {}

    csv_source = tmp_path / "table.csv"
    csv_source.write_text("""Name,Score
Ada,10
""", encoding="utf-8")
    sources["csv"] = csv_source

    excel_source = tmp_path / "table.xlsx"
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["Name", "Score"])
    worksheet.append(["Ada", 10])
    workbook.save(excel_source)
    workbook.close()
    sources["excel"] = excel_source

    word_source = tmp_path / "table.docx"
    document = Document()
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Name"
    table.cell(0, 1).text = "Score"
    table.cell(1, 0).text = "Ada"
    table.cell(1, 1).text = "10"
    document.save(word_source)
    sources["word"] = word_source

    powerpoint_source = tmp_path / "table.pptx"
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    slide.shapes.add_table(
        2, 2, Inches(1), Inches(1), Inches(5), Inches(2)
    )
    ppt_table = slide.shapes[-1].table
    for row_index, row in enumerate((("Name", "Score"), ("Ada", "10"))):
        for column_index, value in enumerate(row):
            ppt_table.cell(row_index, column_index).text = value
    presentation.save(powerpoint_source)
    sources["powerpoint"] = powerpoint_source

    for format_name, source in sources.items():
        units = list(iter_document_source_units(source))
        table_blocks = [
            block
            for unit in units
            for block in unit.extraction.blocks
            if block.kind == "table"
        ]
        assert table_blocks, format_name
        block = table_blocks[0]
        context = DocumentContext(
            metadata=units[0].extraction.metadata,
            blocks=(block,),
        )
        record = ContentInterpreter().interpret(context)[0]
        grid = record.attributes["tables"][0]

        assert grid["schema_version"] == 1, format_name
        assert grid["row_count"] == 2, format_name
        assert grid["column_count"] == 2, format_name
        assert grid["rows"][1]["cells"][0]["text"] == "Ada", format_name
        assert grid["rows"][1]["cells"][1]["text"] == "10", format_name
        if format_name in {"csv", "excel"}:
            assert grid["header_row_index"] == 0, format_name
            assert grid["rows"][0]["cells"][0]["is_column_header"] is True
        else:
            assert grid["header_row_index"] is None, format_name
            assert grid["rows"][0]["cells"][0]["is_column_header"] is None



def test_generic_document_pipeline_processes_and_resumes_csv_records(tmp_path: Path):
    source = tmp_path / "records.csv"
    source.write_text("""Name,Value
Ada,10
Grace,20
""", encoding="utf-8")
    checkpoint_path = tmp_path / "generic-progress.json"

    def detect(units):
        if not units:
            return ()
        unit = units[0]
        return (
            RecordBoundary(
                record_id=f"record:{unit.unit_id}",
                payload={"text": unit.extraction.full_text},
                consumed_unit_count=1,
            ),
        )

    handled = []

    def handler(task):
        result = {
            "record_id": task.record_id,
            "text": task.payload["text"],
        }
        handled.append(result)
        return result

    async def run():
        return await run_document_record_pipeline(
            source,
            checkpoint_path,
            detect,
            handler,
            queue_capacity=1,
        )

    first_results = asyncio.run(run())
    second_results = asyncio.run(run())
    store = RecordCheckpointStore(checkpoint_path, source)

    assert len(first_results) == 2
    assert [item["record_id"] for item in first_results] == [
        "record:csv:2",
        "record:csv:3",
    ]
    assert second_results == []
    assert len(handled) == 2
    assert store.completed_units == {"csv:2", "csv:3"}
    assert store.pending_tasks == ()



def test_generic_question_pipeline_processes_word_paragraph_records(tmp_path: Path):
    from docx import Document

    from docintel.incremental import run_document_question_pipeline

    source = tmp_path / "questions.docx"
    document = Document()
    document.add_paragraph("Question 1: What is the first value?")
    document.add_paragraph("A. One")
    document.add_paragraph("B. Two")
    document.add_paragraph("Answer: A")
    document.add_paragraph("Question 2: What is the second value?")
    document.add_paragraph("A. Three")
    document.add_paragraph("B. Four")
    document.add_paragraph("Answer: B")
    document.save(source)

    def handler(task):
        return {"record_id": task.record_id, **task.payload}

    async def run():
        return await run_document_question_pipeline(
            source,
            tmp_path / "questions-progress.json",
            handler,
        )

    results = asyncio.run(run())

    assert len(results) == 2
    assert "Question 1" in results[0]["text"]
    assert "Question 2" in results[1]["text"]



def test_generic_question_pipeline_recognizes_csv_question_cells(tmp_path: Path):
    from docintel.incremental import run_document_question_pipeline

    source = tmp_path / "questions.csv"
    source.write_text("""Question,Option A,Option B,Answer
Question 1: First question?,One,Two,A
Question 2: Second question?,Three,Four,B
""", encoding="utf-8")

    def handler(task):
        return {"record_id": task.record_id, **task.payload}

    async def run():
        return await run_document_question_pipeline(
            source,
            tmp_path / "csv-questions-progress.json",
            handler,
        )

    results = asyncio.run(run())

    assert len(results) == 2
    assert "First question?" in results[0]["text"]
    assert "Second question?" in results[1]["text"]


def test_assembler_reports_retained_context_and_confirmed_record_boundary():
    events = []

    def detect(units):
        if len(units) < 2:
            return ()
        return (RecordBoundary("record:two-units", {"text": "joined"}, 2),)

    assembler = IncrementalRecordAssembler(detect, event_callback=events.append)
    assert assembler.add(_unit("source:1", 0)) == ()
    tasks = assembler.add(_unit("source:2", 1))

    assert len(tasks) == 1
    assert tasks[0].record_id == "record:two-units"
    stages = [event["stage"] for event in events]
    assert "source_unit_accepted_by_assembler" in stages
    assert "record_boundary_not_yet_confirmed" in stages
    boundary = next(event for event in events if event["stage"] == "record_boundary_emitted")
    assert boundary["record_id"] == "record:two-units"
    assert boundary["unit_ids"] == ["source:1", "source:2"]


def test_assembler_reports_trailing_context_deferred_without_finalizer():
    events = []
    assembler = IncrementalRecordAssembler(lambda units: (), event_callback=events.append)
    assembler.add(_unit("source:pending", 0))

    assert assembler.flush() == ()
    deferred = [event for event in events if event["stage"] == "record_finalizer_deferred"]
    assert len(deferred) == 1
    assert deferred[0]["reason"].startswith("no finalizer configured")
    assert [unit.unit_id for unit in assembler.pending_units] == ["source:pending"]


def test_pdf_finalizer_records_are_included_in_last_page_terminal_outcome(tmp_path: Path):
    source = tmp_path / "one-page.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Trailing question context")
    document.save(source)
    document.close()
    events = []

    def detect(units):
        return ()

    def finalize(units):
        if not units:
            return None
        return RecordBoundary(
            record_id="finalized-at-end",
            payload={"text": "Trailing question context"},
            consumed_unit_count=len(units),
        )

    async def collect():
        assembler = IncrementalRecordAssembler(
            detect, finalizer=finalize, event_callback=events.append
        )
        return [
            task async for task in iter_pdf_record_tasks(
                source, assembler, backend=FakePageBackend(), progress_callback=events.append
            )
        ]

    tasks = asyncio.run(collect())
    assert [task.record_id for task in tasks] == ["finalized-at-end"]
    outcome = next(
        event for event in events if event.get("stage") == "page_processing_outcome"
    )
    assert outcome["page"] == 1
    assert outcome["outcome"] == "records_emitted"
    assert outcome["records_emitted"] == 1


def test_stateful_boundary_policy_receives_each_unit_once_and_restores_state():
    class Policy:
        def __init__(self):
            self.seen = 0
            self.feed_ids = []

        def feed(self, unit):
            self.seen += 1
            self.feed_ids.append(unit.unit_id)
            if self.seen == 2:
                return (RecordBoundary("stateful-record", {"units": self.feed_ids.copy()}, 2),)
            return ()

        def finish(self):
            return None

        def snapshot(self):
            return {"seen": self.seen, "feed_ids": list(self.feed_ids)}

        def restore(self, state):
            self.seen = state["seen"]
            self.feed_ids = list(state["feed_ids"])

    policy = Policy()
    assembler = IncrementalRecordAssembler(policy)
    assert assembler.add(_unit("stateful:1", 0)) == ()
    state = assembler.pending_state()

    restored_policy = Policy()
    restored = IncrementalRecordAssembler.from_pending_state(restored_policy, state)
    tasks = restored.add(_unit("stateful:2", 1))

    assert len(tasks) == 1
    assert tasks[0].record_id == "stateful-record"
    assert tasks[0].unit_ids == ("stateful:1", "stateful:2")
    assert restored_policy.feed_ids == ["stateful:1", "stateful:2"]
    assert restored.pending_units == ()


def test_stateful_boundary_policy_finish_can_finalize_without_legacy_finalizer():
    class Policy:
        def __init__(self):
            self.seen = 0

        def feed(self, unit):
            self.seen += 1
            return ()

        def finish(self):
            return RecordBoundary("final-stateful", {"count": self.seen}, self.seen)

        def snapshot(self):
            return {"seen": self.seen}

        def restore(self, state):
            self.seen = state["seen"]

    assembler = IncrementalRecordAssembler(Policy())
    assembler.add(_unit("stateful:tail", 0))

    tasks = assembler.flush()

    assert len(tasks) == 1
    assert tasks[0].record_id == "final-stateful"



def test_spooled_stateful_assembler_restores_without_loading_pending_payloads(tmp_path: Path):
    class Policy:
        def __init__(self):
            self.seen = 0

        def feed(self, unit):
            self.seen += 1
            if self.seen == 2:
                return (RecordBoundary("spooled-record", {"record_units": 2}, 2),)
            return ()

        def finish(self):
            return None

        def snapshot(self):
            return {"seen": self.seen}

        def restore(self, state):
            self.seen = state["seen"]

    spool = RecordUnitSpool(tmp_path / "record-spool" / "active")
    first_policy = Policy()
    assembler = IncrementalRecordAssembler(first_policy, spool=spool)
    assert assembler.add(_unit("spooled:1", 0)) == ()
    pending = assembler.pending_state()

    assert pending["units"] == []
    assert len(pending["spooled_unit_refs"]) == 1
    assert len(list(spool.iter_units())) == 1

    restored_spool = RecordUnitSpool(pending["spool_directory"])
    restored_policy = Policy()
    restored = IncrementalRecordAssembler.from_pending_state(
        restored_policy, pending, spool=restored_spool
    )
    tasks = restored.add(_unit("spooled:2", 1))

    assert len(tasks) == 1
    task = tasks[0]
    assert task.record_id == "spooled-record"
    assert task.unit_ids == ("spooled:1", "spooled:2")
    assert task.source_spool_directory != str(spool.directory)
    assert [unit.unit_id for unit in RecordUnitSpool(task.source_spool_directory).iter_units()] == [
        "spooled:1",
        "spooled:2",
    ]
    assert restored.pending_state()["spooled_unit_refs"] == []
    restored.checkpoint_saved()


def test_record_commit_clears_only_its_spool_after_durable_checkpoint(tmp_path: Path):
    source = tmp_path / "source.txt"
    source.write_text("source", encoding="utf-8")
    spool = RecordUnitSpool(tmp_path / "record-spool" / "record-one")
    spool.append(_unit("spooled:one", 0))
    checkpoint = RecordCheckpointStore(tmp_path / "progress.json", source)

    checkpoint.enqueue_task({
        "record_id": "record-one",
        "unit_ids": ["spooled:one"],
        "payload": {"text": "one"},
        "next_unit_index": 1,
        "source_spool_directory": str(spool.directory),
    })
    checkpoint.commit_record(
        "record-one",
        ["spooled:one"],
        {"accepted": True},
        1,
        str(spool.directory),
    )

    assert len(spool) == 0
    assert checkpoint.pending_tasks == ()
    assert checkpoint.records[0]["payload"] == {"accepted": True}



def test_generic_pipeline_uses_disk_spool_for_stateful_record_policy(tmp_path: Path):
    source = tmp_path / "stream.csv"
    source.write_text("name,value\nAda,10\nGrace,20\n", encoding="utf-8")
    checkpoint_path = tmp_path / "spooled-progress.json"
    observed_spool_directories = []

    class TwoRowPolicy:
        def __init__(self):
            self.seen = 0

        def feed(self, unit):
            self.seen += 1
            if self.seen == 2:
                return (RecordBoundary("two-row-record", {"row_count": 2}, 2),)
            return ()

        def finish(self):
            return None

        def snapshot(self):
            return {"seen": self.seen}

        def restore(self, state):
            self.seen = state["seen"]

    def handler(task):
        assert task.source_spool_directory is not None
        spool = RecordUnitSpool(task.source_spool_directory)
        units = list(spool.iter_units())
        observed_spool_directories.append(task.source_spool_directory)
        return {
            "record_id": task.record_id,
            "source_unit_ids": [unit.unit_id for unit in units],
            "source_text": [unit.extraction.full_text for unit in units],
        }

    async def run():
        return await run_document_record_pipeline(
            source,
            checkpoint_path,
            TwoRowPolicy(),
            handler,
        )

    results = asyncio.run(run())

    assert len(results) == 1
    assert results[0]["record_id"] == "two-row-record"
    assert results[0]["source_unit_ids"] == ["csv:2", "csv:3"]
    assert len(results[0]["source_text"]) == 2
    assert observed_spool_directories
    assert len(RecordUnitSpool(observed_spool_directories[0])) == 0



def test_spooled_stateful_boundary_closes_prefix_and_retains_next_record(tmp_path: Path):
    class TwoRecordPolicy:
        def __init__(self):
            self.count = 0

        def feed(self, unit):
            self.count += 1
            if unit.unit_id == "record:next":
                return (RecordBoundary("record:first", {"closed": True}, 2),)
            return ()

        def finish(self):
            return None

        def snapshot(self):
            return {"count": self.count}

        def restore(self, state):
            self.count = state["count"]

    first_spool = RecordUnitSpool(tmp_path / "spools" / "active")
    assembler = IncrementalRecordAssembler(TwoRecordPolicy(), spool=first_spool)
    assembler.add(_unit("record:first:page1", 0))
    assembler.add(_unit("record:first:page2", 1))
    tasks = assembler.add(_unit("record:next", 2))

    assert len(tasks) == 1
    task = tasks[0]
    assert task.unit_ids == ("record:first:page1", "record:first:page2")
    assert [unit.unit_id for unit in RecordUnitSpool(task.source_spool_directory).iter_units()] == [
        "record:first:page1",
        "record:first:page2",
    ]
    pending = assembler.pending_state()
    assert [item["unit_id"] for item in pending["spooled_unit_refs"]] == ["record:next"]
    assert pending["spool_directory"] == str(first_spool.directory)
    assembler.checkpoint_saved()
    assert [unit.unit_id for unit in RecordUnitSpool(pending["spool_directory"]).iter_units()] == [
        "record:next",
    ]

    RecordUnitSpool(task.source_spool_directory).clear()
    assert [unit.unit_id for unit in RecordUnitSpool(pending["spool_directory"]).iter_units()] == [
        "record:next",
    ]

class FakeVisualPageBackend:
    def __init__(self, metadata, page_images, page_boxes=None):
        self.metadata = metadata
        self.page_images = page_images
        self.page_boxes = page_boxes or {}
        self.pages = []

    def extract_page(self, path, page_number):
        from docintel.models import ContentBlock

        self.pages.append(page_number)
        image = self.page_images[page_number - 1]
        output = BytesIO()
        image.save(output, format="PNG")
        asset_id = f"visual-{page_number}"
        box = self.page_boxes.get(
            page_number, (20.0, 10.0, 575.0, 790.0)
        )
        block = ContentBlock(
            block_id=asset_id,
            sequence=0,
            kind="image",
            source=SourceLocation(
                page_number=page_number,
                bounding_box=box,
                coordinate_space="page",
                coordinate_origin="TOPLEFT",
            ),
            asset_id=asset_id,
        )
        return ExtractionResult(
            metadata=self.metadata,
            content_type="pdf",
            images=({
                "id": asset_id,
                "mime_type": "image/png",
                "data_base64": base64.b64encode(output.getvalue()).decode("ascii"),
            },),
            blocks=(block,),
            engine="visual_fixture",
        )


def _two_page_pdf(path, count=2):
    document = fitz.open()
    for _ in range(count):
        document.new_page(width=595, height=842)
    document.save(path)
    document.close()


def test_pdf_stream_emits_reconstructed_visual_and_retains_original_fragments(tmp_path: Path):
    pytest.importorskip("cv2")
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    pytest.importorskip("cv2")
    import random

    source = tmp_path / "split-visual.pdf"
    _two_page_pdf(source)
    rng = random.Random(20261223)
    original = Image.new("RGB", (600, 900), "white")
    draw = ImageDraw.Draw(original)
    for _ in range(220):
        x, y = rng.randrange(600), rng.randrange(900)
        radius = rng.randrange(3, 15)
        draw.ellipse(
            (x-radius, y-radius, x+radius, y+radius),
            fill=tuple(rng.randrange(220) for _ in range(3)),
        )
    first = original.crop((0, 0, 600, 560))
    second = original.crop((0, 340, 600, 900))
    backend = FakeVisualPageBackend(
        metadata_for(source), [first, second],
        {1: (20, 100, 575, 790), 2: (20, 10, 575, 700)},
    )

    units = list(iter_pdf_content_block_units(source, backend=backend))

    assert backend.pages == [1, 2]
    assert [unit.location["page_number"] for unit in units
            if unit.source_kind == "pdf_content_block"] == [1, 2]
    composites = [unit for unit in units
                  if unit.source_kind == "cross_page_visual_composite"]
    assert len(composites) == 1
    composite = composites[0]
    assert composite.extraction.images[0]["data_base64"]
    block = composite.extraction.blocks[0]
    assert block.kind == "composite"
    assert block.attributes["original_fragments_preserved"] is True
    assert block.attributes["source_pages"] == [1, 2]
    assert block.attributes["fragment_ids"] == ["p1:visual-1", "p2:visual-2"]


def test_pdf_stream_emits_review_candidate_when_continuity_cannot_be_proved(tmp_path: Path):
    Image = pytest.importorskip("PIL.Image")
    source = tmp_path / "uncertain-visual.pdf"
    _two_page_pdf(source)
    backend = FakeVisualPageBackend(
        metadata_for(source),
        [Image.new("RGB", (500, 500), "white"),
         Image.new("RGB", (500, 500), "white")],
        {1: (20, 100, 575, 790), 2: (20, 10, 575, 700)},
    )

    units = list(iter_pdf_content_block_units(source, backend=backend))

    reviews = [unit for unit in units
               if unit.source_kind == "cross_page_visual_review"]
    assert len(reviews) == 1
    block = reviews[0].extraction.blocks[0]
    assert block.attributes["requires_human_review"] is True
    assert block.attributes["original_fragments_preserved"] is True
    assert reviews[0].extraction.images == ()


def test_pdf_visual_stream_reloads_predecessor_context_on_resume(tmp_path: Path):
    Image = pytest.importorskip("PIL.Image")
    source = tmp_path / "resume-visual.pdf"
    _two_page_pdf(source, count=3)
    image = Image.new("RGB", (500, 500), "white")
    backend = FakeVisualPageBackend(
        metadata_for(source), [image, image, image],
        {
            1: (20, 100, 575, 790),
            2: (20, 10, 575, 790),
            3: (20, 10, 575, 700),
        },
    )

    units = list(iter_pdf_content_block_units(
        source, backend=backend, start_page=2
    ))

    assert backend.pages == [1, 2, 3]
    assert not any(
        unit.source_kind == "pdf_content_block"
        and unit.location["page_number"] == 1
        for unit in units
    )
    review_pairs = [
        unit.location["source_pages"] for unit in units
        if unit.source_kind == "cross_page_visual_review"
    ]
    assert [1, 2] in review_pairs
    assert [2, 3] in review_pairs

def test_pdf_stream_recovers_original_embedded_image_spanning_pages(tmp_path: Path):
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    source = tmp_path / "embedded-image-spans-pages.pdf"
    _two_page_pdf(source)
    document = fitz.open(source)
    first_page = document[0]
    second_page = document[1]

    image = Image.new("RGB", (500, 900), "white")
    draw = ImageDraw.Draw(image)
    for y in range(0, 900, 25):
        draw.line((0, y, 500, (y * 7) % 500), fill=(20, 30, 180), width=3)
    image_buffer = BytesIO()
    image.save(image_buffer, format="PNG")
    image_bytes = image_buffer.getvalue()

    xref = first_page.insert_image(
        fitz.Rect(50, 100, 550, 1000), stream=image_bytes
    )
    second_page.insert_image(
        fitz.Rect(50, -742, 550, 158), xref=xref
    )
    output_pdf = tmp_path / "embedded-image-spans-pages-with-content.pdf"
    document.save(output_pdf)
    document.close()
    output_pdf.replace(source)

    events = []
    units = list(iter_pdf_content_block_units(
        source, backend=FakePageBackend(), progress_callback=events.append
    ))

    recovered = [
        unit for unit in units
        if unit.source_kind == "cross_page_visual_composite"
    ]
    assert len(recovered) == 1
    block = recovered[0].extraction.blocks[0]
    assert block.attributes["reconstruction_method"] == "shared_pdf_image_xref"
    assert block.attributes["source_xref"] == xref
    assert block.attributes["source_pages"] == [1, 2]
    assert block.attributes["requires_human_review"] is False
    assert recovered[0].extraction.images[0]["data_base64"]
    assert any(
        event.get("stage") == "cross_page_visual_reconstructed"
        and event.get("source_xref") == xref
        for event in events
    )


def test_repeated_embedded_image_not_spanning_page_edges_is_not_merged(tmp_path: Path):
    Image = pytest.importorskip("PIL.Image")
    source = tmp_path / "repeated-logo.pdf"
    _two_page_pdf(source)
    document = fitz.open(source)
    first_page = document[0]
    second_page = document[1]
    image_buffer = BytesIO()
    Image.new("RGB", (100, 100), "blue").save(image_buffer, format="PNG")
    xref = first_page.insert_image(
        fitz.Rect(40, 40, 140, 140), stream=image_buffer.getvalue()
    )
    second_page.insert_image(fitz.Rect(40, 40, 140, 140), xref=xref)
    output_pdf = tmp_path / "repeated-logo-with-content.pdf"
    document.save(output_pdf)
    document.close()
    output_pdf.replace(source)

    units = list(iter_pdf_content_block_units(
        source, backend=FakePageBackend()
    ))

    assert not any(
        unit.source_kind == "cross_page_visual_composite"
        for unit in units
    )



def test_pdf_source_unit_indices_remain_ordered_after_more_than_one_thousand_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    from docintel import source_units

    source = tmp_path / "many-blocks.pdf"
    document = fitz.open()
    document.new_page()
    document.new_page()
    document.save(source)
    document.close()

    metadata = metadata_for(source)
    first_page_blocks = tuple(
        ContentBlock(
            block_id=f"page-1-block-{index}",
            sequence=index,
            kind="text",
            source=SourceLocation(page_number=1),
            text=f"Content block {index}",
        )
        for index in range(1_002)
    )
    second_page_block = ContentBlock(
        block_id="page-2-block-0",
        sequence=0,
        kind="text",
        source=SourceLocation(page_number=2),
        text="Second page",
    )

    class ManyBlockBackend:
        def extract_page(self, path, page_number):
            blocks = first_page_blocks if page_number == 1 else (second_page_block,)
            return ExtractionResult(
                metadata=metadata,
                content_type="pdf",
                blocks=blocks,
                engine="fixture",
            )

    def boundary_units(
        source_path, first_page, second_page, first_units, second_units,
        progress_callback=None,
    ):
        return source_units._order_cross_page_units(
            [_unit("boundary-visual-1", 0), _unit("boundary-visual-2", 1)],
            second_page,
        )

    monkeypatch.setattr(source_units, "_cross_page_visual_units", boundary_units)
    units = list(iter_pdf_content_block_units(source, backend=ManyBlockBackend()))

    indices = [unit.index for unit in units]
    assert len(units) == 1_005
    assert all(indices[index + 1] > indices[index] for index in range(len(indices) - 1))
    ids = [unit.unit_id for unit in units]
    assert ids[0] == "pdf:1:block:0"
    assert ids[1_001] == "pdf:1:block:1001"
    assert ids[1_002:1_004] == ["boundary-visual-1", "boundary-visual-2"]
    assert ids[-1] == "pdf:2:block:0"
