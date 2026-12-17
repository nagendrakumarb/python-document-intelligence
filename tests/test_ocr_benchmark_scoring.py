from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "benchmarks/ocr/score.py"
SPEC = importlib.util.spec_from_file_location("docintel_ocr_benchmark_score", MODULE_PATH)
if SPEC is None or SPEC.loader is None:
    raise ImportError(f"Cannot load OCR scorer from {MODULE_PATH}")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
build_report = MODULE.build_report
edit_distance = MODULE.edit_distance
normalize_text = MODULE.normalize_text
score_text = MODULE.score_text


def test_normalization_preserves_case_and_punctuation_but_collapses_whitespace():
    assert normalize_text("  Café\tA  B! ") == "Café A B!"


def test_edit_distance_counts_substitution_insertion_and_deletion():
    assert edit_distance(list("cat"), list("cut")) == 1
    assert edit_distance(list("cat"), list("cats")) == 1
    assert edit_distance(list("cats"), list("cat")) == 1


def test_exact_match_has_zero_error():
    result = score_text("Hello, World!", "Hello, World!")
    assert result["cer"] == 0
    assert result["wer"] == 0


def test_case_and_punctuation_are_scored():
    result = score_text("Hello!", "hello")
    assert result["character_errors"] > 0
    assert result["word_errors"] == 1


def test_empty_reference_policy():
    assert score_text("", "")["cer"] == 0
    assert score_text("", "inserted")["cer"] == 1
    assert score_text("", "inserted")["wer"] == 1


def test_report_uses_micro_averages_and_condition_groups():
    manifest = {
        "corpus_name": "test",
        "version": "1",
        "samples": [
            {"id": "a", "condition": "clean", "expected_text": "abc"},
            {"id": "b", "condition": "noisy", "expected_text": "a"},
        ],
    }
    report = build_report(manifest, {"a": "abx", "b": "a"})
    assert report["overall"]["cer"] == pytest.approx(1 / 4)
    assert report["by_condition"]["clean"]["cer"] == pytest.approx(1 / 3)
    assert report["by_condition"]["noisy"]["cer"] == 0
    assert [row["sample_id"] for row in report["samples"]] == ["a", "b"]


def test_report_rejects_missing_and_unknown_predictions():
    manifest = {"corpus_name": "test", "version": "1", "samples": [
        {"id": "a", "condition": "clean", "expected_text": "abc"}
    ]}
    with pytest.raises(ValueError, match="Prediction IDs mismatch"):
        build_report(manifest, {})
    with pytest.raises(ValueError, match="Prediction IDs mismatch"):
        build_report(manifest, {"a": "abc", "extra": "x"})
