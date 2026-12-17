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
- [x] Add a pluggable OCR engine contract and lazy EasyOCR adapter.
- [x] Add OCR confidence and bounding-box observations attached to original visual blocks.
- [x] Add optional OpenCV preprocessing for rotation, deskew, denoising, contrast, resizing, and thresholding.
- [x] Track affine coordinate transformations from processed pixels back to source-image pixels.
- [ ] Populate ordered content blocks from each extractor without losing reading order or image relationships.
- [ ] Benchmark EasyOCR against PaddleOCR/Tesseract on a shared English test corpus.
- [ ] Add orientation detection and document-specific preprocessing profiles.
- [ ] Add model-assisted contextual routing for text, OCR, visual, table, and multimodal processing.
- [ ] Add image/diagram understanding while preserving visual context.
- [ ] Add structured question, option, answer, and explanation extraction.
- [ ] Add reviewable question/image association suggestions.
- [ ] Add confidence, validation, and source-location reporting.
- [ ] Add CSnakes runtime compatibility tests and .NET integration sample.
- [ ] Add tutorials, packaging, release automation, and handover guide.

Each milestone includes tests, documentation, supported capabilities, and known limitations. Accuracy claims must be benchmark-based.
