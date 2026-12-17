# Development roadmap

## Set 1 — Document structure and context preservation

- [x] Establish shared contracts, backend coordination and native-document retention.
- [x] Preserve reading order, hierarchy, tables/cells, image assets, typed relationships and available provenance.
- [x] Validate known importer limitations without inventing missing metadata or relationships.

## Set 2 — Complete document-format coverage

- [x] Real Docling integration coverage for PDF, DOCX, PPTX, XLSX, HTML, Markdown, CSV, standalone raster images and image-only scanned PDFs.
- [x] Validate embedded DOCX image extraction, normalized table cells, reading order and hierarchy.
- [x] Validate PDF page number, bounding box and coordinate origin.
- [x] Validate invalid source paths and declared common-extension capability boundaries.
- [x] Update README, architecture and roadmap with verified coverage and importer limitations.
- [x] Pass standard tests, Ruff and the dedicated real-Docling integration CI job (latest verified run: GitHub Actions run 50092270319).

## Set 3 — OCR, image intelligence and accuracy

### Existing baseline inventory

- [x] Inspect existing EasyOCR adapter, observation/confidence contract and visual-block attachment.
- [x] Inspect optional OpenCV preprocessing operations and source-coordinate transform support.
- [x] Confirm real Docling OCR integration for standalone raster images and image-only scanned PDFs.
- [x] Build a fixed, versioned synthetic benchmark corpus with exact ground-truth transcriptions and condition labels (clean, low-resolution, skewed, low-contrast and deterministic noise).
- [x] Add reproducible CER/WER scoring, strict prediction coverage checks, per-sample/per-condition reports and micro-averaged corpus metrics.
- [x] Implement the reproducible OCR execution-path runner and verify its CI import/validation behavior (actual engine measurements pending).
- [x] Implement a controlled EasyOCR preprocessing experiment matrix (baseline, isolated operations and one combined variant); add per-sample scoring and run metadata.
- [ ] Execute real OCR baselines and preprocessing experiments; review measured results and failures.
- [ ] Decide whether specialist engines or OpenCV recommendations are justified by evidence.
- [x] Add a real-Docling DOCX integration test proving OCR observations remain attached to their originating picture while surrounding prose and captions remain separate and ordered.
- [ ] Validate real OCR on mixed visual-plus-text material, multilingual scripts and difficult scans.
- [x] Add conservative OCR confidence bands and explicit human-review flags; raw engine scores are not represented as calibrated probabilities.

## Set 4 — Windows and local .NET integration

- [ ] Verify supported Python and Docling versions on Windows.
- [ ] Validate installation, model caching and offline operation.
- [ ] Validate in-process CSnakes integration and error propagation.
- [ ] Confirm library, CLI and CSnakes adapters share the same core.

## Set 5 — Production readiness and release

- [ ] Add Windows/CSnakes CI gates and regression coverage.
- [ ] Review packaging, dependency and model licensing/security.
- [ ] Complete documentation, versioning and release automation.
- [ ] Retire legacy extractors only after parity and migration checks.

## Validation rules

Every milestone must distinguish mocked tests from real engine conversion. Accuracy claims require a fixed corpus, ground truth, repeatable settings and recorded engine versions. Domain-specific interpretation belongs in consuming applications; this repository remains the general-purpose Document Intelligence Layer.
