# Context-preserving content model

## Why this exists

A document is not always a bag of independent text and image files. A puzzle, graph, labelled scientific diagram, or illustrated instruction can only be understood by considering words, shapes, positions, and visual relationships together.

The content model preserves context before any recognition or interpretation step.

## Normalized blocks

Each `ContentBlock` has a stable identifier and sequence number, a kind (text, image, table, visual, composite, or unknown), source location, optional text and/or original asset identifier, OCR text observations, and explicit relationships to other blocks when evidence supports them.

Text recognized inside a puzzle image is stored as an observation on that image's visual block. It is not automatically promoted to an unrelated paragraph.

## Processing plans

The manager can propose native text extraction, OCR, visual understanding, multimodal understanding, table structure analysis, preserve-only handling, or human review. Each decision records its rationale, optional confidence, and whether review is required.

The current routing policy is deterministic and conservative. It is not a substitute for a vision-language model. Model-assisted routing will be added only with benchmark tests and review controls.

## Important limitation

The data contract and manager are the foundation for context-preserving processing; they do not themselves provide visual reasoning. OCR and vision/multimodal models must be integrated and evaluated in later milestones. No engine is assumed to be 100% accurate.
