"""Tests for source-bound atomic processing checkpoints."""

from __future__ import annotations

import json

from docintel.checkpoint import load_checkpoint, save_checkpoint, source_fingerprint


def test_checkpoint_round_trip_preserves_extraction_and_completed_ocr(tmp_path) -> None:
    source = tmp_path / "sample.txt"
    source.write_text("same source", encoding="utf-8")
    checkpoint = tmp_path / "state" / "sample.checkpoint.json"
    extraction = {"blocks": [{"block_id": "image-1", "text_observations": []}]}

    save_checkpoint(checkpoint, source, extraction, ["image-1"])

    restored = load_checkpoint(checkpoint, source)
    assert restored is not None
    assert restored["extraction"] == extraction
    assert restored["completed_ocr_block_ids"] == ["image-1"]
    assert not checkpoint.with_name(checkpoint.name + ".tmp").exists()


def test_checkpoint_is_rejected_when_source_bytes_change(tmp_path) -> None:
    source = tmp_path / "sample.txt"
    source.write_text("original", encoding="utf-8")
    checkpoint = tmp_path / "sample.checkpoint.json"
    save_checkpoint(checkpoint, source, {"blocks": []})

    source.write_text("modified", encoding="utf-8")

    assert load_checkpoint(checkpoint, source) is None


def test_checkpoint_is_rejected_when_corrupt_or_wrong_version(tmp_path) -> None:
    source = tmp_path / "sample.txt"
    source.write_text("source", encoding="utf-8")
    checkpoint = tmp_path / "sample.checkpoint.json"
    checkpoint.write_text("{broken", encoding="utf-8")
    assert load_checkpoint(checkpoint, source) is None

    checkpoint.write_text(
        json.dumps(
            {
                "checkpoint_version": 999,
                "source": source_fingerprint(source),
                "extraction": {},
                "completed_ocr_block_ids": [],
            }
        ),
        encoding="utf-8",
    )
    assert load_checkpoint(checkpoint, source) is None
