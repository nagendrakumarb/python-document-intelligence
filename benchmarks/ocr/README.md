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

## Run OCR engines

Run both execution paths separately against the same generated image files:

```bash
python benchmarks/ocr/run_engine.py docling --output benchmarks/ocr/results/docling.json
python benchmarks/ocr/run_engine.py easyocr --output benchmarks/ocr/results/easyocr.json
python benchmarks/ocr/score.py benchmarks/ocr/results/docling.json --output benchmarks/ocr/results/docling-report.json
python benchmarks/ocr/score.py benchmarks/ocr/results/easyocr.json --output benchmarks/ocr/results/easyocr-report.json
```

Install `.[docling-easyocr,images]` for the Docling pipeline configured with its EasyOCR OCR engine, and `.[ocr,images]` for direct EasyOCR. The runner writes raw prediction JSON and a sidecar metadata file with package versions, platform, per-sample runtime and failures. These are separate execution paths but currently share the EasyOCR recognition engine; this comparison evaluates integration-path differences, not independent OCR model quality. Keep generated results out of source control unless a run is intentionally archived.

The scorer is engine-independent. Do not declare a winner until real runs have completed on the same corpus and the recorded configurations and failures have been reviewed.

## Controlled preprocessing experiments

The preprocessing runner holds the OCR engine (direct EasyOCR), language configuration and source corpus constant. It compares an untouched baseline with isolated deskew, denoising, contrast enhancement and adaptive-threshold variants, plus one combined variant:

```bash
python -m pip install -e ".[ocr,opencv,images]"
python benchmarks/ocr/run_preprocessing.py --output-dir benchmarks/ocr/results/preprocessing
```

Each variant produces raw prediction JSON and a scored per-sample/per-condition report. The metadata records the exact preprocessing options, package versions, platform, per-sample runtime and failures. Processed images are temporary; source corpus images are not overwritten.

This is an experiment harness, not evidence that any operation improves recognition. Review CER/WER by sample and condition, along with failures and runtime, before recommending or enabling preprocessing. The small synthetic corpus supports only preliminary engineering observations, not production accuracy claims.

## Automated benchmark run

The repository's **OCR benchmark** GitHub Actions workflow runs the direct EasyOCR baseline, the Docling/EasyOCR integration path, scoring and the controlled preprocessing matrix on pushes affecting OCR benchmark sources. It can also be started manually from the Actions tab. Raw predictions, reports and runtime metadata are uploaded as a 30-day workflow artifact. The workflow uses a CPU GitHub-hosted runner; first execution may download OCR model weights and can take several minutes. The two engine paths share EasyOCR and must not be interpreted as a comparison of independent recognition models.


## First measured run — 2026-12-19

GitHub Actions run `50522069873` completed successfully on the CPU runner. It used Python 3.11.18, EasyOCR 1.7.2, Torch 2.16.0, Docling 2.159.1 and OpenCV 5.1.0.95. The raw predictions, per-sample reports and metadata were uploaded as artifact `ocr-benchmark-82c55c85dafbac2796b39412470c707cf0808b71`.

| Execution / preprocessing variant | CER | WER |
| --- | ---: | ---: |
| Direct EasyOCR baseline | 10.15% | 6.06% |
| Docling + EasyOCR baseline | 10.15% | 6.06% |
| No preprocessing | 10.15% | 6.06% |
| Auto-deskew | 13.20% | 12.12% |
| Denoise | 10.15% | 6.06% |
| Contrast enhancement | 10.15% | 6.06% |
| Adaptive threshold | 10.15% | 6.06% |
| Deskew + denoise + contrast | 13.20% | 12.12% |

The two baseline paths produced the same aggregate scores and share EasyOCR; this does not compare independent recognition models. All five samples were processed without runner failures. Four synthetic conditions were transcribed exactly. The single skewed sample accounted for all baseline errors (CER 60.61%, WER 40.00%). Auto-deskew and the combined variant worsened that sample (CER 78.79%, WER 80.00%); the other isolated operations did not change its result. On this corpus, preprocessing did not demonstrate an accuracy benefit. Do not enable deskew or the combined pipeline as a universal default based on these results.

These measurements are deliberately narrow: five synthetic English printed-text images are not representative of real documents, handwriting, multilingual scripts, camera photographs, complex layouts or difficult scans. The result is an engineering baseline, not a production accuracy claim or an engine-selection decision. Broader, independently sourced ground-truth material is required before selecting specialist OCR engines or tuning defaults.
