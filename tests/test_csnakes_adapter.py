"""Tests for the direct CSnakes JSON bridge."""

from __future__ import annotations

import json
from types import SimpleNamespace

import docintel
from docintel import csnakes_adapter
from docintel.models import ProcessingPlan, TextObservation


def test_capabilities_json_exposes_core_version_and_supported_formats(monkeypatch) -> None:
    class FakeService:
        supported_extensions = (".pdf", ".docx", ".png")

    monkeypatch.setattr(docintel, "DocumentIntelligence", FakeService)
    payload = json.loads(csnakes_adapter.get_capabilities_json())

    assert payload["bridge_version"] == "2"
    assert payload["core_version"] == docintel.__version__
    assert payload["supported_extensions"] == [".pdf", ".docx", ".png"]


def test_extract_document_json_returns_success_envelope(monkeypatch) -> None:
    class FakeResult:
        blocks = ()

        @property
        def full_text(self):
            return "sample"

        def to_dict(self):
            return {"blocks": []}

    class FakeAnalysis:
        extraction = FakeResult()
        processing_plan = ProcessingPlan()

    class FakeManager:
        def __init__(self, ocr_manager):
            assert ocr_manager is not None

        def analyze(self, source_path: str):
            assert source_path == "sample.pdf"
            return FakeAnalysis()

    monkeypatch.setattr(csnakes_adapter, "DocumentIntelligenceManager", FakeManager)
    payload = json.loads(csnakes_adapter.extract_document_json("sample.pdf"))

    assert payload["success"] is True
    assert payload["bridge_version"] == "2"
    assert payload["result"]["full_text"] == "sample"
    assert payload["result"]["blocks"] == []
    assert payload["result"]["processing_plan"] == {"decisions": [], "warnings": []}
    assert payload["result"]["ocr_confidence_assessments"] == {}


def test_extract_document_json_exposes_conservative_ocr_confidence(monkeypatch) -> None:
    observation = TextObservation(
        text="uncertain text",
        engine="easyocr",
        confidence=0.42,
    )

    class FakeResult:
        full_text = "uncertain text"
        blocks = (
            SimpleNamespace(
                block_id="image-1",
                text_observations=(observation,),
            ),
        )

        def to_dict(self):
            return {"blocks": []}

    class FakeAnalysis:
        extraction = FakeResult()
        processing_plan = ProcessingPlan()

    class FakeManager:
        def __init__(self, ocr_manager):
            assert ocr_manager is not None

        def analyze(self, source_path: str):
            return FakeAnalysis()

    monkeypatch.setattr(csnakes_adapter, "DocumentIntelligenceManager", FakeManager)
    payload = json.loads(csnakes_adapter.extract_document_json("diagram.png"))

    assessment = payload["result"]["ocr_confidence_assessments"]["image-1"][0]
    assert assessment["band"] == "low"
    assert assessment["raw_score"] == 0.42
    assert assessment["requires_human_review"] is True
    assert assessment["rationale"] == "The engine-reported score is below the low-score threshold."


def test_extract_document_json_returns_structured_error(monkeypatch) -> None:
    class FakeManager:
        def __init__(self, ocr_manager):
            assert ocr_manager is not None

        def analyze(self, source_path: str):
            raise FileNotFoundError("missing.pdf")

    monkeypatch.setattr(csnakes_adapter, "DocumentIntelligenceManager", FakeManager)
    payload = json.loads(csnakes_adapter.extract_document_json("missing.pdf"))

    assert payload["success"] is False
    assert payload["bridge_version"] == "2"
    assert payload["error"] == {
        "type": "FileNotFoundError",
        "message": "missing.pdf",
    }


def test_progressive_question_bridge_streams_record_events(monkeypatch, tmp_path) -> None:
    from docintel.record_checkpoint import RecordCheckpointStore

    source_path = tmp_path / "sample.pdf"
    source_path.write_bytes(b"pdf-source")
    checkpoint_path = tmp_path / "checkpoint.json"
    initial = RecordCheckpointStore(checkpoint_path, source_path)
    initial.commit_record(
        "question-old",
        ["pdf:1"],
        {"record_type": "question", "text": "Previously completed?"},
        1,
    )

    async def fake_pipeline(source_path, checkpoint_path, handler, **kwargs):
        record = {"record_id": "question-new", "record_type": "question", "text": "Newly completed?"}
        store = RecordCheckpointStore(checkpoint_path, source_path)
        store.commit_record("question-new", ["pdf:2"], record, 2)
        kwargs["publish"](record)
        kwargs["progress_callback"]({
            "stage": "source_unit_completed",
            "completed": 2,
            "total": 2,
        })
        kwargs["progress_callback"]({
            "stage": "record_checkpoint_committed",
            "record_id": "question-new",
            "next_unit_index": 2,
        })
        return [record]

    monkeypatch.setattr(
        "docintel.incremental.run_document_question_pipeline",
        fake_pipeline,
        raising=False,
    )
    progress_path = tmp_path / "events.jsonl"
    result = json.loads(
        csnakes_adapter.extract_questions_jsonl_with_progress(
            str(source_path),
            str(progress_path),
            str(tmp_path / "stop"),
            str(checkpoint_path),
        )
    )

    events = [json.loads(line) for line in progress_path.read_text().splitlines()]
    assert result["success"] is True
    assert result["completed_this_run"] == 1
    assert result["completed_total"] == 2
    assert "records" not in result
    assert events[0]["event"] == "record_completed"
    assert events[0]["restored"] is True
    assert events[0]["record"]["record_id"] == "question-old"
    assert events[1]["event"] == "record_completed"
    assert events[1]["record"]["record_id"] == "question-new"
    assert events[2]["event"] == "progress"
    assert events[2]["stage"] == "source_unit_completed"
    assert events[3]["event"] == "progress"
    assert events[3]["stage"] == "record_checkpoint_committed"
    assert events[3]["record_id"] == "question-new"
    assert events[3]["next_unit_index"] == 2


def test_progressive_bridge_runs_real_pdf_pipeline_and_publishes_question(monkeypatch, tmp_path):
    """Exercise the real bridge, PDF producer, detector, checkpoint and JSONL publisher.

    Only Docling's expensive page extractor is replaced; the pipeline and bridge
    are deliberately not mocked.
    """
    import fitz

    from docintel.models import (
        ContentBlock,
        DocumentMetadata,
        ExtractionResult,
        SourceLocation,
    )

    source_path = tmp_path / "known-question.pdf"
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "1. Which planet is known as the Red Planet?")
    page.insert_text((72, 100), "A. Venus")
    page.insert_text((72, 120), "B. Mars")
    page.insert_text((72, 140), "C. Jupiter")
    page.insert_text((72, 160), "D. Mercury")
    page.insert_text((72, 190), "Answer: B")
    pdf.save(source_path)
    pdf.close()

    class DeterministicPageBackend:
        def __init__(self, options=None):
            self.options = options

        def extract_page(self, path, page_number):
            metadata = DocumentMetadata(
                source_path=str(source_path),
                filename=source_path.name,
                extension=".pdf",
                size_bytes=source_path.stat().st_size,
            )
            block = ContentBlock(
                block_id=f"page-{page_number}-text",
                sequence=0,
                kind="text",
                source=SourceLocation(page_number=page_number),
                text=(
                    "1. Which planet is known as the Red Planet?\n"
                    "A. Venus\nB. Mars\nC. Jupiter\nD. Mercury\n"
                    "Answer: B"
                ),
            )
            return ExtractionResult(
                metadata=metadata,
                content_type="pdf",
                blocks=(block,),
                engine="deterministic-test-backend",
            )

    monkeypatch.setattr(
        "docintel.incremental.DoclingBackend",
        DeterministicPageBackend,
    )

    progress_path = tmp_path / "bridge-events.jsonl"
    checkpoint_path = tmp_path / "bridge-checkpoint.json"
    result = json.loads(
        csnakes_adapter.extract_questions_jsonl_with_progress(
            str(source_path),
            str(progress_path),
            str(tmp_path / "stop"),
            str(checkpoint_path),
        )
    )

    events = [json.loads(line) for line in progress_path.read_text(encoding="utf-8").splitlines()]
    progress_events = [event for event in events if event.get("event") == "progress"]
    stages = [event.get("stage") for event in progress_events]
    records = [event["record"] for event in events if event.get("event") == "record_completed"]

    assert result["success"] is True
    assert result["completed_this_run"] == 1
    assert "source_unit_started" in stages
    assert "source_unit_completed" in stages
    assert "content_block_inspected" in stages
    assert stages.index("source_unit_completed") < stages.index("content_block_inspected")
    assert "record_boundary_evaluation_started" in stages
    assert "record_boundary_decision" in stages
    assert "question_scan_evaluation_started" not in stages
    assert "page_processing_outcome" in stages
    assert "record_checkpoint_committed" in stages
    raw_page_event = next(
        event for event in progress_events
        if event.get("stage") == "source_unit_completed"
    )
    assert raw_page_event["raw_extraction"]["blocks"][0]["text"].startswith("1. Which planet")
    assert raw_page_event["_diagnostic"]["bridge_version"] == "2"
    assert raw_page_event["_diagnostic"]["raw_extraction_status"] == "captured"
    assert raw_page_event["_diagnostic"]["raw_extraction_json_characters"] > 0
    assert raw_page_event["_diagnostic"]["python_module"].endswith("csnakes_adapter.py")
    assert len(records) == 1
    assert records[0]["record_type"] == "question"
    assert "Red Planet" in records[0]["text"]
    assert records[0]["options"] == ["A. Venus", "B. Mars", "C. Jupiter", "D. Mercury"]
    assert records[0]["answers"] == ["Answer: B"]

def test_progressive_bridge_publishes_visual_only_question_for_review(monkeypatch, tmp_path):
    """A visual question must reach the consumer even when OCR has no text."""
    import base64

    import fitz

    from docintel.models import (
        ContentBlock,
        DocumentMetadata,
        ExtractionResult,
        SourceLocation,
    )

    source_path = tmp_path / "visual-question.pdf"
    pdf = fitz.open()
    pdf.new_page()
    pdf.save(source_path)
    pdf.close()
    image_bytes = b"original-visual-question"
    image_base64 = base64.b64encode(image_bytes).decode("ascii")

    class VisualPageBackend:
        def __init__(self, options=None):
            self.options = options

        def extract_page(self, path, page_number):
            metadata = DocumentMetadata(
                source_path=str(source_path),
                filename=source_path.name,
                extension=".pdf",
                size_bytes=source_path.stat().st_size,
            )
            block = ContentBlock(
                block_id="visual-question-1",
                sequence=0,
                kind="image",
                source=SourceLocation(page_number=page_number, source_region="figure:1"),
                asset_id="visual-question-1",
            )
            return ExtractionResult(
                metadata=metadata,
                content_type="pdf",
                blocks=(block,),
                images=({
                    "id": "visual-question-1",
                    "data_base64": image_base64,
                    "format": "png",
                },),
                engine="visual-test-backend",
            )

    monkeypatch.setattr("docintel.incremental.DoclingBackend", VisualPageBackend)
    progress_path = tmp_path / "visual-events.jsonl"
    result = json.loads(
        csnakes_adapter.extract_questions_jsonl_with_progress(
            str(source_path),
            str(progress_path),
            str(tmp_path / "stop"),
            str(tmp_path / "visual-checkpoint.json"),
        )
    )
    events = [json.loads(line) for line in progress_path.read_text(encoding="utf-8").splitlines()]
    records = [event["record"] for event in events if event.get("event") == "record_completed"]

    assert result["success"] is True
    assert result["completed_this_run"] == 1
    assert len(records) == 1
    assert records[0]["record_type"] == "question"
    assert records[0]["representation"] == "visual_only"
    assert records[0]["text"] == ""
    assert records[0]["requires_human_review"] is True
    assert records[0]["images"][0]["data_base64"] == image_base64
    progress_events = [event for event in events if event.get("event") == "progress"]
    raw_page_event = next(event for event in progress_events if event.get("stage") == "source_unit_completed")
    assert raw_page_event["raw_extraction"]["images"][0]["data_base64"] == image_base64
    assert raw_page_event["_diagnostic"]["raw_extraction_status"] == "captured"
    stages = [event.get("stage") for event in progress_events]
    assert "record_boundary_evaluation_started" in stages
    assert "record_published_to_consumer" in stages

def test_progressive_bridge_marks_missing_raw_page_payload_as_failure(monkeypatch, tmp_path):
    """A page-completed event without backend data must never look like a valid capture."""
    source_path = tmp_path / "missing-raw.pdf"
    source_path.write_bytes(b"pdf-source")

    async def fake_pipeline(source_path, checkpoint_path, handler, **kwargs):
        kwargs["progress_callback"]({
            "stage": "source_unit_completed",
            "completed": 1,
            "total": 1,
            "page_number": 1,
            "detail": "legacy page completion",
        })
        return []

    monkeypatch.setattr(
        "docintel.incremental.run_document_question_pipeline",
        fake_pipeline,
        raising=False,
    )
    progress_path = tmp_path / "missing-raw-events.jsonl"
    result = json.loads(
        csnakes_adapter.extract_questions_jsonl_with_progress(
            str(source_path),
            str(progress_path),
            str(tmp_path / "stop"),
            str(tmp_path / "checkpoint.json"),
        )
    )
    events = [json.loads(line) for line in progress_path.read_text(encoding="utf-8").splitlines()]
    missing_event = next(event for event in events if event.get("stage") == "source_unit_completed")

    assert result["success"] is False
    assert "without raw_extraction" in result["error"]["message"]
    assert missing_event["_diagnostic"]["raw_extraction_status"] == "missing"



def test_progressive_bridge_preserves_failure_traceback_and_runtime_identity(monkeypatch, tmp_path):
    """A failed PDF pipeline returns enough context to diagnose the in-process runtime."""
    source_path = tmp_path / "ordering-failure.pdf"
    source_path.write_bytes(b"pdf-source")

    async def failing_pipeline(source_path, checkpoint_path, handler, **kwargs):
        raise ValueError(
            "Source units must be supplied in increasing index order. "
            "{'incoming_index': 7, 'expected_min_index': 8, "
            "'previous_unit_id': 'pdf:1:block:4'}"
        )

    monkeypatch.setattr(
        "docintel.incremental.run_document_question_pipeline",
        failing_pipeline,
        raising=False,
    )
    result = json.loads(
        csnakes_adapter.extract_questions_jsonl_with_progress(
            str(source_path),
            str(tmp_path / "ordering-events.jsonl"),
            str(tmp_path / "stop"),
            str(tmp_path / "ordering-checkpoint.json"),
        )
    )

    error = result["error"]
    assert result["success"] is False
    assert error["type"] == "ValueError"
    assert "incoming_index" in error["message"]
    assert "Source units must be supplied" in error["traceback"]
    assert "ValueError" in error["traceback"]
    assert error["runtime"]["adapter"]["path"].endswith("csnakes_adapter.py")
    assert error["runtime"]["source_units"]["path"].endswith("source_units.py")
    assert error["runtime"]["python_version"]

def test_create_document_manager_configures_local_vision_from_environment(monkeypatch):
    captured = {}

    class FakeVisionEngine:
        def __init__(self, model_path, mmproj_path, *, n_gpu_layers):
            captured["model_path"] = model_path
            captured["mmproj_path"] = mmproj_path
            captured["n_gpu_layers"] = n_gpu_layers

    class FakeOCRManager:
        def __init__(self, engine):
            captured["ocr_engine"] = engine

    class FakeVisionManager:
        def __init__(self, engine):
            captured["vision_engine"] = engine

    class FakeDocumentManager:
        def __init__(self, *, ocr_manager, vision_manager):
            captured["ocr_manager"] = ocr_manager
            captured["vision_manager"] = vision_manager

    monkeypatch.setattr(csnakes_adapter, "_VISION_MANAGER", None)
    monkeypatch.setattr(csnakes_adapter, "_VISION_MANAGER_CONFIG", None)
    monkeypatch.setenv("DOCINTEL_VISION_MODEL_PATH", "models/qwen.gguf")
    monkeypatch.setenv("DOCINTEL_VISION_MMPROJ_PATH", "models/mmproj.gguf")
    monkeypatch.setenv("DOCINTEL_VISION_GPU_LAYERS", "8")
    monkeypatch.setattr(csnakes_adapter, "LocalQwen25VLEngine", FakeVisionEngine)
    monkeypatch.setattr(csnakes_adapter, "OCRManager", FakeOCRManager)
    monkeypatch.setattr(csnakes_adapter, "EasyOCREngine", lambda languages: ("easyocr", languages))
    monkeypatch.setattr(csnakes_adapter, "VisualUnderstandingManager", FakeVisionManager)
    monkeypatch.setattr(csnakes_adapter, "DocumentIntelligenceManager", FakeDocumentManager)

    manager = csnakes_adapter._create_document_manager()

    assert isinstance(manager, FakeDocumentManager)
    from pathlib import Path

    assert captured["model_path"] == str(Path("models/qwen.gguf").resolve())
    assert captured["mmproj_path"] == str(Path("models/mmproj.gguf").resolve())
    assert captured["n_gpu_layers"] == 8
    assert captured["ocr_engine"] == ("easyocr", ("en",))
    assert isinstance(captured["vision_engine"], FakeVisionEngine)


def test_progressive_visual_record_enrichment_recovers_missing_block_metadata():
    original = b"image-without-block-metadata"
    record = {
        "text": "",
        "images": [{
            "id": "orphan-image",
            "data_base64": __import__("base64").b64encode(original).decode("ascii"),
            "source_page": 3,
        }],
        "requires_human_review": False,
        "review_reasons": [],
    }

    class FakeVisualManager:
        def understand_blocks(self, blocks, images):
            assert len(blocks) == 1
            assert blocks[0]["asset_id"] == "orphan-image"
            assert blocks[0]["attributes"]["semantic_role"] == "question_visual"
            assert images[0]["data_base64"]
            return ({
                "representation": "visual_primary",
                "visible_text": ["Find the missing shape"],
                "visual_description": "A sequence of geometric shapes.",
                "relationships": ["The final shape follows a repeating pattern."],
                "review_reasons": [],
            },)

    csnakes_adapter._enrich_question_record_with_vision(record, FakeVisualManager())

    assert record["visual_analysis_status"] == "completed"
    assert record["visual_representation"] == "visual_primary"
    assert record["requires_human_review"] is True
    assert "AI-read visual text (verify against source): Find the missing shape" in record["review_reasons"]
    assert any(reason.startswith("AI visual description") for reason in record["review_reasons"])
    assert __import__("base64").b64decode(record["images"][0]["data_base64"]) == original


def test_extract_document_json_serializes_visual_observations(monkeypatch):
    visual_observation = {
        "block_id": "figure-1",
        "asset_id": "asset-1",
        "representation": "visual_primary",
        "visual_description": "A sequence of connected shapes.",
        "requires_human_review": True,
    }

    class FakeResult:
        blocks = ()

        @property
        def full_text(self):
            return ""

        def to_dict(self):
            return {"blocks": [], "images": [{"id": "asset-1"}]}

    class FakeAnalysis:
        extraction = FakeResult()
        processing_plan = ProcessingPlan()
        visual_observations = (visual_observation,)

    class FakeManager:
        def __init__(self, ocr_manager):
            assert ocr_manager is not None

        def analyze(self, source_path: str):
            return FakeAnalysis()

    monkeypatch.setattr(csnakes_adapter, "DocumentIntelligenceManager", FakeManager)
    payload = json.loads(csnakes_adapter.extract_document_json("visual.pdf"))

    assert payload["success"] is True
    assert payload["result"]["visual_observations"] == [visual_observation]
    assert payload["result"]["images"] == [{"id": "asset-1"}]



def test_progressive_visual_record_enrichment_preserves_image_and_requires_review():
    original = b"source-image"
    record = {
        "text": "",
        "images": [{
            "id": "asset-visual",
            "data_base64": __import__("base64").b64encode(original).decode("ascii"),
        }],
        "blocks": [{
            "block_id": "visual-block",
            "kind": "image",
            "asset_id": "asset-visual",
            "source": {"page_number": 2},
        }],
        "requires_human_review": False,
        "review_reasons": [],
    }

    class FakeVisualManager:
        def understand_blocks(self, blocks, images):
            assert images[0]["data_base64"]
            return ({
                "representation": "text_only",
                "visual_description": "A logic puzzle made from connected squares.",
                "visible_text": [],
                "relationships": ["Four squares share edges."],
                "review_reasons": [],
                "requires_human_review": False,
            },)

    csnakes_adapter._enrich_question_record_with_vision(record, FakeVisualManager())

    assert record["visual_analysis_status"] == "completed"
    assert record["visual_representation"] == "visual_primary"
    assert record["requires_human_review"] is True
    assert record["visual_observations"][0]["visual_description"].startswith("A logic puzzle")
    assert __import__("base64").b64decode(record["images"][0]["data_base64"]) == original
