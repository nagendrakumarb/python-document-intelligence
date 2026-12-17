# Development roadmap

- [x] Establish package structure and shared result contracts.
- [x] Add extractor registry and dependency-free text extraction.
- [x] Add CLI and optional REST adapter over the same core.
- [x] Add initial unit tests and CI workflow.
- [x] Add PDF page text and embedded-image extraction (PyMuPDF).
- [x] Add Excel workbook/sheet extraction (openpyxl).
- [x] Add image metadata extraction and original-byte preservation (Pillow).
- [x] Define context-preserving content blocks, source locations, attached OCR observations, and processing-plan contracts.
- [x] Add an initial Document Intelligence Manager and conservative contextual routing policy.
- [ ] Populate ordered content blocks from each extractor without losing reading order or image relationships.
- [ ] Add optional EasyOCR integration as a supported OCR engine.
- [ ] Add OCR engine interface and benchmark EasyOCR against PaddleOCR/Tesseract on a shared English test corpus.
- [ ] Add model-assisted contextual routing for native text, OCR, visual, table, and multimodal processing.
- [ ] Add image/diagram understanding while preserving visual context.
- [ ] Add structured question, option, answer, and explanation extraction.
- [ ] Add reviewable question/image association suggestions.
- [ ] Add confidence, validation, and source-location reporting.
- [ ] Add CSnakes runtime compatibility tests and .NET integration sample.
- [ ] Add sample documents, tutorials, packaging, release automation, and handover guide.

Each milestone must include tests, documentation, and a clear statement of supported formats and known limitations. Accuracy claims must be based on benchmark results, not assumptions.
