# Context-preserving content model

## Why this exists

A document is not always a bag of independent text and image files. A puzzle, graph, labelled scientific diagram, or illustrated instruction can only be understood by considering words, shapes, positions, and visual relationships together.

The content model therefore preserves context before any recognition or interpretation step.

## Normalized blocks

Each `ContentBlock` has:

- A stable block identifier and sequence number.
- A kind: text, image, table, visual, composite, or unknown.
- Its source location (page, worksheet, region, and optional bounding box).
- Optional text and/or an original asset identifier.
- OCR `TextObservation` entries that remain attached to the visual block.
- Explicit relationships to other blocks when evidence supports them.

For example, text recognized inside a puzzle image is stored as an observation on that image's visual block. It is not automatically promoted to an unrelated paragraph.

## Processing plans

The manager can propose one or more actions per block:

- native text extraction
- OCR
- visual understanding
- multimodal understanding
- table structure analysis
- preserve only
- human review

Each decision records its rationale, optional confidence, and whether review is required. The plan does not modify or replace the source.

## Important limitation

The data contract is the foundation for context-preserving processing; it does not itself provide visual reasoning. OCR and vision/multimodal models must be integrated and evaluated in later milestones. No engine is assumed to be 100% accurate.
