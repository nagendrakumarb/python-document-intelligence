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
- [x] Execute direct EasyOCR and Docling/EasyOCR baselines plus the six-variant preprocessing matrix; archive raw predictions, reports and runtime metadata (GitHub Actions run 50522069873).
- [x] Review measured CER/WER: baseline 10.15% CER / 6.06% WER on the five-sample synthetic corpus; preprocessing did not improve the aggregate result, and auto-deskew/combined processing worsened the skew sample.
- [x] Record the evidence-based decision: retain the existing optional preprocessing capabilities, but do not enable deskew or combined preprocessing as universal defaults; no specialist engine selection is justified by this corpus.

- [x] Add a real-Docling DOCX integration test proving OCR observations remain attached to their originating picture while surrounding prose and captions remain separate and ordered.
- [x] Validate actual EasyOCR output on mixed visual-plus-text material: the real DOCX integration test extracts an embedded diagram, recognizes its printed label and number, and verifies observations remain attached to the originating image while surrounding prose stays separate and ordered (GitHub Actions runs 50609501761 and 50611154031).
- [ ] Broader multilingual-script, handwriting and difficult real-scan accuracy validation remains open; the current measured corpus is synthetic English print and must not be treated as production accuracy evidence.
- [x] Add conservative OCR confidence bands and explicit human-review flags; raw engine scores are not represented as calibrated probabilities.
- [x] Add optional manager-level OCR orchestration that attaches observations to the originating visual block, preserves the source asset and emits warnings on expected OCR failures; unit tests, adapter-contract tests, OCR confidence assessment tests, Ruff, real EasyOCR and real-Docling integration jobs passed in GitHub Actions run 50612173169.
- [x] Add a typed, versioned JSON bridge for direct CSnakes calls, exposing capabilities, extraction results, processing decisions and structured errors; API/HTTP functionality is not part of this bridge.

## Required production gate — CSnakes + local Creator (before Set 4)

- [ ] Initialize the Python runtime from the local Windows Creator application through CSnakes.
- [ ] Call the Document Intelligence core directly in-process; no local HTTP server or cloud dependency for Creator processing.
- [ ] Validate Word, Excel, CSV, PDF and image inputs end to end, including OCR and structured results.
- [ ] Validate error propagation, cancellation/large-document behavior and resource cleanup.
- [ ] Package the Python runtime, dependencies and OCR model assets for production-like Windows deployment.
- [ ] Complete end-to-end Windows acceptance tests and confirm Creator is production-usable.

## Set 4 — Advanced Python document intelligence

- [ ] Extend general-purpose document intelligence only where validated gaps justify it.
- [ ] Address the documented multilingual, handwriting and difficult-scan validation gaps using suitable ground-truth material.
- [ ] Add further processing strategies only when measured evidence demonstrates a real need.

### Deferred separate workstream — API development and son training

- [ ] No API implementation, framework selection, HTTP server, hosting or deployment work is active in the current delivery.
- [ ] After the local Creator production milestone, plan a separate project-specific learning and implementation workstream for the user's son. It should teach the existing system's purpose, architecture, processing flow and component responsibilities through practical Python work, with an API as one later application of that understanding.
- [ ] Any future API should be an adapter over the same Python core, not duplicated processing logic; begin only with the user's explicit authorization.

## Set 5 — Production release and Blazor integration

- [ ] Add Windows/CSnakes CI gates with regression coverage. API CI is deferred with API development.
- [ ] Review packaging, dependency and model licensing/security.
- [ ] Complete documentation, versioning and release automation.
- [ ] Blazor WebAssembly API integration is deferred; do not begin until separately authorized.
- [ ] Retire legacy extractors only after parity and migration checks.

## Validation rules

Every milestone must distinguish mocked tests from real engine conversion. Accuracy claims require a fixed corpus, ground truth, repeatable settings and recorded engine versions. Domain-specific interpretation belongs in consuming applications; this repository remains the general-purpose Document Intelligence Layer.
