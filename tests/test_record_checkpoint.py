from __future__ import annotations

import json

import pytest

from docintel.record_checkpoint import RecordCheckpointStore


def test_record_commit_is_durable_and_idempotent(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    checkpoint = tmp_path / "records.json"
    store = RecordCheckpointStore(checkpoint, source)

    store.save_pending_record({"text": "Question in progress"})
    store.commit_record(
        "record-1", ["unit-0", "unit-1"], {"text": "Question 1"}, 2
    )
    store.commit_record(
        "record-1", ["unit-0", "unit-1"], {"text": "Question 1"}, 2
    )

    restored = RecordCheckpointStore(checkpoint, source)
    assert restored.completed_units == {"unit-0", "unit-1"}
    assert restored.next_unit_index == 2
    assert restored.pending_record is None
    assert len(restored.records) == 1
    assert restored.records[0]["payload"] == {"text": "Question 1"}


def test_pending_record_survives_restart_without_being_completed(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    checkpoint = tmp_path / "records.json"

    store = RecordCheckpointStore(checkpoint, source)
    store.save_pending_record({"text": "Question spans pages"})
    restored = RecordCheckpointStore(checkpoint, source)

    assert restored.pending_record == {"text": "Question spans pages"}
    assert restored.records == ()
    assert restored.completed_units == frozenset()


def test_record_id_cannot_be_reused_for_different_content(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    store = RecordCheckpointStore(tmp_path / "records.json", source)
    store.commit_record("record-1", ["unit-0"], {"value": 1}, 1)

    with pytest.raises(ValueError, match="cannot be changed"):
        store.commit_record("record-1", ["unit-0"], {"value": 2}, 1)


def test_checkpoint_is_bound_to_exact_source_bytes(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("original", encoding="utf-8")
    checkpoint = tmp_path / "records.json"
    RecordCheckpointStore(checkpoint, source).commit_record(
        "record-1", ["unit-0"], {"value": 1}, 1
    )

    source.write_text("changed", encoding="utf-8")
    restored = RecordCheckpointStore(checkpoint, source)
    assert restored.records == ()
    assert restored.completed_units == frozenset()


def test_checkpoint_is_written_as_valid_json_atomically(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    checkpoint = tmp_path / "records.json"
    store = RecordCheckpointStore(checkpoint, source)
    store.commit_record("record-1", ["unit-0"], {"ok": True}, 1)

    assert json.loads(checkpoint.read_text(encoding="utf-8"))["records"][0]["record_id"] == "record-1"
    assert not checkpoint.with_name("records.json.tmp").exists()
