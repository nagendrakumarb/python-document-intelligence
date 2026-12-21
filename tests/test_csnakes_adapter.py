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

    assert payload["bridge_version"] == "1"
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
    assert payload["bridge_version"] == "1"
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
    assert payload["bridge_version"] == "1"
    assert payload["error"] == {
        "type": "FileNotFoundError",
        "message": "missing.pdf",
    }


def test_progressive_question_bridge_streams_record_events(monkeypatch, tmp_path) -> None:
    async def fake_pipeline(source_path, checkpoint_path, handler, **kwargs):
        record = {"record_id": "question-1", "record_type": "question", "text": "First?"}
        kwargs["publish"](record)
        kwargs["progress_callback"]({
            "stage": "source_unit_completed",
            "completed": 1,
            "total": 2,
        })
        return [record]

    monkeypatch.setattr(
        "docintel.incremental.run_pdf_question_pipeline",
        fake_pipeline,
        raising=False,
    )
    progress_path = tmp_path / "events.jsonl"
    result = json.loads(
        csnakes_adapter.extract_questions_jsonl_with_progress(
            "sample.pdf",
            str(progress_path),
            str(tmp_path / "stop"),
            str(tmp_path / "checkpoint.json"),
        )
    )

    events = [json.loads(line) for line in progress_path.read_text().splitlines()]
    assert result["success"] is True
    assert result["completed_this_run"] == 1
    assert "records" not in result
    assert events[0]["event"] == "record_completed"
    assert events[0]["record"]["record_id"] == "question-1"
    assert events[1]["event"] == "progress"
