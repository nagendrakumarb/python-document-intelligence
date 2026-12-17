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
- [ ] Validate a real DOCX fixture containing an embedded picture, including extracted pixels and the matching content-block asset reference.
- [ ] Verify layout, reading order, table cells, hierarchy and provenance survive normalization.
- [x] Add typed normalized references for Docling parent, child, caption, reference and footnote relationships; verify adapter mapping with unit tests.
- [ ] Verify supported Docling and Python versions, Windows installation, model caching and local/offline execution.
- [ ] Benchmark OCR engines against a shared representative corpus before selecting defaults.
- [ ] Integrate OpenCV only where benchmarks demonstrate a measurable preprocessing gap.
- [x] Add a dedicated CI job that installs Docling and performs a real DOCX conversion without mocking the converter.
- [ ] Validate the real Docling integration job in CI, then extend real-format coverage to PDF, PPTX, XLSX, HTML, Markdown, CSV and images.
- [ ] Add Windows and CSnakes CI gates.
- [ ] Add document-level validation, confidence reporting and human-review hooks.
- [ ] Retire legacy extractors only after output parity and migration checks.
- [ ] Add packaging, release automation and user documentation.

Relationship normalization currently preserves explicit Docling reference IDs only; it does not infer semantic links. Real-document integration coverage must verify these relationships before this milestone is considered fully validated.

Every milestone must distinguish mocked tests from real conversion evidence. The layer remains domain-neutral; domain-specific interpretation belongs in consuming applications.
