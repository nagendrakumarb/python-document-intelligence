# Context-preserving content model

## Why this exists

A document is not always a bag of independent text and image files. A puzzle, graph, labelled scientific diagram, or illustrated instruction can only be understood by considering words, shapes, positions, and visual relationships together.

The content model preserves context before any recognition or interpretation step.

## Normalized blocks

Every built-in extractor now emits initial normalized blocks:

- Plain text produces a text block for the complete source.
- PDF produces page-linked native-text blocks and image blocks. Image records and blocks share stable asset identifiers; image placement boxes are recorded in PDF points where PyMuPDF exposes them.
- Excel produces one table block per populated worksheet, retaining the cell matrix and worksheet source range.
- Image files produce an image block with original pixel dimensions and a pixel-coordinate bounding box.

Each block has a stable identifier and sequence number, a kind, source location, and optional text and/or original asset identifier. OCR text observations can be attached later to the visual block where they were found; they must not automatically become unrelated paragraphs.

## Ordering and limitations

Sequence numbers provide deterministic extraction order, not a guarantee of exact visual reading order. In PDFs, page text is currently grouped into a page-level block and embedded images follow it. Reconstructing mixed text/image reading order requires a layout-aware pass. PDF image bounding boxes can be absent for unusual or reused image resources; the original image is still preserved.

## Processing plans

The manager proposes native text extraction, OCR, visual understanding, multimodal understanding, table structure analysis, preserve-only handling, or human review. Each decision records its rationale, optional confidence, and whether review is required.

The current routing policy is deterministic and conservative. It is not a substitute for a vision-language model. Model-assisted routing will be added only with benchmark tests and review controls.

## Important limitation

The content blocks are a source-traceable normalization foundation; they do not themselves provide visual reasoning. OCR and vision/multimodal models must be integrated and evaluated in later milestones. No engine is assumed to be 100% accurate.
