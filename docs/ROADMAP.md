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

## P1 — Cross-page visual reconstruction

- [x] Preserve exact embedded PDF images when source-object identity and opposing-edge placement continuity prove that consecutive page fragments are one visual.
- [x] Register separately rasterized overlapping fragments using OpenCV feature matching and geometric verification; prefer SIFT with ORB fallback.
- [x] Preserve original fragments, source-page/block identity, coordinates, provenance and reconstruction evidence.
- [x] Keep ambiguous or insufficiently overlapping fragments separate and route them to review; never merge based on page adjacency alone.
- [x] Add regression coverage for reconstruction, false-merge prevention, rotation, coordinate origin and resume context.
- [x] Verify standard tests/Ruff, real Docling integration and real OCR integration together: commit `e0585a622c640781c8df59338ae235ab49ba11ee`, GitHub Actions run `51290499812` (run #527), all three jobs successful.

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

## Set 4 acceptance boundary — automated versus desktop proof

Automated verification already completed:
- [x] Python CI passes on the current core (commit `9322a3f`, run `51278768771`).
- [x] ProfessionalHub Windows CI passes Creator restore, engine/application tests, desktop packaging and an in-process CSnakes text/PDF runtime smoke test (run `51113108013`).
- [x] Task Center headless tests cover editable draft persistence, image association, visual-only review and source-change invalidation.
- [ ] These automated checks do not prove interactive desktop usability or first-run provisioning.

Local Windows acceptance still required:
- [ ] Launch Creator from a clean profile and verify first-use CPython provisioning; restart and verify runtime reuse.
- [ ] Import one representative PDF, DOCX, PPTX, XLSX, CSV, Markdown file and standalone image.
- [ ] For each import, observe partial results in Task Center while continuing to use the Creator workspace.
- [ ] Open a DOCX containing an embedded image and a PPTX containing image-only slide content; verify original image preservation and whether OCR observations are attached to the correct visual block. Record cases where OCR is skipped or fails; do not treat missing observations as proof that OCR ran.
- [ ] Edit and save a review draft, close/reopen Creator, and verify the draft and source-image association remain correct.
- [ ] Stop a sufficiently large import, resume it, and verify checkpointed records are replayed without duplicates.
- [ ] Change the source file after saving a draft and verify stale review data is rejected.
- [ ] Confirm final import occurs only after explicit user approval.

Do not mark Set 4 or Set 5 complete based on CI alone. Record the tested document names, formats, outcomes and any warnings after the local acceptance run. The already user-tested manual option-correction/import workflow is accepted and must not be requested again.

## Set 5 — Production acceptance and release

**Current handoff state:** implementation and automated CI gates are ready for local user acceptance. P1 cross-page visual reconstruction is complete; Set 4/Set 5 remain open only for the listed Windows desktop acceptance and release gates. Do not represent CI as a substitute for desktop testing.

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
