"""End-to-end regression for several visual reviews at one PDF page boundary."""

import asyncio
import base64
import itertools
import json
from dataclasses import replace
from io import BytesIO

import fitz
import pytest

from docintel.incremental import run_pdf_record_pipeline
from docintel.models import ContentBlock, ExtractionResult, SourceLocation, metadata_for
from docintel.record_assembler import IncrementalRecordAssembler, RecordBoundary
from docintel.record_checkpoint import RecordCheckpointStore
from docintel.source_units import iter_pdf_content_block_units


def make_pdf(path):
    image = pytest.importorskip("PIL.Image")
    document = fitz.open()
    boxes = [
        [(20, 100, 575, 790)],
        [(20, 10, 280, 700), (300, 10, 575, 700)],
    ]
    for page_index, page_boxes in enumerate(boxes):
        page = document.new_page(width=595, height=842)
        for image_index, box in enumerate(page_boxes):
            buffer = BytesIO()
            image.new("RGB", (100, 100), (240 - page_index, 240 - image_index, 240)).save(
                buffer, format="PNG"
            )
            page.insert_image(fitz.Rect(box), stream=buffer.getvalue(), keep_proportion=False)
    document.save(path)
    document.close()


class PdfImageBackend:
    """Extract real embedded PDF image bytes into the normal backend contract."""

    def extract_page(self, path, page_number):
        blocks = []
        images = []
        with fitz.open(path) as document:
            page = document[page_number - 1]
            for index, item in enumerate(page.get_image_info(xrefs=True)):
                asset_id = f"p{page_number}-image-{index}"
                image = document.extract_image(item["xref"])["image"]
                images.append({
                    "id": asset_id,
                    "mime_type": "image/png",
                    "data_base64": base64.b64encode(image).decode("ascii"),
                })
                blocks.append(ContentBlock(
                    block_id=f"#/pictures/{index + (13 if page_number == 1 else 0)}",
                    sequence=index,
                    kind="image",
                    source=SourceLocation(
                        page_number=page_number,
                        bounding_box=tuple(item["bbox"]),
                        coordinate_space="page",
                        coordinate_origin="TOPLEFT",
                    ),
                    asset_id=asset_id,
                ))
        return ExtractionResult(
            metadata=metadata_for(path), content_type="pdf", engine="pymupdf-test",
            blocks=tuple(blocks), images=tuple(images),
        )


def no_boundary(units):
    return ()


def finish(units):
    return RecordBoundary(
        "all-source-content",
        {
            "ids": [unit.unit_id for unit in units],
            "indices": [unit.index for unit in units],
            "kinds": [unit.source_kind for unit in units],
            "locations": [unit.location for unit in units],
            "images": [list(unit.extraction.images) for unit in units],
        },
        len(units),
    )


def run_pipeline(source, checkpoint, callback):
    return asyncio.run(run_pdf_record_pipeline(
        source, checkpoint, no_boundary, lambda task: task.payload,
        backend=PdfImageBackend(), progress_callback=callback, finalizer=finish,
    ))


def test_multiple_real_pdf_visual_reviews_survive_assembly_and_resume(tmp_path):
    source = tmp_path / "visual-boundary.pdf"
    make_pdf(source)
    units = list(iter_pdf_content_block_units(source, backend=PdfImageBackend()))
    indices = [unit.index for unit in units]
    assert all(a < b for a, b in itertools.pairwise(indices))
    reviews = [unit for unit in units if unit.source_kind == "cross_page_visual_review"]
    assert len(reviews) == 2
    assert [unit.location["fragment_ids"] for unit in reviews] == [
        ["p1:#/pictures/13", "p2:#/pictures/0"],
        ["p1:#/pictures/13", "p2:#/pictures/1"],
    ]
    assert all(unit.extraction.blocks[0].attributes["requires_human_review"] for unit in reviews)

    events = []
    complete = run_pipeline(source, tmp_path / "complete.json", events.append)
    assert len(complete) == 1
    assert complete[0]["ids"] == [unit.unit_id for unit in units]
    assert complete[0]["indices"] == indices
    assert sum(len(images) for images in complete[0]["images"]) == 3
    assert len([e for e in events if e.get("stage") == "cross_page_visual_review_required"]) == 2

    checkpoint = tmp_path / "resume.json"
    paused_events = []

    def pause(event):
        paused_events.append(event)
        if (event.get("stage") == "record_boundary_evaluation_started"
                and event.get("page") == 2):
            raise RuntimeError("test pause at page boundary")

    with pytest.raises(RuntimeError, match="test pause"):
        run_pipeline(source, checkpoint, pause)
    saved = RecordCheckpointStore(checkpoint, source)
    assert saved.next_unit_index == 1
    assert saved.pending_record["next_unit_index"] == units[0].index + 1

    resumed_events = []
    resumed = run_pipeline(source, checkpoint, resumed_events.append)
    assert json.dumps(resumed, sort_keys=True) == json.dumps(complete, sort_keys=True)
    accepted = [event for event in paused_events + resumed_events
                if event.get("stage") == "source_unit_accepted_by_assembler"]
    assert [event["unit_id"] for event in accepted] == complete[0]["ids"]
    assert [event["index"] for event in accepted] == indices
    assert any(e.get("stage") == "cross_page_visual_review_required" for e in resumed_events)


def test_order_violation_reports_incoming_and_previous_identity(tmp_path):
    source = tmp_path / "ordering.pdf"
    make_pdf(source)
    units = list(iter_pdf_content_block_units(source, backend=PdfImageBackend()))
    assembler = IncrementalRecordAssembler(no_boundary)
    assembler.add(units[0])
    assembler.add(units[1])
    with pytest.raises(ValueError, match="expected_min_index") as error:
        assembler.add(units[1])
    assert units[1].unit_id in str(error.value)
    assert f"'incoming_index': {units[1].index}" in str(error.value)


def test_legacy_boundary_collision_reports_exact_indices(tmp_path):
    source = tmp_path / "legacy-boundary.pdf"
    make_pdf(source)
    units = list(iter_pdf_content_block_units(source, backend=PdfImageBackend()))
    reviews = [unit for unit in units if unit.source_kind == "cross_page_visual_review"]
    assert len(reviews) == 2
    # The older runtime assigned this same index to every page-2 association.
    legacy_index = 1 * 1_000_000 - 1
    assembler = IncrementalRecordAssembler(no_boundary)
    assembler.add(units[0])
    assembler.add(replace(reviews[0], index=legacy_index))
    with pytest.raises(ValueError, match="expected_min_index") as error:
        assembler.add(replace(reviews[1], index=legacy_index))
    assert "'incoming_index': 999999" in str(error.value)
    assert "'expected_min_index': 1000000" in str(error.value)
    assert reviews[0].unit_id in str(error.value)
    assert reviews[1].unit_id in str(error.value)



def test_resume_predecessor_page_is_reported_as_context_not_new_progress(tmp_path):
    source = tmp_path / "visual-context.pdf"
    make_pdf(source)
    events = []

    list(iter_pdf_content_block_units(
        source,
        backend=PdfImageBackend(),
        start_page=2,
        progress_callback=events.append,
    ))

    assert any(
        event.get("stage") == "source_page_context_started"
        and event.get("context_page") == 1
        and event.get("context_only") is True
        and event.get("completed") == 1
        for event in events
    )
    assert any(
        event.get("stage") == "source_page_context_completed"
        and event.get("context_page") == 1
        for event in events
    )
    assert any(
        event.get("stage") == "source_unit_started"
        and event.get("page_number") == 2
        for event in events
    )
    assert not any(
        event.get("stage") == "source_unit_started"
        and event.get("page_number") == 1
        for event in events
    )



def test_duplicate_docling_picture_references_emit_one_cross_page_association(tmp_path, monkeypatch):
    from docintel import source_units
    from docintel.cross_page_visuals import VisualAssociation

    source = tmp_path / "duplicate-picture-references.pdf"
    make_pdf(source)
    original = PdfImageBackend.extract_page

    def repeated_reference(self, path, page_number):
        extraction = original(self, path, page_number)
        if page_number == 1 and extraction.blocks:
            repeated = extraction.blocks[0]
            extraction = ExtractionResult(
                metadata=extraction.metadata,
                content_type=extraction.content_type,
                images=extraction.images,
                blocks=(repeated, repeated, *extraction.blocks[1:]),
                engine=extraction.engine,
            )
        return extraction

    monkeypatch.setattr(PdfImageBackend, "extract_page", repeated_reference)
    monkeypatch.setattr(
        source_units,
        "associate_visual_fragments",
        lambda first, second: VisualAssociation(
            "review_required", 0.2, (first.fragment_id, second.fragment_id),
            "ambiguous synthetic association",
        ),
    )

    units = list(iter_pdf_content_block_units(source, backend=PdfImageBackend()))
    reviews = [unit for unit in units if unit.source_kind == "cross_page_visual_review"]
    identities = [unit.unit_id for unit in reviews]

    assert len(identities) == len(set(identities))


def test_same_block_id_with_distinct_assets_gets_distinct_cross_page_identity(
    tmp_path, monkeypatch,
):
    from docintel import source_units
    from docintel.cross_page_visuals import VisualAssociation
    from docintel.source_units import SourceUnit

    source = tmp_path / "same-block-distinct-assets.pdf"
    make_pdf(source)
    metadata = metadata_for(source)

    def unit(page, index, block_id, asset_id, encoded):
        block = ContentBlock(
            block_id=block_id,
            sequence=0,
            kind="image",
            source=SourceLocation(
                page_number=page,
                bounding_box=(20, 20, 100, 100),
                coordinate_space="page",
                coordinate_origin="TOPLEFT",
            ),
            asset_id=asset_id,
        )
        return SourceUnit(
            unit_id=f"pdf:{page}:block:{index}",
            index=(page - 1) * source_units.PDF_PAGE_INDEX_STRIDE + index,
            source_kind="pdf_content_block",
            location={
                "page_number": page,
                "page_width": 595,
                "page_height": 842,
                "page_rotation": 0,
                "bounding_box": (20, 20, 100, 100),
                "coordinate_origin": "TOPLEFT",
            },
            extraction=ExtractionResult(
                metadata=metadata,
                content_type="pdf",
                images=({
                    "id": asset_id,
                    "mime_type": "image/png",
                    "data_base64": encoded,
                },),
                blocks=(block,),
                engine="synthetic-test",
            ),
        )

    first = unit(1, 0, "same-picture-block", "top-a", "dG9wYQ==")
    first_alias = unit(1, 1, "same-picture-block", "top-b", "dG9wYg==")
    second = unit(2, 0, "bottom-picture-block", "bottom-a", "Ym90dG9t")
    first_page = SourceUnit(
        "pdf:1", 0, "pdf_page", {"page_number": 1, "page_width": 595,
        "page_height": 842, "page_rotation": 0}, first.extraction,
    )
    second_page = SourceUnit(
        "pdf:2", 1, "pdf_page", {"page_number": 2, "page_width": 595,
        "page_height": 842, "page_rotation": 0}, second.extraction,
    )
    monkeypatch.setattr(
        source_units,
        "associate_visual_fragments",
        lambda left, right: VisualAssociation(
            "review_required", 0.2, (left.fragment_id, right.fragment_id),
            "ambiguous synthetic association",
        ),
    )

    associations = source_units._cross_page_visual_units(
        source, first_page, second_page, [first, first_alias], [second]
    )

    assert len(associations) == 2
    assert len({item.unit_id for item in associations}) == 2
    assert len({tuple(item.location["fragment_ids"]) for item in associations}) == 2
    assert all("top-a" in item.location["fragment_ids"][0]
               or "top-b" in item.location["fragment_ids"][0]
               for item in associations)
