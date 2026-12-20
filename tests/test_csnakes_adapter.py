"""Tests for the direct CSnakes JSON bridge."""

from __future__ import annotations

import json

import docintel
from docintel import csnakes_adapter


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

    class FakeService:
        def extract(self, source_path: str):
            assert source_path == "sample.pdf"
            return FakeResult()

    monkeypatch.setattr(docintel, "DocumentIntelligence", FakeService)
    payload = json.loads(csnakes_adapter.extract_document_json("sample.pdf"))

    assert payload == {
        "success": True,
        "bridge_version": "1",
        "result": {"full_text": "sample", "blocks": []},
    }


def test_extract_document_json_returns_structured_error(monkeypatch) -> None:
    class FakeService:
        def extract(self, source_path: str):
            raise FileNotFoundError("missing.pdf")

    monkeypatch.setattr(docintel, "DocumentIntelligence", FakeService)
    payload = json.loads(csnakes_adapter.extract_document_json("missing.pdf"))

    assert payload["success"] is False
    assert payload["bridge_version"] == "1"
    assert payload["error"] == {
        "type": "FileNotFoundError",
        "message": "missing.pdf",
    }
