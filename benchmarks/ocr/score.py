"""Reproducible character- and word-error scoring for OCR benchmark runs."""

from __future__ import annotations

import argparse
import json
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"


def normalize_text(text: str) -> str:
    """Apply NFKC Unicode normalization and collapse all whitespace.

    Case and punctuation are intentionally preserved.
    """
    return " ".join(unicodedata.normalize("NFKC", text).split())


def edit_distance(reference: list[str], hypothesis: list[str]) -> int:
    """Return Levenshtein distance using O(min(n, m)) memory."""
    if len(reference) < len(hypothesis):
        reference, hypothesis = hypothesis, reference
    previous = list(range(len(hypothesis) + 1))
    for i, ref_token in enumerate(reference, start=1):
        current = [i]
        for j, hyp_token in enumerate(hypothesis, start=1):
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + (ref_token != hyp_token),
            ))
        previous = current
    return previous[-1]


def _rate(errors: int, units: int) -> float:
    # Empty reference: exact empty match is 0%; any insertion is 100%.
    return errors / units if units else (0.0 if errors == 0 else 1.0)


def score_text(reference: str, hypothesis: str) -> dict[str, Any]:
    normalized_reference = normalize_text(reference)
    normalized_hypothesis = normalize_text(hypothesis)
    reference_chars = list(normalized_reference)
    hypothesis_chars = list(normalized_hypothesis)
    reference_words = normalized_reference.split()
    hypothesis_words = normalized_hypothesis.split()
    char_errors = edit_distance(reference_chars, hypothesis_chars)
    word_errors = edit_distance(reference_words, hypothesis_words)
    return {
        "reference": reference,
        "hypothesis": hypothesis,
        "normalized_reference": normalized_reference,
        "normalized_hypothesis": normalized_hypothesis,
        "character_errors": char_errors,
        "reference_characters": len(reference_chars),
        "cer": _rate(char_errors, len(reference_chars)),
        "word_errors": word_errors,
        "reference_words": len(reference_words),
        "wer": _rate(word_errors, len(reference_words)),
    }


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    char_errors = sum(row["character_errors"] for row in rows)
    chars = sum(row["reference_characters"] for row in rows)
    word_errors = sum(row["word_errors"] for row in rows)
    words = sum(row["reference_words"] for row in rows)
    return {
        "samples": len(rows),
        "character_errors": char_errors,
        "reference_characters": chars,
        "cer": _rate(char_errors, chars),
        "word_errors": word_errors,
        "reference_words": words,
        "wer": _rate(word_errors, words),
    }


def build_report(manifest: dict[str, Any], predictions: dict[str, str]) -> dict[str, Any]:
    samples = manifest["samples"]
    expected_ids = {sample["id"] for sample in samples}
    actual_ids = set(predictions)
    missing = sorted(expected_ids - actual_ids)
    unknown = sorted(actual_ids - expected_ids)
    if missing or unknown:
        raise ValueError(f"Prediction IDs mismatch; missing={missing}, unknown={unknown}")

    rows = []
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sample in samples:
        row = {
            "sample_id": sample["id"],
            "condition": sample["condition"],
            **score_text(sample["expected_text"], predictions[sample["id"]]),
        }
        rows.append(row)
        grouped[sample["condition"]].append(row)

    return {
        "corpus_name": manifest["corpus_name"],
        "corpus_version": manifest["version"],
        "normalization": "Unicode NFKC; collapse whitespace; preserve case and punctuation",
        "aggregation": "micro-average: total edit errors divided by total reference units",
        "overall": _summary(rows),
        "by_condition": {condition: _summary(grouped[condition]) for condition in sorted(grouped)},
        "samples": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path, help="JSON object mapping sample IDs to recognized_text strings")
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    predictions = json.loads(args.predictions.read_text(encoding="utf-8"))
    if not isinstance(predictions, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in predictions.items()
    ):
        raise ValueError("Predictions must be a JSON object of sample ID to text string")
    report = build_report(manifest, predictions)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Scored {report['overall']['samples']} samples; CER={report['overall']['cer']:.4f}, WER={report['overall']['wer']:.4f}")


if __name__ == "__main__":
    main()
