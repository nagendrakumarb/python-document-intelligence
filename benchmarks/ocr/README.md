# OCR benchmark corpus

This directory contains the versioned **docintel-ocr-baseline 1.0.0** corpus manifest and deterministic image generator.

## Generate

Install the project's image extra, then run:

```bash
python -m pip install -e ".[images]"
python benchmarks/ocr/generate_corpus.py
```

Images are generated under `benchmarks/ocr/generated/` (or pass `--output-dir`). Generated PNGs are intentionally not committed: the manifest and generator are the versioned source, avoiding binary churn while keeping the fixtures reproducible.

## Initial coverage

Five synthetic English printed-text samples cover clean print, low resolution, fixed skew, low contrast and deterministic pixel noise. Each sample includes exact ground-truth text and a condition label.

This is a controlled engineering baseline, **not** a representative production corpus. It does not yet cover handwriting, multilingual scripts, photographs, real-world scans, tables, or mixed visual/text semantics. Those must be added as separately sourced and documented samples before broad accuracy claims.

## Benchmark rules

- Keep the manifest version fixed for a benchmark report.
- Never edit expected text to match an engine's output.
- Preserve raw recognized text; apply only an explicitly documented scoring normalization.
- Report per-sample and per-condition results as well as aggregate CER/WER.
- Record OCR engine/model versions, language configuration, preprocessing options, runtime, hardware and failures.
- Compare engines on identical generated image files. Evaluate preprocessing as a separate controlled run.
- Do not treat engine confidence as calibrated accuracy.

## Scoring

Run the scorer against a JSON object mapping every manifest sample ID to its raw recognized text:

```bash
python benchmarks/ocr/score.py predictions.json --output report.json
```

The scorer requires exactly one prediction for every sample. It reports per-sample, per-condition and overall CER/WER. Normalization uses Unicode NFKC and collapses whitespace; case and punctuation remain significant. CER/WER are micro-averages (total edit distance divided by total reference characters/words), not averages of sample rates. For an empty reference, an empty hypothesis scores 0 and a non-empty hypothesis scores 1. Raw reference and hypothesis text are retained in the report.

The scorer is engine-independent. It does not run OCR or establish an OCR winner; engine runners and measured baselines are subsequent milestones.
