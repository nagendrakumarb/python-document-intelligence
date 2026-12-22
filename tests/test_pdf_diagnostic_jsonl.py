"""Regression tests for the actual CSnakes JSONL progress writer."""

import asyncio
import base64
import json

from docintel import csnakes_adapter, incremental


def page_payload():
    return {
        "text": [{"text": "Question α", "page_number": 1}],
        "blocks": [
            {"kind": "text", "text": "Question α", "sequence": 0},
            {"kind": "image", "asset_id": "figure", "sequence": 1,
             "source": {"bounding_box": [1, 2, 30, 40]},
             "text_observations": [{"text": "label", "confidence": 0.87}]},
        ],
        "tables": [{"rows": [["a", "b"], ["c", "d"]]}],
        "images": [{"data_base64": base64.b64encode(bytes(range(256)) * 4096).decode()},
                   {"data_base64": base64.b64encode(b"original image two").decode()}],
        "warnings": ["review"],
        "engine": "test",
        "future_field": {"nested": [1, True, None]},
    }


def test_page_payload_survives_concurrent_jsonl_writes(tmp_path, monkeypatch):
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"test source")
    payload = page_payload()

    async def pipeline(*args, progress_callback, **kwargs):
        async def emit(number):
            await asyncio.to_thread(progress_callback, {
                "stage": "source_unit_completed", "page_number": number,
                "raw_extraction": payload,
            })
        await asyncio.gather(*(emit(n) for n in range(1, 9)))
        return []  # No question records are produced.

    monkeypatch.setattr(incremental, "run_document_question_pipeline", pipeline)
    progress = tmp_path / "events.jsonl"
    result = json.loads(csnakes_adapter.extract_questions_jsonl_with_progress(
        str(source), str(progress), str(tmp_path / "stop"), str(tmp_path / "checkpoint.json")
    ))
    assert result["success"]
    events = [json.loads(line) for line in progress.read_text(encoding="utf-8").splitlines()]
    assert len(events) == 8
    assert {e["page_number"] for e in events} == set(range(1, 9))
    assert all(e["raw_extraction"] == payload for e in events)
    assert all(e["_diagnostic"]["raw_extraction_status"] == "captured" for e in events)


def test_missing_and_invalid_payload_are_reported(tmp_path, monkeypatch):
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"test source")

    async def pipeline(*args, progress_callback, **kwargs):
        progress_callback({"stage": "source_unit_completed", "page_number": 1})
        return []

    monkeypatch.setattr(incremental, "run_document_question_pipeline", pipeline)
    progress = tmp_path / "events.jsonl"
    result = json.loads(csnakes_adapter.extract_questions_jsonl_with_progress(
        str(source), str(progress), str(tmp_path / "stop"), str(tmp_path / "checkpoint.json")
    ))
    assert not result["success"]
    assert json.loads(progress.read_text(encoding="utf-8"))["_diagnostic"]["raw_extraction_status"] == "missing"

    async def invalid(*args, progress_callback, **kwargs):
        progress_callback({"stage": "source_unit_completed", "page_number": 1,
                           "raw_extraction": {"invalid": object()}})

    monkeypatch.setattr(incremental, "run_document_question_pipeline", invalid)
    result = json.loads(csnakes_adapter.extract_questions_jsonl_with_progress(
        str(source), str(progress), str(tmp_path / "stop"), str(tmp_path / "checkpoint.json")
    ))
    assert not result["success"]
    last = json.loads(progress.read_text(encoding="utf-8").splitlines()[-1])
    assert last["_diagnostic"]["raw_extraction_status"] == "serialization_failed"
