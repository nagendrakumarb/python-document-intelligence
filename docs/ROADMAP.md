# Development roadmap

## Foundation and architecture

- [x] Establish package structure, shared result contracts, CLI, optional REST, and CSnakes facade.
- [x] Add initial text, PDF, spreadsheet, and image extraction.
- [x] Define source-traceable content blocks and context-preserving OCR observations.
- [x] Add optional OCR and image-preprocessing experiments.
- [x] Confirm the project boundary as a domain-independent Document Intelligence Layer.
- [x] Research Docling as the primary general document-processing foundation.
- [x] Add an isolated, optional Docling adapter that preserves the native DoclingDocument.

## Next milestones

- [ ] Validate Docling conversion on representative PDF, DOCX, PPTX, XLSX, HTML, and image samples.
- [ ] Verify supported Python versions, Windows installation, model caching, and local/offline execution.
- [ ] Benchmark Docling OCR engines, including EasyOCR, against a shared representative corpus.
- [ ] Make Docling the default backend after compatibility and quality checks.
- [ ] Retire duplicate format-specific extractors only after parity is demonstrated.
- [ ] Expose native structure, tables, images, reading order, and provenance consistently through the facade.
- [ ] Add document-level validation, confidence reporting, and human-review hooks.
- [ ] Add optional visual understanding integrations where Docling alone is insufficient.
- [ ] Add CSnakes runtime compatibility tests and a .NET integration sample.
- [ ] Add packaging, release automation, and user documentation.

The layer remains domain-neutral. Domain-specific interpretation belongs in consuming applications. Every migration milestone must include tests and a clear statement of verified capabilities and limitations.
