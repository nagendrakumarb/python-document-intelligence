# Delivery roadmap

## Mission

Deliver a local-first, format-neutral Document Intelligence Layer. It must preserve structure and context, progressively process large sources, expose complete logical records to a handler, and recover safely. Question extraction is one downstream application; the core must not assume every source contains questions.

## Set 1 — Incremental processing engine

- [x] Establish a producer/handler pipeline with one bounded in-memory queue.
- [x] Persist pending tasks before they enter the in-memory queue.
- [x] Add atomic per-record checkpoints, source fingerprints, stable record IDs and idempotent commits.
- [x] Preserve unfinished cross-unit assembly state and replay pending/completed records safely.
- [x] Add tests for interrupted processing, completed-record replay and duplicate prevention.

## Set 2 — Progressive source extraction

- [x] Add bounded PDF page/content-block extraction with source locations and image references.
- [x] Add progressive DOCX paragraph/table/image units and PPTX slide/table/image units.
- [x] Add XLSX/XLSM row and CSV row readers.
- [x] Add bounded TXT/Markdown chunks and visual-first standalone image units.
- [x] Add a single format-neutral source dispatcher with explicit unsupported-format errors.
- [x] Normalize table cells from Docling, CSV, Excel, Word and PowerPoint into a versioned common grid while retaining native metadata.
- [x] Verify native table structure, cell coordinates, spans and explicit header flags; do not guess headers when the source does not identify them.

## Set 3 — Format-neutral document interpretation

- [x] Add generic ContentRecord and DocumentAnalysis records independent of exam/question domain.
- [x] Group explicitly related blocks into coherent composite records; preserve unresolved relationships for review.
- [x] Preserve parser-provided semantic roles, document title, section hierarchy and inherited section context.
- [x] Expose normalized table grids at interpreted-record level without flattening tables into plain text.
- [x] Keep OCR observations attached to their originating visual blocks, with engine, confidence, bounding box and asset identity.
- [x] Add conservative confidence bands and human-review reasons; engine scores are not presented as calibrated probabilities.
- [ ] Broader multilingual-script, handwriting and difficult real-scan accuracy validation remains open. The existing measured corpus is synthetic English print and is not production-accuracy evidence.

## Set 4 — CSnakes and Creator progressive integration

- [x] Add a generic checkpointed record pipeline over the registered progressive source formats.
- [x] Keep the optimized page-level PDF resume path; generic PDF calls delegate to it.
- [x] Keep question interpretation as an optional downstream policy over generic source units.
- [x] Recognize question markers in native text and structured table cells without changing the domain-neutral source model.
- [x] Add a JSONL CSnakes bridge that streams progress and completed records and replays checkpointed records on resume.
- [x] Update Creator to consume progressive record events for PDF, DOCX, PPTX, XLSX/XLSM, CSV, TXT and Markdown.
- [x] Replace repeated whole-file JSONL polling with a byte-offset tailer; retain incomplete UTF-8/JSONL fragments between polls.
- [x] Keep the Creator import review and user-approval workflow; progress summaries appear while processing, and the full editable review opens when extraction completes.
- [x] Creator restore, engine tests and application build pass with the validated submodule pin (run 50812191559) and after the latest file-picker/preflight updates (run 50812325115).
- [x] Pin the fully green Python Document Intelligence core in the ProfessionalHub submodule and pass Creator restore, Engine tests and application build (run 50812191559).
- [ ] Verify first-use CSnakes provisioning and actual document import in the local Windows Creator application.

**Known progressive-path boundaries:** standalone image files retain the existing OCR-first extraction path. Legacy binary DOC/XLS and other formats without a progressive adapter retain the established extraction fallback. DOCX/PPTX inline images are preserved with their source context; per-image OCR in those progressive adapters remains a follow-up validation item.

## Set 5 — Production acceptance and release

- [ ] Run real mixed-format acceptance: PDF, DOCX, PPTX, XLSX, CSV, text and image-heavy sources.
- [ ] Prove a large 200+ page document produces usable partial results while later source units continue processing.
- [ ] Stop and resume Creator imports; prove no completed record is lost or duplicated.
- [ ] Verify cross-page and cross-block relationships, table grids, visual context and human-review flags against real documents.
- [ ] Verify first-run Python provisioning, offline subsequent startup, dependency/model licensing and Windows packaging.
- [ ] Finish architecture, operations, troubleshooting and handover documentation.
- [ ] Complete final release and production-readiness review.

## Deferred workstreams

- No HTTP server, REST API, hosting, Cloudflare or Blazor WebAssembly integration is active. ProfessionalHub's Blazor WebAssembly application remains Python-free.
- Any future REST API must be a thin adapter over this same Python core and requires separate authorization.
- Son's Python learning/handover work begins after the local Creator production milestone and the working foundation/docs are complete.

## Validation rules

A code build is not a Windows runtime acceptance test. Mocked tests are not real engine conversion. Accuracy claims require fixed ground truth and repeatable settings. Domain-specific interpretation belongs in consuming applications; this repository remains the general-purpose Document Intelligence Layer.
