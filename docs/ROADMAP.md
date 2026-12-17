# Development roadmap

## Foundation and architecture

- [x] Establish package structure, shared result contracts, CLI, optional REST, and CSnakes facade.
- [x] Add initial lightweight text, PDF, spreadsheet, and image extractors.
- [x] Define source-traceable content blocks and context-preserving OCR observations.
- [x] Add optional OCR and image-preprocessing experiments.
- [x] Confirm the project boundary as a domain-independent Document Intelligence Layer.
- [x] Research Docling as the general document-processing foundation.
- [x] Add an isolated Docling adapter preserving the native DoclingDocument.
- [x] Make Docling the default backend for the shared application service.
- [x] Retain the original extractors only through an explicit legacy comparison backend.
- [x] Carry the native document representation into DocumentContext.

## Validation and capability milestones

- [x] Validate real conversion of PDF, DOCX, PPTX, XLSX, HTML, Markdown, CSV, standalone raster images and image-only scanned PDFs in the dedicated Docling integration job.
- [x] Validate a real DOCX fixture containing an embedded picture, including extracted pixels and the matching content-block asset reference.
- [ ] Verify picture-caption links on real formats where Docling supplies explicit references; DOCX currently preserves the caption as separate text but does not expose an explicit link in the tested fixture.
- [x] Verify reading order and hierarchy against a real DOCX fixture in CI, including explicit parent-child reference resolution to normalized block IDs.
- [ ] Complete provenance validation across supported formats; the real PDF fixture verifies page number, bounding box and coordinate origin. The tested DOCX pipeline currently emits no bounding boxes, so the adapter preserves missing geometry without synthesis.
- [x] Normalize Docling table cell text, grid coordinates, spans and header/section flags while retaining the native table and Markdown view; unit-tested and verified against a real DOCX table in CI.
- [x] Add typed normalized references for Docling parent, child, caption, reference and footnote relationships; verify adapter mapping with unit tests.
- [ ] Verify supported Docling and Python versions, Windows installation, model caching and local/offline execution.
- [ ] Benchmark OCR engines against a shared representative corpus before selecting defaults.
- [ ] Integrate OpenCV only where benchmarks demonstrate a measurable preprocessing gap.
- [x] Add a dedicated CI job that installs Docling and performs real document conversions without mocking the converter.
- [x] Validate the real Docling integration job in CI for DOCX embedded images, structured table cells, reading order and hierarchy, PDF page-level provenance, Office formats, text formats, raster OCR and scanned-PDF OCR.\n- [x] Validate deterministic missing-file/directory errors and the declared common-extension capability list.
- [x] Extend real-format coverage to PPTX, XLSX, HTML, Markdown, CSV, standalone raster-image OCR and image-only scanned-PDF OCR.
- [ ] Add Windows and CSnakes CI gates.
- [ ] Add document-level validation, confidence reporting and human-review hooks.
- [ ] Retire legacy extractors only after output parity and migration checks.
- [ ] Add packaging, release automation and user documentation.

Relationship normalization preserves explicit Docling reference IDs only; it does not infer semantic links. The real DOCX fixture confirms that the caption paragraph survives as a distinct text block, but Docling does not expose a picture-to-caption reference for that fixture. The adapter deliberately leaves the relationship unset rather than guessing from proximity or order.

The real PDF fixture verifies extracted text and source page provenance (page number, bounding box and coordinate origin). Real conversion fixtures also cover DOCX, PPTX, XLSX, HTML, Markdown, CSV, standalone raster OCR and image-only scanned-PDF OCR. The latest dedicated integration job and standard test/Ruff job passed. This closes the Set 2 format-coverage baseline; Windows/CSnakes and format-specific edge cases remain later validation work.

Every milestone must distinguish mocked tests from real conversion evidence. The layer remains domain-neutral; domain-specific interpretation belongs in consuming applications.
