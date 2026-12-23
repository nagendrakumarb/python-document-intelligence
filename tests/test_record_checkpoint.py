from __future__ import annotations

import json

import pytest

from docintel.record_checkpoint import RecordCheckpointStore


def test_record_commit_is_durable_and_idempotent(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    checkpoint = tmp_path / "records.json"
    store = RecordCheckpointStore(checkpoint, source)

    store.commit_record(
        "record-1", ["unit-0", "unit-1"], {"text": "Question 1"}, 2
    )
    store.commit_record(
        "record-1", ["unit-0", "unit-1"], {"text": "Question 1"}, 2
    )

    restored = RecordCheckpointStore(checkpoint, source)
    assert restored.completed_units == frozenset()
    assert restored.next_unit_index == 0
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

    assert json.loads(checkpoint.read_text(encoding="utf-8"))["records"] == ["record-1"]
    assert len(store.records) == 1
    assert next((checkpoint.with_name(checkpoint.name + ".records")).glob("*.json")).is_file()
    assert not checkpoint.with_name("records.json.tmp").exists()



def test_source_unit_and_partial_assembly_checkpoint_atomically(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    checkpoint = tmp_path / "records.json"
    store = RecordCheckpointStore(checkpoint, source)

    store.save_pending_record(
        {"units": [{"unit_id": "unit-0"}], "next_unit_index": 1},
        completed_unit_id="unit-0",
        next_unit_index=1,
    )
    restored = RecordCheckpointStore(checkpoint, source)

    assert restored.completed_units == {"unit-0"}
    assert restored.next_unit_index == 1
    assert restored.pending_record == {
        "units": [{"unit_id": "unit-0"}],
        "next_unit_index": 1,
    }


def test_pending_task_is_durable_and_removed_only_after_record_commit(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    checkpoint = tmp_path / "records.json"
    store = RecordCheckpointStore(checkpoint, source)
    task = {
        "record_id": "record-1",
        "unit_ids": ["unit-0"],
        "payload": {"text": "Question"},
        "next_unit_index": 1,
    }

    assert store.enqueue_task(task) is True
    assert store.enqueue_task(task) is False
    restored = RecordCheckpointStore(checkpoint, source)
    assert restored.pending_tasks == (task,)

    restored.commit_record("record-1", ["unit-0"], {"text": "Done"}, 1)
    after_commit = RecordCheckpointStore(checkpoint, source)
    assert after_commit.pending_tasks == ()
    assert after_commit.records[0]["record_id"] == "record-1"
    assert after_commit.completed_units == frozenset()



def test_legacy_embedded_records_migrate_to_individual_files(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    checkpoint = tmp_path / "records.json"
    from docintel.checkpoint import source_fingerprint

    legacy = {
        "checkpoint_version": 1,
        "source": source_fingerprint(source),
        "completed_units": ["unit-0"],
        "records": [{
            "record_id": "legacy-1",
            "unit_ids": ["unit-0"],
            "payload": {"text": "previously saved"},
        }],
        "pending_tasks": [],
        "pending_record": None,
        "next_unit_index": 1,
    }
    checkpoint.write_text(json.dumps(legacy), encoding="utf-8")

    restored = RecordCheckpointStore(checkpoint, source)

    assert restored.records[0]["payload"] == {"text": "previously saved"}
    assert json.loads(checkpoint.read_text(encoding="utf-8"))["checkpoint_version"] == 2
    assert json.loads(checkpoint.read_text(encoding="utf-8"))["records"] == ["legacy-1"]


def test_orphan_record_file_is_adopted_after_interrupted_manifest_commit(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    checkpoint = tmp_path / "records.json"
    store = RecordCheckpointStore(checkpoint, source)
    record = {
        "record_id": "orphan-1",
        "unit_ids": ["unit-0"],
        "payload": {"text": "durably written before manifest update"},
    }
    store._write_record_file(record)

    store.commit_record("orphan-1", ["unit-0"], record["payload"], 1)

    restored = RecordCheckpointStore(checkpoint, source)
    assert restored.completed_record_count == 1
    assert list(restored.iter_records()) == [record]



def test_duplicate_manifest_references_are_normalized_before_restore(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("document", encoding="utf-8")
    checkpoint = tmp_path / "records.json"
    store = RecordCheckpointStore(checkpoint, source)
    store.commit_record("record-1", ["unit-0"], {"text": "Question"}, 1)

    task = {
        "record_id": "pending-2",
        "unit_ids": ["unit-1"],
        "payload": {"text": "Pending question"},
        "next_unit_index": 2,
    }
    state = json.loads(checkpoint.read_text(encoding="utf-8"))
    state["completed_units"] = ["unit-0", "unit-0"]
    state["records"] = ["record-1", "record-1"]
    state["pending_tasks"] = [task, task]
    checkpoint.write_text(json.dumps(state), encoding="utf-8")

    restored = RecordCheckpointStore(checkpoint, source)

    assert restored.completed_record_count == 1
    assert len(restored.records) == 1
    assert restored.completed_units == frozenset({"unit-0"})
    assert restored.pending_tasks == (task,)
    normalized = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert normalized["records"] == ["record-1"]
    assert normalized["completed_units"] == ["unit-0"]
    assert normalized["pending_tasks"] == [task]
