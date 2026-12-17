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

- [ ] Validate real conversion of PDF, DOCX, PPTX, XLSX, HTML, Markdown, CSV and image samples.
- [ ] Add a real-format integration fixture containing an embedded picture and verify its extracted pixels and asset reference.
- [ ] Verify picture payload extraction and stable asset references with real embedded-picture documents; do not treat picture IDs as image bytes.
- [ ] Verify layout, reading order, table cells, hierarchy and provenance survive normalization.
- [ ] Verify supported Docling and Python versions, Windows installation, model caching and local/offline execution.
- [ ] Benchmark OCR engines against a shared representative corpus before selecting defaults.
- [ ] Integrate OpenCV only where benchmarks demonstrate a measurable preprocessing gap.
- [x] Add a dedicated CI job that installs Docling and performs a real DOCX conversion without mocking the converter.
- [ ] Validate the real Docling integration job in CI, then extend real-format coverage to PDF, PPTX, XLSX, HTML, Markdown, CSV and images.
- [ ] Add Windows and CSnakes CI gates.
- [ ] Add document-level validation, confidence reporting and human-review hooks.
- [ ] Retire legacy extractors only after output parity and migration checks.
- [ ] Add packaging, release automation and user documentation.

Every milestone must distinguish mocked tests from real conversion evidence. The layer remains domain-neutral; domain-specific interpretation belongs in consuming applications.
