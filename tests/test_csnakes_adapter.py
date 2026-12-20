"""Tests for the direct CSnakes JSON bridge."""

from __future__ import annotations

import json

import docintel
from docintel import csnakes_adapter
from docintel.models import ProcessingPlan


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
